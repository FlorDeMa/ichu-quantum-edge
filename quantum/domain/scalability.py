"""Scale the dispatch QUBO and the quantum kernel past the size of the statevector demos.

Two questions decide whether the quantum modules could pay off on a large ranch:

* Dispatch: how do D-Wave Ocean samplers compare with classical heuristics and an exact
  mixed-integer solver as the herd grows from tens to a thousand collars?
* Quantum kernel: does the ZZ fidelity kernel keep distinguishing readings as the number of
  qubits (sensor features) grows, or do its values concentrate?

The dispatch instances here are built with NumPy instead of a ``QuadraticProgram``, so a herd
of 1000 collars (about 500 000 pairwise terms) builds in a fraction of a second.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from math import comb
from time import perf_counter

import dimod
import numpy as np
from dwave.samplers import PathIntegralAnnealingSampler, SimulatedAnnealingSampler, TabuSampler
from qiskit.circuit.library import zz_feature_map
from qiskit.quantum_info import Statevector
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array

from quantum.domain.ocean_annealing import annealing_beta_range
from quantum.domain.qaoa_routing import EARTH_RADIUS_METERS, CollarNode

SCALING_SAMPLERS = ("simulated_annealing", "tabu", "path_integral_annealing")
RANCH_CENTER = (-16.50, -68.10)
RANCH_HALF_SPAN_DEGREES = 0.01


@dataclass(frozen=True)
class DispatchInstance:
    """Choose ``select_count`` collars maximizing risk minus a distance cost.

    objective(S) = sum_{i in S} risk_i - pair_weight * sum_{i<j in S} distance_ij

    Distances are normalized so the largest is 1. ``pair_weight`` is the distance weight
    divided by ``select_count - 1``: a collar's total distance cost then stays on the scale of
    its risk however many collars are visited. For two collars it equals the distance weight,
    so the instance matches ``build_dispatch_quadratic_program``.
    """

    risks: np.ndarray
    distances: np.ndarray
    select_count: int
    distance_weight: float = 0.25

    @property
    def size(self) -> int:
        return len(self.risks)

    @property
    def pair_weight(self) -> float:
        return self.distance_weight / max(1, self.select_count - 1)

    def objective(self, selected: Sequence[int]) -> float:
        index = np.asarray(sorted(selected), dtype=int)
        pairs = float(self.distances[np.ix_(index, index)].sum()) / 2.0
        return float(self.risks[index].sum()) - self.pair_weight * pairs


@dataclass(frozen=True)
class DispatchSolution:
    """Result of one solver on one dispatch instance."""

    method: str
    selected: tuple[int, ...]
    objective: float
    seconds: float
    status: str  # optimal, time limit, feasible or infeasible
    upper_bound: float | None = None


def _haversine_matrix(latitudes: np.ndarray, longitudes: np.ndarray) -> np.ndarray:
    phi = np.radians(latitudes)
    d_phi = phi[:, None] - phi[None, :]
    d_lambda = np.radians(longitudes)[:, None] - np.radians(longitudes)[None, :]
    a = np.sin(d_phi / 2.0) ** 2 + np.cos(phi)[:, None] * np.cos(phi)[None, :] * np.sin(
        d_lambda / 2.0
    ) ** 2
    return 2.0 * EARTH_RADIUS_METERS * np.arctan2(np.sqrt(a), np.sqrt(np.clip(1.0 - a, 0.0, None)))


def _instance(
    risks: np.ndarray, latitudes: np.ndarray, longitudes: np.ndarray, select_count: int,
    distance_weight: float,
) -> DispatchInstance:
    if len(risks) < 2:
        raise ValueError("At least 2 collars are required")
    if not 1 <= select_count <= len(risks):
        raise ValueError("select_count must be between 1 and the number of collars")
    distances = _haversine_matrix(latitudes, longitudes)
    largest = distances.max()
    if largest > 0.0:
        distances = distances / largest
    return DispatchInstance(np.asarray(risks, dtype=float), distances, select_count, distance_weight)


def random_dispatch_instance(
    size: int, seed: int, select_fraction: float = 0.1, distance_weight: float = 0.25
) -> DispatchInstance:
    """Random herd spread over one ranch (about 2 km across); visit ``select_fraction`` of it."""
    rng = np.random.default_rng(seed)
    latitudes = RANCH_CENTER[0] + rng.uniform(-RANCH_HALF_SPAN_DEGREES, RANCH_HALF_SPAN_DEGREES, size)
    longitudes = RANCH_CENTER[1] + rng.uniform(-RANCH_HALF_SPAN_DEGREES, RANCH_HALF_SPAN_DEGREES, size)
    risks = np.round(rng.uniform(0.1, 1.0, size), 3)
    select_count = max(2, round(size * select_fraction))
    return _instance(risks, latitudes, longitudes, select_count, distance_weight)


def dispatch_instance_from_nodes(
    nodes: list[CollarNode], select_count: int, distance_weight: float = 0.25
) -> DispatchInstance:
    """Build an instance from collar nodes, such as the edge's live herd."""
    return _instance(
        np.array([node.risk_score for node in nodes]),
        np.array([node.latitude for node in nodes]),
        np.array([node.longitude for node in nodes]),
        select_count,
        distance_weight,
    )


