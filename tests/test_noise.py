"""Tests for the noise model, gate folding, and noisy VQE and QAOA."""

import unittest

from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator

from quantum.domain.noise import (
    build_noise_model,
    evaluate_qaoa_under_noise,
    evaluate_vqe_under_noise,
    fold_circuit,
)
from quantum.domain.qaoa_routing import CollarNode
from quantum.domain.vqe_health import CollarSensorSample

STRESS = CollarSensorSample(40.3, 85.0, 108.0, 75.0)
HERD = [
    CollarNode("cow-01", -16.5015, -68.1012, 0.25),
    CollarNode("cow-02", -16.5042, -68.0975, 0.82),
    CollarNode("cow-03", -16.4988, -68.1035, 0.94),
    CollarNode("cow-04", -16.5060, -68.1050, 0.40),
]


class NoiseModelTestCase(unittest.TestCase):
    def test_noise_model_covers_native_gates_and_readout(self):
        model = build_noise_model(0.01)
        self.assertEqual(set(model.noise_instructions), {"cx", "sx", "x", "measure"})
        self.assertTrue(build_noise_model(0.0).is_ideal())

    def test_noise_model_rejects_invalid_error_rates(self):
        for value in (-0.1, 0.5):
            with self.assertRaises(ValueError):
                build_noise_model(value)

    def test_folding_keeps_the_unitary_and_triples_the_gates(self):
        circuit = QuantumCircuit(2)
        circuit.h(0)
        circuit.cx(0, 1)
        circuit.ry(0.3, 1)
        folded = fold_circuit(circuit, 3)
        self.assertTrue(Operator(folded).equiv(Operator(circuit)))
        self.assertEqual(folded.size(), 3 * circuit.size())
        with self.assertRaises(ValueError):
            fold_circuit(circuit, 2)


class NoisyAlgorithmsTestCase(unittest.TestCase):
    def test_noiseless_vqe_matches_the_exact_energy(self):
        result = evaluate_vqe_under_noise(STRESS, 0.0)
        self.assertAlmostEqual(result.exact_energy, -3.990052, places=5)
        self.assertLess(result.noisy_error, 0.05)

    def test_zero_noise_extrapolation_reduces_the_vqe_error(self):
        result = evaluate_vqe_under_noise(STRESS, 0.02)
        self.assertGreater(result.noisy_error, 0.05)
        self.assertLess(result.mitigated_error, result.noisy_error)
        self.assertEqual(len(result.folded_energies), 3)
        # More folding means more noise, so the energy rises toward zero.
        self.assertLess(result.folded_energies[0], result.folded_energies[2])

    def test_noiseless_qaoa_beats_a_random_guess(self):
        result = evaluate_qaoa_under_noise(HERD, 0.0)
        self.assertGreater(result.optimal_probability, result.random_guess_probability)
        self.assertEqual(result.approximation_ratio, 1.0)
        self.assertGreater(result.two_qubit_gate_count, 0)


if __name__ == "__main__":
    unittest.main()
