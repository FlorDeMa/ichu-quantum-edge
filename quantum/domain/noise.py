"""Run VQE and QAOA under a hardware-like noise model and mitigate VQE with zero-noise extrapolation.

The noise model applies depolarizing errors to the native gates of current superconducting
devices (``cx``, ``sx``, ``x``; ``rz`` is virtual and error free) and a symmetric readout error.
One parameter, the two-qubit error rate ``p``, sets all of them: single-qubit gates fail with
``p / 10`` and measurements flip with probability ``p``, a ratio typical of published devices.
"""

from dataclasses import dataclass

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit.library import real_amplitudes
from qiskit.quantum_info import SparsePauliOp
from qiskit.transpiler import generate_preset_pass_manager
from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error
from qiskit_aer.primitives import EstimatorV2, SamplerV2
from qiskit_algorithms import QAOA, VQE, NumPyMinimumEigensolver
from qiskit_algorithms.optimizers import COBYLA
from qiskit_optimization.algorithms import MinimumEigenOptimizer

from quantum.domain.qaoa_routing import CollarNode, build_dispatch_quadratic_program
from quantum.domain.vqe_health import CollarSensorSample, build_stress_hamiltonian

NOISE_BASIS_GATES = ("cx", "rz", "sx", "x")
ZNE_SCALE_FACTORS = (1, 3, 5)


@dataclass(frozen=True)
class NoisyVqeResult:
    """VQE ground energy under noise, before and after zero-noise extrapolation."""

    two_qubit_error: float
    exact_energy: float
    noisy_energy: float
    noisy_error: float
    mitigated_energy: float
    mitigated_error: float
    folded_energies: list[float]
    two_qubit_gate_count: int


@dataclass(frozen=True)
class NoisyQaoaResult:
    """QAOA dispatch quality under noise, measured on the final sampled distribution."""

    two_qubit_error: float
    approximation_ratio: float
    optimal_probability: float
    feasible_probability: float
    random_guess_probability: float
    two_qubit_gate_count: int


def build_noise_model(two_qubit_error: float) -> NoiseModel:
    """Return a depolarizing plus readout noise model scaled by the two-qubit error rate."""
    if not 0.0 <= two_qubit_error < 0.5:
        raise ValueError("two_qubit_error must be in [0, 0.5)")
    model = NoiseModel(basis_gates=list(NOISE_BASIS_GATES))
    if two_qubit_error == 0.0:
        return model
    model.add_all_qubit_quantum_error(depolarizing_error(two_qubit_error / 10.0, 1), ["sx", "x"])
    model.add_all_qubit_quantum_error(depolarizing_error(two_qubit_error, 2), ["cx"])
    flip = two_qubit_error
    model.add_all_qubit_readout_error(ReadoutError([[1.0 - flip, flip], [flip, 1.0 - flip]]))
    return model


def _pass_manager(seed: int):
    # Noise only acts on basis gates, so circuits are first rewritten into them.
    return generate_preset_pass_manager(
        optimization_level=1, basis_gates=list(NOISE_BASIS_GATES), seed_transpiler=seed
    )


def _initial_point(num_parameters: int, seed: int) -> np.ndarray:
    # qiskit-algorithms otherwise draws it from a global generator, which breaks reproducibility.
    return np.random.default_rng(seed).uniform(-np.pi, np.pi, num_parameters)


def _backend_options(two_qubit_error: float, seed: int) -> dict:
    return {"noise_model": build_noise_model(two_qubit_error), "seed_simulator": seed}