# ---------------------------------------------------------------- classical solvers
def solve_top_risk(instance: DispatchInstance) -> DispatchSolution:
    """Baseline: the ``select_count`` riskiest collars, ignoring distance."""
    start = perf_counter()
    selected = tuple(sorted(np.argsort(-instance.risks, kind="stable")[: instance.select_count]))
    return DispatchSolution(
        "top risk", selected, instance.objective(selected), perf_counter() - start, "feasible"
    )


def solve_local_search(instance: DispatchInstance, max_rounds: int = 10_000) -> DispatchSolution:
    """Start from the riskiest collars and apply the best improving swap until none is left."""
    start = perf_counter()
    chosen = np.zeros(instance.size, dtype=bool)
    chosen[np.argsort(-instance.risks, kind="stable")[: instance.select_count]] = True
    weight = instance.pair_weight
    for _ in range(max_rounds):
        inside, outside = np.flatnonzero(chosen), np.flatnonzero(~chosen)
        if not len(outside):
            break
        cost = instance.distances[:, inside].sum(axis=1)  # distance to every selected collar
        leave = instance.risks[inside] - weight * cost[inside]  # value each member brings
        enter = instance.risks[outside] - weight * cost[outside]  # value if it joined
        # Swapping i out and j in also drops the j-i distance from j's cost.
        gain = (
            enter[:, None]
            + weight * instance.distances[np.ix_(outside, inside)]
            - leave[None, :]
        )
        j, i = np.unravel_index(np.argmax(gain), gain.shape)
        if gain[j, i] <= 1e-12:
            break
        chosen[inside[i]], chosen[outside[j]] = False, True
    selected = tuple(int(index) for index in np.flatnonzero(chosen))
    return DispatchSolution(
        "greedy + local search", selected, instance.objective(selected), perf_counter() - start,
        "feasible",
    )


def solve_exact_milp(instance: DispatchInstance, time_limit: float = 60.0) -> DispatchSolution:
    """Solve the linearized problem with the HiGHS mixed-integer solver in SciPy.

    Each product x_i x_j becomes y_ij >= x_i + x_j - 1 with y_ij >= 0. Distances are costs, so
    the solver keeps y_ij as low as allowed and the linearization is exact. The LP relaxation
    is weak, so proving optimality gets hard quickly as the herd grows.
    """
    start = perf_counter()
    n = instance.size
    rows, cols = np.triu_indices(n, k=1)
    pairs = len(rows)
    cost = np.concatenate([-instance.risks, instance.pair_weight * instance.distances[rows, cols]])
    pair_ids = np.arange(pairs)
    matrix = coo_array(
        (
            np.concatenate([np.ones(pairs), -np.ones(pairs), -np.ones(pairs)]),
            (
                np.concatenate([pair_ids, pair_ids, pair_ids]),
                np.concatenate([n + pair_ids, rows, cols]),
            ),
        ),
        shape=(pairs, n + pairs),
    ).tocsr()
    capacity = LinearConstraint(
        np.concatenate([np.ones(n), np.zeros(pairs)])[None, :],
        instance.select_count,
        instance.select_count,
    )
    linking = LinearConstraint(matrix, -1.0, np.inf)
    result = milp(
        cost,
        constraints=[capacity, linking],
        integrality=np.concatenate([np.ones(n), np.zeros(pairs)]),
        bounds=Bounds(0.0, 1.0),
        options={"time_limit": time_limit, "disp": False},
    )
    elapsed = perf_counter() - start
    bound = getattr(result, "mip_dual_bound", None)
    upper = -float(bound) if bound is not None and np.isfinite(bound) else None
    if result.x is None:
        return DispatchSolution("exact MILP (HiGHS)", (), float("nan"), elapsed, "time limit", upper)
    selected = tuple(int(index) for index in np.flatnonzero(np.round(result.x[:n]) == 1))
    status = "optimal" if result.status == 0 else "time limit"
    return DispatchSolution(
        "exact MILP (HiGHS)", selected, instance.objective(selected), elapsed, status, upper
    )


def solve_brute_force(instance: DispatchInstance, max_subsets: int = 200_000) -> DispatchSolution:
    """Enumerate every subset of ``select_count`` collars; only for small test instances."""
    from itertools import combinations

    if comb(instance.size, instance.select_count) > max_subsets:
        raise ValueError("Too many subsets to enumerate")
    start = perf_counter()
    best = max(combinations(range(instance.size), instance.select_count), key=instance.objective)
    return DispatchSolution(
        "brute force", tuple(best), instance.objective(best), perf_counter() - start, "optimal"
    )


# ---------------------------------------------------------------- QUBO and Ocean samplers
def tight_scaled_penalty(instance: DispatchInstance) -> float:
    """Smallest safe penalty for the capacity constraint, plus a 0.1 margin.

    With one collar too many, dropping the least risky one lowers the energy if the penalty
    beats its risk. With one too few, adding any collar costs at most
    ``pair_weight * (select_count - 1) = distance_weight`` in distance. Larger violations pay
    a growing penalty. So max(risk) + distance_weight + 0.1 keeps the optimum feasible.
    """
    return float(instance.risks.max()) + instance.distance_weight + 0.1


