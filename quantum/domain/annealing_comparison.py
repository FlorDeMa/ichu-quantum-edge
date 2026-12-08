"""Simulated annealing QUBO benchmark to compare against QAOA on ICHU dispatch."""

from dataclasses import dataclass
from math import exp

import numpy as np
from qiskit_optimization.converters import QuadraticProgramToQubo

from quantum.domain.qaoa_routing import CollarNode, build_dispatch_quadratic_program


@dataclass(frozen=True)
class AnnealingComparisonResult:
    """Comparison outcome of Simulated Annealing on the exact dispatch QUBO."""

    annealing_selected_device_ids: list[str]
    annealing_qubo_energy: float
    annealing_objective: float
    sweeps: int


def solve_dispatch_with_simulated_annealing(
    nodes: list[CollarNode],
    select_count: int = 2,
    distance_weight: float = 0.25,
    sweeps: int = 250,
    seed: int = 42,
) -> AnnealingComparisonResult:
    """Run Metropolis-Hastings simulated annealing on the QUBO converted from QuadraticProgram."""
    qp = build_dispatch_quadratic_program(nodes, select_count, distance_weight)
    qubo = QuadraticProgramToQubo().convert(qp)
    n_vars = qubo.get_num_binary_vars()

    linear = qubo.objective.linear.to_array()
    quadratic = qubo.objective.quadratic.to_array()
    constant = float(qubo.objective.constant)

    def qubo_energy(state: np.ndarray) -> float:
        return float(constant + linear @ state + state @ quadratic @ state)

    rng = np.random.default_rng(seed)
    current = rng.integers(0, 2, size=n_vars, dtype=int)
    current_energy = qubo_energy(current)
    best = current.copy()
    best_energy = current_energy

    temperatures = np.geomspace(5.0, 0.05, sweeps)
    for temp in temperatures:
        for idx in range(n_vars):
            candidate = current.copy()
            candidate[idx] = 1 - candidate[idx]
            cand_energy = qubo_energy(candidate)
            delta = cand_energy - current_energy
            if delta <= 0.0 or rng.random() < exp(-delta / max(temp, 1e-9)):
                current = candidate
                current_energy = cand_energy
                if current_energy < best_energy:
                    best = current.copy()
                    best_energy = current_energy

    selected_nodes = [nodes[idx] for idx, bit in enumerate(best) if bit == 1]
    objective_value = float(qp.objective.evaluate(best))

    return AnnealingComparisonResult(
        annealing_selected_device_ids=[node.device_id for node in selected_nodes],
        annealing_qubo_energy=round(best_energy, 4),
        annealing_objective=round(objective_value, 4),
        sweeps=sweeps,
    )
