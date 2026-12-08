"""Unit and API integration tests for the Quantum bounded context."""

import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from app import create_app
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

DEVICE_KEY = "quantum-test-key"
COLLAR_ID = "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93"
PANEL_ID = "bf6c7b5d-5c8a-4ba6-8fcc-6a7b8c9daeb5"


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


class QuantumApiTestCase(unittest.TestCase):
    def test_quantum_endpoints_and_wokwi_quantum_alert_integration(self):
        with tempfile.TemporaryDirectory(prefix="ichu-quantum-test-", ignore_cleanup_errors=True) as tmpdir:
            env = {
                "APP_ENV": "development",
                "DATABASE_PATH": os.path.join(tmpdir, "quantum.db"),
                "SEED_DEVELOPMENT_DATA": "true",
                "DEVELOPMENT_DEVICE_API_KEY": DEVICE_KEY,
                "CLOUD_API_BASE_URL": "",
                "QUANTUM_ALERTS_ENABLED": "true",
            }
            with patch.dict(os.environ, env, clear=False):
                app = create_app()
                app.testing = True
                client = app.test_client()

                # 1. Direct quantum analysis endpoint
                sample_resp = client.post(
                    "/api/v1/quantum/analyze-reading",
                    json={
                        "body_temperature": 39.3,
                        "activity_index": 84.0,
                        "heart_rate": 84.0,
                        "methane_index": 20.0,
                    },
                )
                self.assertEqual(sample_resp.status_code, 200)
                self.assertEqual(sample_resp.json["qml"]["label"], "possible_estrus")
                self.assertTrue(sample_resp.json["vqe"]["is_hermitian"])

                # 2. Wokwi-compatible telemetry POST triggers QML alert without cloud rules
                telemetry_resp = client.post(
                    "/api/v1/monitoring/telemetry-readings",
                    json={
                        "device_id": COLLAR_ID,
                        "event_id": "wokwi-estrus-0001",
                        "recorded_at": "2026-12-05T15:00:00Z",
                        "body_temperature": 39.3,
                        "activity_index": 84.0,
                        "heart_rate": 84.0,
                        "methane_index": 20.0,
                        "position": {"latitude": -16.5, "longitude": -68.1, "accuracy_meters": 4.0},
                    },
                    headers={"X-API-Key": DEVICE_KEY},
                )
                self.assertEqual(telemetry_resp.status_code, 201)
                self.assertEqual(len(telemetry_resp.json["alerts"]), 1)
                self.assertEqual(telemetry_resp.json["alerts"][0]["type"], "Activity")
                self.assertEqual(telemetry_resp.json["alerts"][0]["severity"], "Warning")

                # 3. Alert panel polling endpoint sees the quantum-raised alert
                alerts_resp = client.get(
                    f"/api/v1/monitoring/alerts?device_id={PANEL_ID}&limit=5",
                    headers={"X-API-Key": DEVICE_KEY},
                )
                self.assertEqual(alerts_resp.status_code, 200)
                self.assertEqual(len(alerts_resp.json["alerts"]), 1)

                # 4. Health analysis over SQLite telemetry
                health_resp = client.get(f"/api/v1/quantum/health-analysis?device_id={COLLAR_ID}")
                self.assertEqual(health_resp.status_code, 200)
                self.assertEqual(health_resp.json["readingsAnalyzed"], 1)

                # 5. QAOA + Simulated Annealing dispatch plan
                dispatch_resp = client.get("/api/v1/quantum/dispatch-plan?k=2")
                self.assertEqual(dispatch_resp.status_code, 200)
                self.assertEqual(len(dispatch_resp.json["qaoa"]["selected_device_ids"]), 2)
                ocean = dispatch_resp.json["oceanAnnealing"]
                self.assertEqual(
                    [result["sampler"] for result in ocean],
                    ["simulated_annealing", "path_integral_annealing"],
                )
                for result in ocean:
                    self.assertTrue(result["feasible"])
                    self.assertEqual(len(result["selected_device_ids"]), 2)

                noise_resp = client.get("/api/v1/quantum/noise-analysis?two_qubit_error=0.01")
                self.assertEqual(noise_resp.status_code, 200)
                self.assertIn("mitigated_error", noise_resp.json["vqe"])
                self.assertIn("optimal_probability", noise_resp.json["qaoa"])
                bad_noise = client.get("/api/v1/quantum/noise-analysis?two_qubit_error=abc")
                self.assertEqual(bad_noise.status_code, 400)

                # 6. Full benchmark summary
                bench_resp = client.get("/api/v1/quantum/benchmark")
                self.assertEqual(bench_resp.status_code, 200)
                self.assertIn("qml", bench_resp.json)
                self.assertIn("vqeStressTest", bench_resp.json)
                self.assertIn("dispatchOptimization", bench_resp.json)


if __name__ == "__main__":
    unittest.main()