def build_scaled_bqm(
    instance: DispatchInstance, penalty: float | None = None
) -> dimod.BinaryQuadraticModel:
    """Minimization BQM: -risk.x + pair_weight * x.D.x + penalty * (sum(x) - k)^2."""
    penalty = tight_scaled_penalty(instance) if penalty is None else penalty
    k = instance.select_count
    rows, cols = np.triu_indices(instance.size, k=1)
    quadratic = instance.pair_weight * instance.distances[rows, cols] + 2.0 * penalty
    linear = -instance.risks + penalty * (1.0 - 2.0 * k)
    return dimod.BinaryQuadraticModel.from_numpy_vectors(
        linear, (rows, cols, quadratic), penalty * k * k, dimod.BINARY
    )


def solve_with_ocean(
    instance: DispatchInstance,
    sampler_name: str = "simulated_annealing",
    num_reads: int = 20,
    num_sweeps: int = 1000,
    seed: int = 42,
    sampler: dimod.Sampler | None = None,
    sampler_parameters: dict | None = None,
) -> DispatchSolution:
    """Sample the QUBO with an Ocean sampler and keep the best read with the right count.

    ``sampler`` accepts any dimod sampler, such as ``LeapHybridSampler()`` from dwave-system
    with a Leap account; then ``sampler_name`` only labels the result.
    """
    start = perf_counter()
    bqm = build_scaled_bqm(instance)
    if sampler is None:
        if sampler_name == "simulated_annealing":
            sampler = SimulatedAnnealingSampler()
            parameters = {"num_reads": num_reads, "num_sweeps": num_sweeps,
                          "beta_range": annealing_beta_range(bqm), "seed": seed}
        elif sampler_name == "path_integral_annealing":
            sampler = PathIntegralAnnealingSampler()
            parameters = {"num_reads": num_reads, "num_sweeps": num_sweeps,
                          "beta_range": annealing_beta_range(bqm), "Gamma": 1.0, "seed": seed}
        elif sampler_name == "tabu":
            sampler = TabuSampler()
            parameters = {"num_reads": num_reads, "seed": seed, "timeout": 100}
        else:
            raise ValueError(f"Unknown sampler {sampler_name!r}; use one of {SCALING_SAMPLERS}")
    else:
        parameters = {}
    parameters.update(sampler_parameters or {})
    sampleset = sampler.sample(bqm, **parameters)
    elapsed = perf_counter() - start

    order = [sampleset.variables.index(variable) for variable in range(instance.size)]
    states = sampleset.record.sample[:, order]
    feasible = states.sum(axis=1) == instance.select_count
    if not feasible.any():
        return DispatchSolution(sampler_name, (), float("nan"), elapsed, "infeasible")
    candidates = states[feasible]
    values = [instance.objective(np.flatnonzero(row)) for row in candidates]
    best = candidates[int(np.argmax(values))]
    selected = tuple(int(index) for index in np.flatnonzero(best))
    return DispatchSolution(sampler_name, selected, max(values), elapsed, "feasible")


# ---------------------------------------------------------------- kernel concentration
@dataclass(frozen=True)
class KernelConcentration:
    """Spread of the off-diagonal entries of a kernel matrix over random readings."""

    num_qubits: int
    bandwidth: float
    quantum_mean: float
    quantum_variance: float
    classical_variance: float


def zz_kernel_matrix(features: np.ndarray, reps: int = 1) -> np.ndarray:
    """Fidelity kernel |<phi(x)|phi(y)>|^2 of the ZZ feature map, from exact statevectors."""
    feature_map = zz_feature_map(feature_dimension=features.shape[1], reps=reps)
    states = np.array([Statevector(feature_map.assign_parameters(row)).data for row in features])
    return np.abs(states.conj() @ states.T) ** 2


def kernel_concentration(
    num_qubits: int, num_samples: int = 24, bandwidth: float = 1.0, seed: int = 0, reps: int = 1
) -> KernelConcentration:
    """Measure how concentrated the ZZ kernel is for ``num_qubits`` features in [0, pi].

    ``bandwidth`` scales the features before encoding them, the usual mitigation for
    concentration. The classical column is an RBF kernel with scikit-learn's default
    ``gamma='scale'`` on the same readings.
    """
    rng = np.random.default_rng(seed)
    features = rng.uniform(0.0, np.pi, size=(num_samples, num_qubits))
    quantum = zz_kernel_matrix(features * bandwidth, reps)
    off_diagonal = ~np.eye(num_samples, dtype=bool)
    squared = ((features[:, None, :] - features[None, :, :]) ** 2).sum(axis=2)
    classical = np.exp(-squared / (num_qubits * features.var()))
    return KernelConcentration(
        num_qubits=num_qubits,
        bandwidth=bandwidth,
        quantum_mean=float(quantum[off_diagonal].mean()),
        quantum_variance=float(quantum[off_diagonal].var()),
        classical_variance=float(classical[off_diagonal].var()),
    )
