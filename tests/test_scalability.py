"""Tests for the dispatch scaling solvers and the kernel concentration experiment."""

import unittest
from itertools import product

import numpy as np

from quantum.domain.qaoa_routing import build_dispatch_quadratic_program
from quantum.domain.scalability import (
    SCALING_SAMPLERS,
    build_scaled_bqm,
    dispatch_instance_from_nodes,
    kernel_concentration,
    random_dispatch_instance,
    solve_brute_force,
    solve_exact_milp,
    solve_local_search,
    solve_top_risk,
    solve_with_ocean,
    tight_scaled_penalty,
    zz_kernel_matrix,
)
from scripts.run_quantum_benchmark import _random_herd
from scripts.run_scalability_benchmark import dispatch_table, kernel_table


class DispatchInstanceTestCase(unittest.TestCase):
    def test_matches_the_dispatch_quadratic_program_for_two_collars(self):
        herd = _random_herd(6, seed=1)
        instance = dispatch_instance_from_nodes(herd, select_count=2)
        program = build_dispatch_quadratic_program(herd, 2)
        for pair in ((0, 1), (2, 5), (3, 4)):
            state = [1 if index in pair else 0 for index in range(6)]
            self.assertAlmostEqual(
                instance.objective(pair), program.objective.evaluate(state), places=5
            )

    def test_random_instance_is_reproducible_and_visits_a_tenth(self):
        first = random_dispatch_instance(50, seed=3)
        second = random_dispatch_instance(50, seed=3)
        np.testing.assert_array_equal(first.risks, second.risks)
        self.assertEqual(first.select_count, 5)
        self.assertEqual(random_dispatch_instance(12, seed=0).select_count, 2)
        self.assertAlmostEqual(float(first.distances.max()), 1.0)

    def test_rejects_invalid_sizes(self):
        with self.assertRaises(ValueError):
            random_dispatch_instance(1, seed=0)
        with self.assertRaises(ValueError):
            dispatch_instance_from_nodes(_random_herd(3, seed=0), select_count=4)


class ScaledQuboTestCase(unittest.TestCase):
    def test_energy_is_minus_objective_on_feasible_states(self):
        instance = random_dispatch_instance(8, seed=2, select_fraction=0.375)
        bqm = build_scaled_bqm(instance)
        selected = (0, 3, 5)
        state = {index: int(index in selected) for index in range(8)}
        self.assertAlmostEqual(bqm.energy(state), -instance.objective(selected), places=9)

    def test_tight_penalty_keeps_the_ground_state_feasible(self):
        for seed, weight in product(range(3), (0.25, 2.0)):
            instance = random_dispatch_instance(9, seed, select_fraction=0.34, distance_weight=weight)
            bqm = build_scaled_bqm(instance, tight_scaled_penalty(instance))
            states = np.array(list(product((0, 1), repeat=9)))
            energies = bqm.energies((states, list(range(9))))
            ground = states[int(np.argmin(energies))]
            self.assertEqual(int(ground.sum()), instance.select_count)
            optimum = solve_brute_force(instance)
            self.assertEqual(tuple(np.flatnonzero(ground)), optimum.selected)


class DispatchSolversTestCase(unittest.TestCase):
    def setUp(self):
        self.instance = random_dispatch_instance(12, seed=4, select_fraction=0.25, distance_weight=1.0)
        self.optimum = solve_brute_force(self.instance)

    def test_exact_milp_matches_brute_force(self):
        result = solve_exact_milp(self.instance, time_limit=30)
        self.assertEqual(result.status, "optimal")
        self.assertAlmostEqual(result.objective, self.optimum.objective, places=6)
        self.assertAlmostEqual(result.upper_bound, self.optimum.objective, places=4)

    def test_local_search_improves_on_top_risk(self):
        top = solve_top_risk(self.instance)
        local = solve_local_search(self.instance)
        self.assertEqual(len(local.selected), self.instance.select_count)
        self.assertGreaterEqual(local.objective, top.objective - 1e-12)
        self.assertLessEqual(local.objective, self.optimum.objective + 1e-12)

    def test_ocean_samplers_return_feasible_dispatches(self):
        for name in SCALING_SAMPLERS:
            result = solve_with_ocean(self.instance, name, num_reads=10, seed=1)
            self.assertEqual(result.status, "feasible", name)
            self.assertEqual(len(result.selected), self.instance.select_count, name)
            self.assertLessEqual(result.objective, self.optimum.objective + 1e-12, name)

    def test_tabu_finds_the_small_optimum(self):
        result = solve_with_ocean(self.instance, "tabu", num_reads=10, seed=1)
        self.assertAlmostEqual(result.objective, self.optimum.objective, places=6)

    def test_rejects_unknown_sampler(self):
        with self.assertRaises(ValueError):
            solve_with_ocean(self.instance, "qpu")

    def test_brute_force_refuses_huge_enumerations(self):
        with self.assertRaises(ValueError):
            solve_brute_force(random_dispatch_instance(200, seed=0))


class KernelConcentrationTestCase(unittest.TestCase):
    def test_kernel_matrix_is_a_fidelity_matrix(self):
        features = np.random.default_rng(0).uniform(0, np.pi, size=(5, 3))
        kernel = zz_kernel_matrix(features)
        np.testing.assert_allclose(np.diag(kernel), 1.0, atol=1e-9)
        np.testing.assert_allclose(kernel, kernel.T, atol=1e-12)
        self.assertTrue(((kernel >= -1e-12) & (kernel <= 1 + 1e-12)).all())

    def test_variance_shrinks_with_qubits_and_bandwidth_helps(self):
        small = kernel_concentration(2)
        large = kernel_concentration(8)
        narrow = kernel_concentration(8, bandwidth=0.1)
        self.assertLess(large.quantum_variance, small.quantum_variance / 100)
        self.assertGreater(narrow.quantum_variance, large.quantum_variance * 10)
        self.assertGreater(large.classical_variance, large.quantum_variance)


class ScalabilityScriptTestCase(unittest.TestCase):
    def test_dispatch_table_has_one_row_per_size(self):
        lines = dispatch_table(1.0, sizes=(12, 20), seeds=(0,), time_limit=5)
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[2].startswith("| 12 | 2 |"))
        self.assertIn("(1/1 optimal)", lines[2])

    def test_kernel_table_has_one_row_per_qubit_count(self):
        lines = kernel_table((2, 3))
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[3].startswith("| 3 |"))


if __name__ == "__main__":
    unittest.main()
