"""Tests for the hardware experiments, run offline on Aer and a generic backend."""

import unittest
from types import SimpleNamespace

import numpy as np
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit.quantum_info import Statevector
from qiskit.transpiler import generate_preset_pass_manager
from qiskit_aer import AerSimulator

from quantum.domain.hardware import (
    DISPATCH_HERD,
    build_dispatch_experiment,
    build_kernel_experiment,
    build_vqe_experiment,
    dispatch_probabilities,
    fold_with_barriers,
    kernel_estimate,
    linear_zero_noise,
    two_qubit_gate_count,
)
from scripts.run_ibm_hardware import build_report, prepare


class KernelExperimentTestCase(unittest.TestCase):
    def test_ideal_sampling_matches_the_exact_kernel(self):
        pairs = build_kernel_experiment(qubits=(2, 3))
        simulator = AerSimulator(seed_simulator=1)
        for pair in pairs:
            counts = simulator.run(pair.circuit, shots=20000).result().get_counts()
            self.assertAlmostEqual(kernel_estimate(counts, pair.num_qubits), pair.exact, delta=0.02)

    def test_near_pairs_overlap_more_than_random_pairs(self):
        pairs = build_kernel_experiment(qubits=(4,))
        near = [p.exact for p in pairs if p.kind == "near"]
        far = [p.exact for p in pairs if p.kind == "random"]
        self.assertGreater(min(near), max(far))


class DispatchExperimentTestCase(unittest.TestCase):
    def setUp(self):
        self.experiment = build_dispatch_experiment()

    def test_optimized_angles_beat_a_random_guess(self):
        self.assertEqual(len(self.experiment.feasible_keys), 6)
        self.assertGreater(self.experiment.ideal_optimal_probability,
                           1.5 * self.experiment.random_guess_probability)
        self.assertIn(self.experiment.optimal_key, self.experiment.feasible_keys)

    def test_optimal_key_selects_the_two_riskiest_nearby_collars(self):
        chosen = [DISPATCH_HERD[i].device_id for i, bit in enumerate(reversed(self.experiment.optimal_key))
                  if bit == "1"]
        self.assertEqual(chosen, ["collar-1", "collar-3"])

    def test_probabilities_from_counts(self):
        counts = {self.experiment.optimal_key: 30, "1111": 50, "0011": 20}
        optimal, feasible = dispatch_probabilities(counts, self.experiment)
        self.assertAlmostEqual(optimal, 0.30)
        self.assertAlmostEqual(feasible, 0.50)


class VqeExperimentTestCase(unittest.TestCase):
    def test_noiseless_optimum_reaches_the_ground_energy(self):
        experiment = build_vqe_experiment()
        self.assertAlmostEqual(experiment.ideal_energy, experiment.exact_energy, places=5)
        self.assertEqual(experiment.circuit.num_parameters, 0)

    def test_folds_survive_transpilation_and_keep_the_state(self):
        experiment = build_vqe_experiment()
        pass_manager = generate_preset_pass_manager(optimization_level=3, basis_gates=["cz", "rz", "sx", "x"])
        counts = []
        for scale in (1, 3, 5):
            folded = fold_with_barriers(experiment.circuit, scale)
            self.assertTrue(Statevector(folded).equiv(Statevector(experiment.circuit)))
            counts.append(two_qubit_gate_count(pass_manager.run(folded)))
        self.assertEqual(counts[1], 3 * counts[0])
        self.assertEqual(counts[2], 5 * counts[0])
        with self.assertRaises(ValueError):
            fold_with_barriers(experiment.circuit, 2)

    def test_linear_zero_noise_recovers_the_intercept(self):
        self.assertAlmostEqual(linear_zero_noise((1, 3, 5), (-2.8, -2.6, -2.4)), -2.9)


class HardwareJobBookkeepingTestCase(unittest.TestCase):
    def test_job_ids_are_saved_for_a_later_collect(self):
        import json

        from scripts import run_ibm_hardware

        backend = SimpleNamespace(name="ibm_test")
        sampler = SimpleNamespace(job_id=lambda: "sampler-xyz")
        estimators = {"folded": SimpleNamespace(job_id=lambda: "est-1")}
        path = run_ibm_hardware.save_job_ids(backend, 4000, sampler, estimators)
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved, {"backend": "ibm_test", "shots": 4000, "sampler": "sampler-xyz",
                                     "estimator": {"folded": "est-1"}})
        finally:
            path.unlink()

    def test_circuits_come_from_the_job_inputs_when_available(self):
        from scripts.run_ibm_hardware import _circuits_of

        job = SimpleNamespace(inputs={"pubs": [("a", None, 10), ("b", None, 10)]})
        self.assertEqual(_circuits_of(job, ["x", "y"]), ["a", "b"])
        self.assertEqual(_circuits_of(SimpleNamespace(), ["x", "y"]), ["x", "y"])
        self.assertEqual(_circuits_of(job, ["x"]), ["x"])


class HardwareScriptTestCase(unittest.TestCase):
    def test_prepare_and_report_on_a_generic_backend(self):
        backend = GenericBackendV2(num_qubits=10, seed=3)
        plan = prepare(backend)
        self.assertEqual(len(plan["kernel_isa"]), 12)
        self.assertEqual(len(plan["folded"]), 3)
        counts = [{"0" * pair.num_qubits: 60, "1" * pair.num_qubits: 40} for pair in plan["kernel"]]
        counts.append({plan["dispatch"].optimal_key: 25, "1111": 75})
        job = SimpleNamespace(job_id=lambda: "job-1", metrics=lambda: {"usage": {"quantum_seconds": 12}})
        report = build_report(backend, plan, counts, None, ([-2.8, -2.6, -2.4], -2.88), False, [job], 100)
        self.assertIn("`job-1`", report)
        self.assertIn("QPU time reported by IBM: 12 s", report)
        self.assertIn("| Hardware | 0.250 | 0.250 |", report)
        self.assertIn("IBM built-in ZNE", report)
        self.assertIn(f"| 2 | near | {plan['kernel'][0].exact:.3f} | 0.600 |", report)
        np.testing.assert_allclose(plan["vqe"].ideal_energy, plan["vqe"].exact_energy, atol=1e-5)


if __name__ == "__main__":
    unittest.main()
