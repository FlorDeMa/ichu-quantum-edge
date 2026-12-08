"""Tests for the quantum benchmark report script."""

import unittest

from scripts.run_quantum_benchmark import (
    VQE_SCENARIOS,
    _mean_std,
    _random_herd,
    benchmark_vqe,
)


class QuantumBenchmarkScriptTestCase(unittest.TestCase):
    def test_mean_std_formats_single_and_multiple_values(self):
        self.assertEqual(_mean_std([0.5]), "0.500 ± 0.000")
        self.assertEqual(_mean_std([1.0, 0.0]), "0.500 ± 0.707")

    def test_random_herd_is_reproducible(self):
        self.assertEqual(_random_herd(4, seed=7), _random_herd(4, seed=7))
        self.assertEqual(len({node.device_id for node in _random_herd(6, seed=1)}), 6)

    def test_vqe_table_has_one_row_per_scenario(self):
        lines = benchmark_vqe()
        self.assertEqual(len(lines), 2 + len(VQE_SCENARIOS))
        for (name, _), row in zip(VQE_SCENARIOS, lines[2:]):
            self.assertTrue(row.startswith(f"| {name} |"))


if __name__ == "__main__":
    unittest.main()
