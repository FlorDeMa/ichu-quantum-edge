"""QAOA combinatorial optimizer for ranch alert dispatch and GPS collar prioritization."""

from dataclasses import dataclass
from math import atan2, cos, radians, sin, sqrt

from qiskit.primitives import StatevectorSampler
from qiskit_algorithms import NumPyMinimumEigensolver, QAOA
from qiskit_algorithms.optimizers import COBYLA
from qiskit_optimization import QuadraticProgram
from qiskit_optimization.algorithms import MinimumEigenOptimizer

EARTH_RADIUS_METERS = 6_371_000.0


@dataclass(frozen=True)
class CollarNode:
    """A collared animal with GPS position and current quantum/rule risk score."""

    device_id: str
    latitude: float
    longitude: float
    risk_score: float
    status_label: str = "normal"


@dataclass(frozen=True)
class QaoaDispatchPlan:
    """Comparison of QAOA vs exact QUBO optimization for dispatching field checks."""

    selected_device_ids: list[str]
    ordered_route: list[str]
    exact_selected_device_ids: list[str]
    qaoa_objective: float
    exact_objective: float
    approximation_ratio: float
    total_route_distance_meters: float
    num_qubits: int
    quadratic_program_name: str


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in meters between two WGS-84 coordinates."""
    phi1, phi2 = radians(lat1), radians(lat2)
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lon2 - lon1)
    a = sin(d_phi / 2.0) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_METERS * atan2(sqrt(a), sqrt(1.0 - a))


def build_dispatch_quadratic_program(
    nodes: list[CollarNode], select_count: int, distance_weight: float = 0.25
) -> QuadraticProgram:
    """Build a QUBO QuadraticProgram selecting ``select_count`` collars.

    Maximizes sum(risk_i * x_i) - distance_weight * sum_{i<j} norm_dist(i,j) * x_i * x_j
    subject to sum(x_i) == select_count.
    """
    if len(nodes) < 2:
        raise ValueError("At least 2 collars are required for QAOA dispatch optimization")
    if not 1 <= select_count <= len(nodes):
        raise ValueError("select_count must be between 1 and len(nodes)")

    qp = QuadraticProgram(name="ichu_ranch_dispatch")
    for idx in range(len(nodes)):
        qp.binary_var(name=f"x_{idx}")

    linear_terms = {f"x_{idx}": float(node.risk_score) for idx, node in enumerate(nodes)}

    pairwise_distances = [
        [
            haversine_meters(
                nodes[i].latitude, nodes[i].longitude, nodes[j].latitude, nodes[j].longitude
            )
            for j in range(len(nodes))
        ]
        for i in range(len(nodes))
    ]
    max_distance = max(
        (pairwise_distances[i][j] for i in range(len(nodes)) for j in range(i + 1, len(nodes))),
        default=1.0,
    )
    scale = max_distance if max_distance > 0.0 else 1.0

    quadratic_terms: dict[tuple[str, str], float] = {}
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            penalty = -distance_weight * (pairwise_distances[i][j] / scale)
            if penalty != 0.0:
                quadratic_terms[(f"x_{i}", f"x_{j}")] = round(penalty, 6)

    qp.maximize(linear=linear_terms, quadratic=quadratic_terms)
    qp.linear_constraint(
        linear={f"x_{idx}": 1.0 for idx in range(len(nodes))},
        sense="==",
        rhs=float(select_count),
        name="dispatch_capacity",
    )
    return qp


def order_route_nearest_neighbor(selected: list[CollarNode]) -> tuple[list[str], float]:
    """Order selected collars by nearest GPS hop and return total distance in meters."""
    if not selected:
        return [], 0.0
    remaining = sorted(selected, key=lambda item: item.risk_score, reverse=True)
    ordered = [remaining.pop(0)]
    total_meters = 0.0
    while remaining:
        last = ordered[-1]
        nearest_idx = min(
            range(len(remaining)),
            key=lambda idx: haversine_meters(
                last.latitude, last.longitude, remaining[idx].latitude, remaining[idx].longitude
            ),
        )
        nxt = remaining.pop(nearest_idx)
        total_meters += haversine_meters(last.latitude, last.longitude, nxt.latitude, nxt.longitude)
        ordered.append(nxt)
    return [node.device_id for node in ordered], round(total_meters, 2)


class QaoaDispatchOptimizer:
    """Solve collar inspection prioritization using QAOA and compare with exact solver."""

    def __init__(self, reps: int = 1, maxiter: int = 60, seed: int = 42) -> None:
        self._reps = reps
        self._maxiter = maxiter
        self._seed = seed

    def optimize(
        self,
        nodes: list[CollarNode],
        select_count: int = 2,
        distance_weight: float = 0.25,
    ) -> QaoaDispatchPlan:
        """Run QAOA and exact NumPyMinimumEigensolver on the dispatch QUBO."""
        qp = build_dispatch_quadratic_program(nodes, select_count, distance_weight)

        exact_solver = MinimumEigenOptimizer(NumPyMinimumEigensolver())
        exact_result = exact_solver.solve(qp)

        qaoa = QAOA(
            sampler=StatevectorSampler(seed=self._seed),
            optimizer=COBYLA(maxiter=self._maxiter),
            reps=self._reps,
        )
        qaoa_solver = MinimumEigenOptimizer(qaoa)
        qaoa_result = qaoa_solver.solve(qp)

        selected_nodes = [
            nodes[idx] for idx, bit in enumerate(qaoa_result.x) if round(float(bit)) == 1
        ]
        exact_nodes = [
            nodes[idx] for idx, bit in enumerate(exact_result.x) if round(float(bit)) == 1
        ]
        ordered_route, total_distance = order_route_nearest_neighbor(selected_nodes)

        qaoa_obj = float(qaoa_result.fval)
        exact_obj = float(exact_result.fval)
        if abs(exact_obj) < 1e-9:
            ratio = 1.0 if abs(qaoa_obj) < 1e-9 else 0.0
        else:
            ratio = qaoa_obj / exact_obj

        return QaoaDispatchPlan(
            selected_device_ids=[node.device_id for node in selected_nodes],
            ordered_route=ordered_route,
            exact_selected_device_ids=[node.device_id for node in exact_nodes],
            qaoa_objective=round(qaoa_obj, 4),
            exact_objective=round(exact_obj, 4),
            approximation_ratio=round(float(ratio), 4),
            total_route_distance_meters=total_distance,
            num_qubits=qp.get_num_binary_vars(),
            quadratic_program_name=qp.name,
        )
