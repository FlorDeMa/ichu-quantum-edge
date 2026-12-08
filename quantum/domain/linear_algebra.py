"""Pure NumPy linear algebra primitives and multi-qubit statevector simulator."""

from dataclasses import dataclass
from math import sqrt

import numpy as np

IDENTITY_2 = np.eye(2, dtype=np.complex128)
PAULI_X = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.complex128)
PAULI_Y = np.array([[0.0, -1.0j], [1.0j, 0.0]], dtype=np.complex128)
PAULI_Z = np.array([[1.0, 0.0], [0.0, -1.0]], dtype=np.complex128)
HADAMARD = np.array([[1.0, 1.0], [1.0, -1.0]], dtype=np.complex128) / sqrt(2.0)


def is_unitary(matrix: np.ndarray, atol: float = 1e-9) -> bool:
    """Return whether a square complex matrix satisfies U^dagger U = I."""
    arr = np.asarray(matrix, dtype=np.complex128)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] == 0:
        return False
    identity = np.eye(arr.shape[0], dtype=np.complex128)
    return bool(np.allclose(arr.conj().T @ arr, identity, atol=atol))


def is_hermitian(matrix: np.ndarray, atol: float = 1e-9) -> bool:
    """Return whether a square complex matrix satisfies H^dagger = H."""
    arr = np.asarray(matrix, dtype=np.complex128)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] == 0:
        return False
    return bool(np.allclose(arr.conj().T, arr, atol=atol))


def normalize_state(state: np.ndarray) -> np.ndarray:
    """Normalize a statevector in Hilbert space so ||psi||_2 = 1."""
    vec = np.asarray(state, dtype=np.complex128).reshape(-1)
    norm = float(np.linalg.norm(vec))
    if norm <= 0.0:
        raise ValueError("Statevector norm must be positive")
    return vec / norm


def tensor_product(*operators: np.ndarray) -> np.ndarray:
    """Compute the Kronecker tensor product of one or more operators or states."""
    if not operators:
        raise ValueError("At least one operator is required")
    result = np.asarray(operators[0], dtype=np.complex128)
    for op in operators[1:]:
        result = np.kron(result, np.asarray(op, dtype=np.complex128))
    return result


def embed_single_qubit_gate(gate: np.ndarray, target_qubit: int, num_qubits: int) -> np.ndarray:
    """Lift a 2x2 single-qubit unitary gate into the 2^n-dimensional Hilbert space."""
    if not is_unitary(gate) or np.asarray(gate).shape != (2, 2):
        raise ValueError("Gate must be a 2x2 unitary matrix")
    if not 0 <= target_qubit < num_qubits:
        raise ValueError(f"target_qubit {target_qubit} out of range for {num_qubits} qubits")
    factors = [
        gate if qubit == target_qubit else IDENTITY_2
        for qubit in range(num_qubits)
    ]
    return tensor_product(*factors)


def build_cnot_matrix(control_qubit: int, target_qubit: int, num_qubits: int) -> np.ndarray:
    """Build the 2^n x 2^n unitary matrix for a CNOT gate."""
    if control_qubit == target_qubit:
        raise ValueError("Control and target qubits must differ")
    if not (0 <= control_qubit < num_qubits and 0 <= target_qubit < num_qubits):
        raise ValueError("Qubit index out of range")
    proj_0 = np.array([[1.0, 0.0], [0.0, 0.0]], dtype=np.complex128)
    proj_1 = np.array([[0.0, 0.0], [0.0, 1.0]], dtype=np.complex128)
    term_0 = tensor_product(
        *[proj_0 if q == control_qubit else IDENTITY_2 for q in range(num_qubits)]
    )
    term_1 = tensor_product(
        *[
            proj_1 if q == control_qubit else (PAULI_X if q == target_qubit else IDENTITY_2)
            for q in range(num_qubits)
        ]
    )
    return term_0 + term_1


def expectation_value(state: np.ndarray, observable: np.ndarray) -> float:
    """Compute <psi|H|psi> for a normalized statevector and Hermitian observable."""
    if not is_hermitian(observable):
        raise ValueError("Observable must be Hermitian")
    psi = normalize_state(state)
    value = np.vdot(psi, np.asarray(observable, dtype=np.complex128) @ psi)
    return float(np.real(value))


def ground_state_eigen(hamiltonian: np.ndarray) -> tuple[float, np.ndarray]:
    """Return the exact minimum eigenvalue and eigenvector of a Hermitian Hamiltonian."""
    arr = np.asarray(hamiltonian, dtype=np.complex128)
    if not is_hermitian(arr):
        raise ValueError("Hamiltonian must be Hermitian")
    eigenvalues, eigenvectors = np.linalg.eigh(arr)
    min_index = int(np.argmin(eigenvalues))
    return float(np.real(eigenvalues[min_index])), eigenvectors[:, min_index]


@dataclass
class QuantumStateSimulator:
    """Minimal multi-qubit statevector simulator built purely with NumPy."""

    num_qubits: int

    def __post_init__(self) -> None:
        if self.num_qubits < 1 or self.num_qubits > 8:
            raise ValueError("num_qubits must be between 1 and 8")
        self.reset()

    def reset(self) -> None:
        """Reset register to the computational basis state |0...0>."""
        dim = 2 ** self.num_qubits
        self.state = np.zeros(dim, dtype=np.complex128)
        self.state[0] = 1.0 + 0.0j

    def apply_gate(self, gate: np.ndarray, target_qubit: int) -> np.ndarray:
        """Apply a single-qubit unitary gate and update the statevector."""
        operator = embed_single_qubit_gate(gate, target_qubit, self.num_qubits)
        self.state = normalize_state(operator @ self.state)
        return self.state

    def apply_cnot(self, control_qubit: int, target_qubit: int) -> np.ndarray:
        """Apply a CNOT gate and update the statevector."""
        operator = build_cnot_matrix(control_qubit, target_qubit, self.num_qubits)
        self.state = normalize_state(operator @ self.state)
        return self.state

    def probabilities(self) -> dict[str, float]:
        """Return Born-rule measurement probabilities keyed by bitstring."""
        probs = np.abs(self.state) ** 2
        return {
            format(index, f"0{self.num_qubits}b"): float(prob)
            for index, prob in enumerate(probs)
        }
