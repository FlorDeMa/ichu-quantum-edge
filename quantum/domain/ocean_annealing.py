"""Solve the ICHU alert dispatch QUBO with D-Wave Ocean samplers.

The QuadraticProgram is converted into a dimod BinaryQuadraticModel, the format D-Wave
hardware consumes. Two local Ocean samplers run without an account: classical simulated
annealing and path-integral (simulated quantum) annealing with a transverse field. Any
other dimod sampler, such as ``EmbeddingComposite(DWaveSampler())`` for a Leap QPU, can be
injected without changing this module.
"""

from dataclasses import dataclass
from math import log

import dimod
from dwave.samplers import PathIntegralAnnealingSampler, SimulatedAnnealingSampler
from qiskit_optimization import QuadraticProgram
from qiskit_optimization.converters import QuadraticProgramToQubo

from quantum.domain.qaoa_routing import CollarNode, build_dispatch_quadratic_program

OCEAN_SAMPLERS = ("simulated_annealing", "path_integral_annealing")
PENALTY_MODES = ("tight", "qiskit_auto")
# Smallest objective difference the schedule must resolve; risk scores use 2-3 decimals.
ENERGY_RESOLUTION = 0.01


@dataclass(frozen=True)
class OceanAnnealingResult:
    """Best feasible dispatch found by one Ocean sampler."""

    sampler: str
    penalty_mode: str
    penalty: float
    selected_device_ids: list[str]
    objective: float
    bqm_energy: float
    feasible: bool
    feasible_read_fraction: float
    num_reads: int
    num_variables: int


def tight_dispatch_penalty(nodes: list[CollarNode], distance_weight: float = 0.25) -> float:
    """Return the smallest safe penalty for the capacity constraint, plus a 0.1 margin.

    Adding a collar gains at most the highest risk score and dropping one saves at most the
    distance weight, so any larger penalty keeps the optimum feasible. A small penalty keeps
    the barrier between feasible selections low, so samplers can swap collars.
    """
    return max(node.risk_score for node in nodes) + distance_weight + 0.1


def build_dispatch_bqm(
    nodes: list[CollarNode],
    select_count: int,
    distance_weight: float = 0.25,
    penalty_mode: str = "tight",
) -> tuple[dimod.BinaryQuadraticModel, QuadraticProgram, float]:
    """Return the dispatch problem as a minimization BQM, its QuadraticProgram and the penalty."""
    if penalty_mode not in PENALTY_MODES:
        raise ValueError(f"Unknown penalty mode {penalty_mode!r}; use one of {PENALTY_MODES}")
    program = build_dispatch_quadratic_program(nodes, select_count, distance_weight)
    converter = QuadraticProgramToQubo(
        penalty=tight_dispatch_penalty(nodes, distance_weight) if penalty_mode == "tight" else None
    )
    qubo = converter.convert(program)
    # The converter folds the capacity constraint into a penalty and always minimizes.
    linear = {index: float(value) for index, value in qubo.objective.linear.to_dict().items()}
    quadratic: dict[tuple[int, int], float] = {}
    for (i, j), value in qubo.objective.quadratic.to_dict().items():
        if i == j:
            linear[i] = linear.get(i, 0.0) + float(value)  # x_i * x_i == x_i for binaries
        else:
            quadratic[(i, j)] = quadratic.get((i, j), 0.0) + float(value)
    bqm = dimod.BinaryQuadraticModel(
        linear, quadratic, float(qubo.objective.constant), dimod.BINARY
    )
    for index in range(len(nodes)):
        bqm.add_variable(index)
    return bqm, program, float(converter.penalty)


def annealing_beta_range(bqm: dimod.BinaryQuadraticModel) -> tuple[float, float]:
    """Return an inverse-temperature range that starts hot and ends below the objective scale.

    The samplers' default range ends too hot for this QUBO, whose penalty dwarfs the risk
    differences, so many reads finish with the wrong number of collars.
    """
    largest_flip = max(
        abs(bias) + sum(abs(weight) for _, weight in bqm.iter_neighborhood(variable))
        for variable, bias in bqm.linear.items()
    )
    hot = log(2.0) / largest_flip  # accept the largest uphill flip half of the time
    cold = log(100.0) / ENERGY_RESOLUTION  # accept a 0.01 uphill flip 1% of the time
    return hot, cold


def _named_sampler(name: str, bqm: dimod.BinaryQuadraticModel) -> tuple[dimod.Sampler, dict]:
    schedule = {"num_sweeps": 1000, "beta_range": annealing_beta_range(bqm)}
    if name == "simulated_annealing":
        return SimulatedAnnealingSampler(), schedule
    if name == "path_integral_annealing":
        return PathIntegralAnnealingSampler(), {**schedule, "Gamma": 1.0}
    raise ValueError(f"Unknown Ocean sampler {name!r}; use one of {OCEAN_SAMPLERS}")


def solve_dispatch_with_ocean(
    nodes: list[CollarNode],
    select_count: int = 2,
    distance_weight: float = 0.25,
    sampler_name: str = "simulated_annealing",
    penalty_mode: str = "tight",
    num_reads: int = 50,
    seed: int = 42,
    sampler: dimod.Sampler | None = None,
) -> OceanAnnealingResult:
    """Sample the dispatch BQM and return the lowest-energy read that respects the capacity."""
    bqm, program, penalty = build_dispatch_bqm(
        nodes, select_count, distance_weight, penalty_mode
    )
    if sampler is None:
        sampler, parameters = _named_sampler(sampler_name, bqm)
        parameters["seed"] = seed
    else:
        parameters = {}
    sampleset = sampler.sample(bqm, num_reads=num_reads, **parameters)

    variables = list(range(len(nodes)))
    total_reads = 0
    feasible_reads = 0
    best: tuple[list[int], float] | None = None
    for sample, energy, occurrences in sampleset.data(
        ["sample", "energy", "num_occurrences"], sorted_by="energy"
    ):
        state = [int(sample[index]) for index in variables]
        total_reads += int(occurrences)
        if program.is_feasible(state):
            feasible_reads += int(occurrences)
            if best is None:
                best = (state, float(energy))

    if best is None:
        # No read met the capacity; report the lowest-energy read as infeasible.
        first = sampleset.first
        best_state = [int(first.sample[index]) for index in variables]
        best_energy, feasible = float(first.energy), False
    else:
        (best_state, best_energy), feasible = best, True

    return OceanAnnealingResult(
        sampler=sampler_name if parameters else type(sampler).__name__,
        penalty_mode=penalty_mode,
        penalty=round(penalty, 4),
        selected_device_ids=[
            node.device_id for node, bit in zip(nodes, best_state) if bit == 1
        ],
        objective=round(float(program.objective.evaluate(best_state)), 4),
        bqm_energy=round(best_energy, 4),
        feasible=feasible,
        feasible_read_fraction=(
            round(feasible_reads / total_reads, 4) if total_reads else 0.0
        ),
        num_reads=total_reads,
        num_variables=len(bqm.variables),
    )
