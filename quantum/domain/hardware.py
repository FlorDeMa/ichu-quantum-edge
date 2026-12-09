"""Circuits and analysis for running ICHU's quantum experiments on real hardware.

Three small experiments fit in a few minutes of QPU time:

* Kernel: the fidelity of the ZZ feature map, estimated as the probability of measuring all
  zeros after U(x) U(y)^dagger, for 2, 4 and 8 qubits. Shows how noise adds to concentration.
* Dispatch: the final QAOA (p=1) circuit of a 4-collar dispatch, with angles optimized on a
  noiseless simulator. Shows how often the device samples the optimal dispatch.
* VQE: the stress Hamiltonian energy at the optimal angles, raw and mitigated with
  zero-noise extrapolation.

Nothing here talks to IBM: the functions build circuits and read counts, so they run the same
on a real backend, a fake backend with device noise, or a plain simulator.
"""

from dataclasses import dataclass

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import qaoa_ansatz, real_amplitudes, zz_feature_map
from qiskit.quantum_info import SparsePauliOp, Statevector
from qiskit_optimization.converters import QuadraticProgramToQubo
from scipy.optimize import minimize

from quantum.domain.ocean_annealing import tight_dispatch_penalty
from quantum.domain.qaoa_routing import CollarNode, build_dispatch_quadratic_program
from quantum.domain.scalability import zz_kernel_matrix
from quantum.domain.vqe_health import CollarSensorSample, build_stress_hamiltonian

KERNEL_QUBITS = (2, 4, 8)
KERNEL_PAIR_KINDS = ("near", "near", "random", "random")
NEAR_PAIR_SPREAD = 0.1
DISPATCH_HERD = (
    CollarNode("collar-1", -16.5000, -68.1000, 0.92, "fever"),
    CollarNode("collar-2", -16.5030, -68.1040, 0.35),
    CollarNode("collar-3", -16.4985, -68.0990, 0.81, "possible_estrus"),
    CollarNode("collar-4", -16.5060, -68.0950, 0.48),
)
VQE_SAMPLE = CollarSensorSample(40.6, 30.0, 95.0, 25.0)  # the fever scenario of the benchmark


def two_qubit_gate_count(circuit: QuantumCircuit) -> int:
    """Number of two-qubit gates (cx, cz, ecr...) in a circuit."""
    return sum(1 for instruction in circuit.data if instruction.operation.num_qubits == 2
               and instruction.operation.name not in ("barrier", "measure"))


def probability(counts: dict[str, int], key: str) -> float:
    total = sum(counts.values())
    return counts.get(key, 0) / total if total else 0.0


# ---------------------------------------------------------------- kernel
@dataclass(frozen=True)
class KernelPair:
    num_qubits: int
    kind: str  # near: y is x plus a small shift; random: independent readings
    x: np.ndarray
    y: np.ndarray
    exact: float
    circuit: QuantumCircuit


def kernel_fidelity_circuit(x: np.ndarray, y: np.ndarray, reps: int = 1) -> QuantumCircuit:
    """U(x) followed by U(y)^dagger, measured: P(all zeros) = |<phi(y)|phi(x)>|^2."""
    feature_map = zz_feature_map(feature_dimension=len(x), reps=reps)
    circuit = feature_map.assign_parameters(x).compose(feature_map.assign_parameters(y).inverse())
    circuit.measure_all()
    return circuit


def build_kernel_experiment(qubits=KERNEL_QUBITS, kinds=KERNEL_PAIR_KINDS, seed: int = 7) -> list[KernelPair]:
    """Pairs of readings with features in [0, pi]: half close together, half independent."""
    rng = np.random.default_rng(seed)
    pairs = []
    for count in qubits:
        for kind in kinds:
            x = rng.uniform(0.0, np.pi, count)
            if kind == "near":
                y = np.clip(x + rng.normal(0.0, NEAR_PAIR_SPREAD, count), 0.0, np.pi)
            else:
                y = rng.uniform(0.0, np.pi, count)
            exact = float(zz_kernel_matrix(np.vstack([x, y]))[0, 1])
            pairs.append(KernelPair(count, kind, x, y, exact, kernel_fidelity_circuit(x, y)))
    return pairs


def kernel_estimate(counts: dict[str, int], num_qubits: int) -> float:
    return probability(counts, "0" * num_qubits)


# ---------------------------------------------------------------- dispatch QAOA
@dataclass(frozen=True)
class DispatchExperiment:
    circuit: QuantumCircuit
    parameters: tuple[float, ...]
    optimal_key: str
    feasible_keys: frozenset[str]
    ideal_optimal_probability: float
    ideal_feasible_probability: float
    random_guess_probability: float


