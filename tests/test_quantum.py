"""Unit tests for the Quantum bounded context."""

import unittest

import numpy as np

from quantum.domain.annealing_comparison import solve_dispatch_with_simulated_annealing
from quantum.domain.linear_algebra import (
    HADAMARD,
    PAULI_X,
    PAULI_Z,
    QuantumStateSimulator,
    expectation_value,
    ground_state_eigen,
    is_hermitian,
    is_unitary,
    tensor_product,
)
from quantum.domain.qaoa_routing import CollarNode, QaoaDispatchOptimizer
from quantum.domain.qml_estrus import QuantumEstrusClassifier
from quantum.domain.vqe_health import CollarSensorSample, VqeHealthEvaluator


class QuantumLinearAlgebraTestCase(unittest.TestCase):
    def test_unitary_and_hermitian_checks(self):
        self.assertTrue(is_unitary(HADAMARD))
        self.assertTrue(is_unitary(PAULI_X))
        self.assertTrue(is_hermitian(PAULI_Z))
        self.assertFalse(is_unitary(np.array([[1.0, 1.0], [0.0, 1.0]])))
        self.assertFalse(is_hermitian(np.array([[0.0, 1.0], [0.0, 0.0]])))

    def test_bell_state_probabilities_and_zz_expectation(self):
        sim = QuantumStateSimulator(num_qubits=2)
        sim.apply_gate(HADAMARD, 0)
        sim.apply_cnot(0, 1)
        probs = sim.probabilities()

        self.assertAlmostEqual(probs["00"], 0.5, places=6)
        self.assertAlmostEqual(probs["11"], 0.5, places=6)
        self.assertAlmostEqual(probs["01"], 0.0, places=6)
        self.assertAlmostEqual(probs["10"], 0.0, places=6)
        self.assertAlmostEqual(
            expectation_value(sim.state, tensor_product(PAULI_Z, PAULI_Z)), 1.0, places=6
        )

    def test_ground_state_eigen_for_pauli_z(self):
        energy, eigenvector = ground_state_eigen(PAULI_Z)
        self.assertAlmostEqual(energy, -1.0, places=6)
        self.assertAlmostEqual(abs(eigenvector[1]), 1.0, places=6)


class VqeHealthTestCase(unittest.TestCase):
    def test_vqe_approximates_exact_ground_energy_and_scores_stress(self):
        evaluator = VqeHealthEvaluator(maxiter=80, seed=42)
        healthy = evaluator.evaluate(
            CollarSensorSample(
                body_temperature=38.5, activity_index=45.0, heart_rate=65.0, methane_index=18.0
            )
        )
        stressed = evaluator.evaluate(
            CollarSensorSample(
                body_temperature=40.5, activity_index=85.0, heart_rate=115.0, methane_index=80.0
            )
        )

        self.assertTrue(healthy.is_hermitian)
        self.assertTrue(stressed.is_hermitian)
        self.assertLess(healthy.energy_error, 0.05)
        self.assertLess(stressed.energy_error, 0.05)
        self.assertGreater(stressed.stress_score, healthy.stress_score)


class QmlEstrusTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.classifier = QuantumEstrusClassifier(samples_per_class=16, seed=42)

    def test_benchmark_reports_high_accuracy(self):
        bench = self.classifier.benchmark
        self.assertEqual(bench.num_qubits, 4)
        self.assertGreaterEqual(bench.qsvc_accuracy, 0.80)
        self.assertGreaterEqual(bench.classical_svc_accuracy, 0.80)

    def test_predicts_normal_estrus_and_critical_samples(self):
        normal_pred = self.classifier.predict(
            CollarSensorSample(
                body_temperature=38.6, activity_index=40.0, heart_rate=65.0, methane_index=18.0
            )
        )
        estrus_pred = self.classifier.predict(
            CollarSensorSample(
                body_temperature=39.3, activity_index=84.0, heart_rate=84.0, methane_index=22.0
            )
        )
        critical_pred = self.classifier.predict(
            CollarSensorSample(
                body_temperature=40.6, activity_index=25.0, heart_rate=110.0, methane_index=82.0
            )
        )

        self.assertEqual(normal_pred.label, "normal")
        self.assertEqual(estrus_pred.label, "possible_estrus")
        self.assertEqual(critical_pred.label, "critical_anomaly")


class QaoaAndAnnealingTestCase(unittest.TestCase):
    def test_qaoa_and_annealing_optimize_herd_dispatch(self):
        nodes = [
            CollarNode("cow-a", -16.500, -68.100, 0.15, "normal"),
            CollarNode("cow-b", -16.501, -68.101, 0.92, "critical_anomaly"),
            CollarNode("cow-c", -16.502, -68.102, 0.85, "possible_estrus"),
            CollarNode("cow-d", -16.510, -68.110, 0.20, "normal"),
        ]
        qaoa_plan = QaoaDispatchOptimizer(reps=1, maxiter=60, seed=42).optimize(nodes, select_count=2)
        annealing = solve_dispatch_with_simulated_annealing(nodes, select_count=2, seed=42)

        self.assertEqual(len(qaoa_plan.selected_device_ids), 2)
        self.assertGreaterEqual(qaoa_plan.approximation_ratio, 0.80)
        self.assertEqual(len(qaoa_plan.ordered_route), 2)
        self.assertEqual(len(annealing.annealing_selected_device_ids), 2)
