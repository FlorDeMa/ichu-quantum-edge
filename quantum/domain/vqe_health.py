"""VQE-based physiological stress Hamiltonian evaluator for ICHU collar telemetry."""

from dataclasses import dataclass

import numpy as np
from qiskit.circuit.library import real_amplitudes
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp
from qiskit_algorithms import NumPyMinimumEigensolver, VQE
from qiskit_algorithms.optimizers import COBYLA

from quantum.domain.linear_algebra import ground_state_eigen, is_hermitian

DEFAULT_BODY_TEMPERATURE = 38.6
DEFAULT_ACTIVITY_INDEX = 45.0
DEFAULT_HEART_RATE = 65.0
DEFAULT_METHANE_INDEX = 18.0


@dataclass(frozen=True)
class CollarSensorSample:
    """Normalized 4-sensor telemetry sample matching ICHU collar bounds."""

    body_temperature: float
    activity_index: float
    heart_rate: float
    methane_index: float

    @classmethod
    def from_optional(
        cls,
        body_temperature: float | None = None,
        activity_index: float | None = None,
        heart_rate: float | None = None,
        methane_index: float | None = None,
    ) -> "CollarSensorSample":
        """Build a sample filling missing sensors with healthy bovine baselines."""
        return cls(
            body_temperature=(
                DEFAULT_BODY_TEMPERATURE if body_temperature is None else float(body_temperature)
            ),
            activity_index=(
                DEFAULT_ACTIVITY_INDEX if activity_index is None else float(activity_index)
            ),
            heart_rate=DEFAULT_HEART_RATE if heart_rate is None else float(heart_rate),
            methane_index=(
                DEFAULT_METHANE_INDEX if methane_index is None else float(methane_index)
            ),
        )

    def as_feature_vector(self) -> list[float]:
        """Return scaled features in roughly [0, 1] using ICHU firmware sensor bounds."""
        return [
            (self.body_temperature - 30.0) / 15.0,
            self.activity_index / 100.0,
            (self.heart_rate - 30.0) / 170.0,
            self.methane_index / 100.0,
        ]


@dataclass(frozen=True)
class VqeRiskAssessment:
    """Result of solving the collar's Hermitian stress Hamiltonian with VQE."""

    vqe_ground_energy: float
    exact_ground_energy: float
    numpy_eigensolver_energy: float
    energy_error: float
    stress_score: float
    is_hermitian: bool
    ansatz_depth: int
    pauli_terms: list[tuple[str, float]]


def build_stress_hamiltonian(sample: CollarSensorSample) -> SparsePauliOp:
    """Construct a 2-qubit Hermitian Ising Hamiltonian from collar sensor deviations."""
    temp_dev = max(0.0, (sample.body_temperature - 39.0) / 1.5) + max(
        0.0, (37.5 - sample.body_temperature) / 1.5
    )
    act_dev = abs(sample.activity_index - 45.0) / 35.0
    hr_dev = max(0.0, (sample.heart_rate - 78.0) / 25.0)
    meth_dev = max(0.0, (sample.methane_index - 35.0) / 35.0)

    pauli_terms = [
        ("ZI", -(0.5 + temp_dev)),
        ("IZ", -(0.5 + hr_dev)),
        ("ZZ", 0.35 - (0.6 * temp_dev * hr_dev + 0.5 * meth_dev)),
        ("XI", -0.30),
        ("IX", -0.30),
        ("XX", -(0.15 + 0.25 * act_dev)),
    ]
    return SparsePauliOp.from_list(pauli_terms)


class VqeHealthEvaluator:
    """Evaluate collar physiological coupling via Variational Quantum Eigensolver."""

    def __init__(self, maxiter: int = 80, seed: int = 42) -> None:
        self._maxiter = maxiter
        self._seed = seed
        self._baseline_energy = self._exact_energy(
            build_stress_hamiltonian(CollarSensorSample.from_optional())
        )

    @staticmethod
    def _exact_energy(hamiltonian: SparsePauliOp) -> float:
        result = NumPyMinimumEigensolver().compute_minimum_eigenvalue(hamiltonian)
        return float(np.real(result.eigenvalue))

    def evaluate(self, sample: CollarSensorSample) -> VqeRiskAssessment:
        """Compute VQE ground-state energy and compare against exact diagonalization."""
        hamiltonian = build_stress_hamiltonian(sample)
        matrix = hamiltonian.to_matrix()
        hermitian_ok = is_hermitian(matrix)
        exact_np_energy, _ = ground_state_eigen(matrix)
        qiskit_exact_energy = self._exact_energy(hamiltonian)

        ansatz = real_amplitudes(num_qubits=2, reps=2)
        estimator = StatevectorEstimator(seed=self._seed)
        vqe = VQE(
            estimator=estimator,
            ansatz=ansatz,
            optimizer=COBYLA(maxiter=self._maxiter),
        )
        vqe_result = vqe.compute_minimum_eigenvalue(hamiltonian)
        vqe_energy = float(np.real(vqe_result.eigenvalue))

        # Lower ground energy relative to healthy baseline indicates stronger coupled stress.
        energy_drop = max(0.0, self._baseline_energy - vqe_energy)
        stress_score = float(min(1.0, energy_drop / 2.2))

        return VqeRiskAssessment(
            vqe_ground_energy=round(vqe_energy, 6),
            exact_ground_energy=round(exact_np_energy, 6),
            numpy_eigensolver_energy=round(qiskit_exact_energy, 6),
            energy_error=round(abs(vqe_energy - exact_np_energy), 6),
            stress_score=round(stress_score, 4),
            is_hermitian=hermitian_ok,
            ansatz_depth=ansatz.decompose().depth(),
            pauli_terms=[
                (str(label), round(float(np.real(coeff)), 4))
                for label, coeff in hamiltonian.to_list()
            ],
        )