def fold_circuit(circuit: QuantumCircuit, scale: int) -> QuantumCircuit:
    """Return U (U^dagger U)^((scale - 1) / 2): the same unitary with ``scale`` times the noise."""
    if scale < 1 or scale % 2 == 0:
        raise ValueError("scale must be a positive odd integer")
    folded = circuit.copy()
    for _ in range((scale - 1) // 2):
        folded = folded.compose(circuit.inverse()).compose(circuit)
    return folded


def zero_noise_extrapolate(
    estimator: EstimatorV2,
    circuit: QuantumCircuit,
    observable: SparsePauliOp,
    scale_factors: tuple[int, ...] = ZNE_SCALE_FACTORS,
) -> tuple[float, list[float]]:
    """Measure the observable at several noise scales and extrapolate linearly to zero noise."""
    pubs = [(fold_circuit(circuit, scale), observable) for scale in scale_factors]
    values = [float(result.data.evs) for result in estimator.run(pubs).result()]
    slope, intercept = np.polyfit(scale_factors, values, 1)
    del slope
    return float(intercept), values


def evaluate_vqe_under_noise(
    sample: CollarSensorSample,
    two_qubit_error: float,
    maxiter: int = 80,
    seed: int = 42,
) -> NoisyVqeResult:
    """Optimize the stress Hamiltonian with a noisy VQE, then mitigate the final energy.

    Expectation values are exact for the noisy circuit (no shot noise), so the error measured
    here comes from gate and readout noise only and is reproducible.
    """
    hamiltonian = build_stress_hamiltonian(sample)
    exact = float(np.linalg.eigvalsh(hamiltonian.to_matrix())[0])
    estimator = EstimatorV2(
        options={
            "backend_options": _backend_options(two_qubit_error, seed),
            "default_precision": 0.0,
        }
    )
    ansatz = real_amplitudes(num_qubits=2, reps=2)
    pass_manager = _pass_manager(seed)
    vqe = VQE(
        estimator,
        ansatz,
        COBYLA(maxiter=maxiter),
        initial_point=_initial_point(ansatz.num_parameters, seed),
        transpiler=pass_manager,
    )
    optimal_point = vqe.compute_minimum_eigenvalue(hamiltonian).optimal_point

    # Re-measure at the optimum so the noisy value is the first point of the extrapolation.
    circuit = pass_manager.run(ansatz.assign_parameters(optimal_point))
    observable = hamiltonian.apply_layout(circuit.layout)
    mitigated, folded = zero_noise_extrapolate(estimator, circuit, observable)
    noisy = folded[0]
    return NoisyVqeResult(
        two_qubit_error=two_qubit_error,
        exact_energy=round(exact, 6),
        noisy_energy=round(noisy, 6),
        noisy_error=round(abs(noisy - exact), 6),
        mitigated_energy=round(mitigated, 6),
        mitigated_error=round(abs(mitigated - exact), 6),
        folded_energies=[round(value, 6) for value in folded],
        two_qubit_gate_count=int(circuit.count_ops().get("cx", 0)),
    )


def evaluate_qaoa_under_noise(
    nodes: list[CollarNode],
    two_qubit_error: float,
    select_count: int = 2,
    reps: int = 1,
    shots: int = 4096,
    maxiter: int = 60,
    seed: int = 42,
) -> NoisyQaoaResult:
    """Run QAOA on the dispatch QUBO with noise and report how often it samples the optimum."""
    program = build_dispatch_quadratic_program(nodes, select_count)
    exact = MinimumEigenOptimizer(NumPyMinimumEigensolver()).solve(program)
    sampler = SamplerV2(
        default_shots=shots,
        seed=seed,
        options={"backend_options": _backend_options(two_qubit_error, seed)},
    )
    pass_manager = _pass_manager(seed)
    qaoa = QAOA(
        sampler=sampler,
        optimizer=COBYLA(maxiter=maxiter),
        reps=reps,
        initial_point=_initial_point(2 * reps, seed),
        transpiler=pass_manager,
    )
    result = MinimumEigenOptimizer(qaoa).solve(program)

    # Bitstrings are little-endian: the last character is variable x_0.
    distribution = result.min_eigen_solver_result.eigenstate
    optimal_key = "".join(str(round(float(bit))) for bit in reversed(exact.x))
    feasible = sum(
        probability
        for bitstring, probability in distribution.items()
        if program.is_feasible([int(bit) for bit in reversed(bitstring)])
    )
    optimal_point = result.min_eigen_solver_result.optimal_point
    circuit = pass_manager.run(qaoa.ansatz.assign_parameters(optimal_point))
    return NoisyQaoaResult(
        two_qubit_error=two_qubit_error,
        approximation_ratio=round(float(result.fval / exact.fval), 4),
        optimal_probability=round(float(distribution.get(optimal_key, 0.0)), 4),
        feasible_probability=round(float(feasible), 4),
        random_guess_probability=round(1.0 / 2 ** len(nodes), 4),
        two_qubit_gate_count=int(circuit.count_ops().get("cx", 0)),
    )