def _ising(nodes, select_count):
    program = build_dispatch_quadratic_program(list(nodes), select_count)
    qubo = QuadraticProgramToQubo(penalty=tight_dispatch_penalty(list(nodes))).convert(program)
    operator, _offset = qubo.to_ising()
    return program, operator


def build_dispatch_experiment(
    nodes=DISPATCH_HERD, select_count: int = 2, reps: int = 1, grid: int = 16
) -> DispatchExperiment:
    """QAOA circuit for the dispatch QUBO, with angles that minimize the noiseless energy."""
    program, operator = _ising(nodes, select_count)
    ansatz = qaoa_ansatz(operator, reps=reps)
    matrix = operator.to_matrix(sparse=False)
    diagonal = np.real(np.diag(matrix))

    def energy(theta):
        state = Statevector(ansatz.assign_parameters(theta)).data
        return float(np.dot(np.abs(state) ** 2, diagonal))

    # Coarse grid over (beta, gamma) for p=1, then a local refinement from the best point.
    best = None
    for beta in np.linspace(0.0, np.pi, grid, endpoint=False):
        for gamma in np.linspace(0.0, np.pi, grid, endpoint=False):
            theta = np.array([beta] * reps + [gamma] * reps)
            value = energy(theta)
            if best is None or value < best[0]:
                best = (value, theta)
    theta = minimize(energy, best[1], method="COBYLA", options={"maxiter": 200}).x

    n = len(nodes)
    keys = [format(index, f"0{n}b") for index in range(2 ** n)]
    # Bitstrings are little-endian: the last character is collar 0.
    feasible = frozenset(k for k in keys if program.is_feasible([int(b) for b in reversed(k)]))
    optimal_key = min(feasible, key=lambda k: -program.objective.evaluate([int(b) for b in reversed(k)]))
    probabilities = Statevector(ansatz.assign_parameters(theta)).probabilities_dict()
    circuit = ansatz.assign_parameters(theta)
    circuit.measure_all()
    return DispatchExperiment(
        circuit=circuit,
        parameters=tuple(float(value) for value in theta),
        optimal_key=optimal_key,
        feasible_keys=feasible,
        ideal_optimal_probability=float(probabilities.get(optimal_key, 0.0)),
        ideal_feasible_probability=float(sum(probabilities.get(k, 0.0) for k in feasible)),
        random_guess_probability=1.0 / 2 ** n,
    )


def dispatch_probabilities(counts: dict[str, int], experiment: DispatchExperiment) -> tuple[float, float]:
    """Probability of the optimal dispatch and of any dispatch with the right number of collars."""
    total = sum(counts.values())
    feasible = sum(value for key, value in counts.items() if key in experiment.feasible_keys)
    return probability(counts, experiment.optimal_key), (feasible / total if total else 0.0)


# ---------------------------------------------------------------- VQE
@dataclass(frozen=True)
class VqeExperiment:
    circuit: QuantumCircuit  # without measurements: an Estimator measures the observable
    observable: SparsePauliOp
    exact_energy: float
    ideal_energy: float


def build_vqe_experiment(sample: CollarSensorSample = VQE_SAMPLE, starts: int = 8, seed: int = 3) -> VqeExperiment:
    """Optimal RealAmplitudes angles for the stress Hamiltonian, found without noise."""
    hamiltonian = build_stress_hamiltonian(sample)
    ansatz = real_amplitudes(num_qubits=2, reps=2)
    matrix = hamiltonian.to_matrix()

    def energy(theta):
        state = Statevector(ansatz.assign_parameters(theta)).data
        return float(np.real(state.conj() @ matrix @ state))

    rng = np.random.default_rng(seed)
    runs = [minimize(energy, rng.uniform(-np.pi, np.pi, ansatz.num_parameters), method="COBYLA",
                     options={"maxiter": 400}) for _ in range(starts)]
    best = min(runs, key=lambda run: run.fun)
    return VqeExperiment(
        circuit=ansatz.assign_parameters(best.x),
        observable=hamiltonian,
        exact_energy=float(np.linalg.eigvalsh(matrix)[0]),
        ideal_energy=float(best.fun),
    )


def fold_with_barriers(circuit: QuantumCircuit, scale: int) -> QuantumCircuit:
    """U (U^dagger U)^((scale - 1) / 2) with barriers between the blocks.

    The transpiler does not optimize across barriers, so the folds survive transpilation and
    multiply the gate noise by ``scale``.
    """
    if scale < 1 or scale % 2 == 0:
        raise ValueError("scale must be a positive odd integer")
    folded = circuit.copy()
    for _ in range((scale - 1) // 2):
        folded.barrier()
        folded.compose(circuit.inverse(), inplace=True)
        folded.barrier()
        folded.compose(circuit, inplace=True)
    return folded


def linear_zero_noise(scales, values) -> float:
    slope, intercept = np.polyfit(scales, values, 1)
    del slope
    return float(intercept)
