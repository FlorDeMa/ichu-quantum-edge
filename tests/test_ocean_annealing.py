"""Tests for the D-Wave Ocean annealing solver of the dispatch QUBO."""

import unittest
from itertools import product

import dimod

from quantum.domain.ocean_annealing import (
    OCEAN_SAMPLERS,
    annealing_beta_range,
    build_dispatch_bqm,
    solve_dispatch_with_ocean,
    tight_dispatch_penalty,
)
from quantum.domain.qaoa_routing import CollarNode

HERD = [
    CollarNode("cow-01", -16.5015, -68.1012, 0.25),
    CollarNode("cow-02", -16.5042, -68.0975, 0.82),
    CollarNode("cow-03", -16.4988, -68.1035, 0.94),
    CollarNode("cow-04", -16.5060, -68.1050, 0.40),
    CollarNode("cow-05", -16.5001, -68.0990, 0.71),
    CollarNode("cow-06", -16.5072, -68.1003, 0.15),
]


def _exact_best_pair(nodes):
    _, program, _ = build_dispatch_bqm(nodes, 2)
    states = [list(bits) for bits in product((0, 1), repeat=len(nodes))]
    feasible = [state for state in states if program.is_feasible(state)]
    best = max(feasible, key=program.objective.evaluate)
    return {node.device_id for node, bit in zip(nodes, best) if bit}


class OceanAnnealingTestCase(unittest.TestCase):
    def test_bqm_energy_is_the_negated_objective_on_feasible_states(self):
        for mode in ("tight", "qiskit_auto"):
            bqm, program, _ = build_dispatch_bqm(HERD, 2, penalty_mode=mode)
            for bits in product((0, 1), repeat=len(HERD)):
                state = list(bits)
                if program.is_feasible(state):
                    energy = bqm.energy(dict(enumerate(state)))
                    self.assertAlmostEqual(energy, -program.objective.evaluate(state), places=6)

    def test_tight_penalty_keeps_the_ground_state_feasible_and_optimal(self):
        bqm, _, penalty = build_dispatch_bqm(HERD, 2, penalty_mode="tight")
        self.assertAlmostEqual(penalty, tight_dispatch_penalty(HERD))
        ground = dimod.ExactSolver().sample(bqm).first.sample
        selected = {HERD[index].device_id for index, bit in ground.items() if bit}
        self.assertEqual(selected, _exact_best_pair(HERD))

    def test_tight_penalty_is_smaller_than_the_automatic_one(self):
        _, _, tight = build_dispatch_bqm(HERD, 2, penalty_mode="tight")
        _, _, automatic = build_dispatch_bqm(HERD, 2, penalty_mode="qiskit_auto")
        self.assertLess(tight, automatic)

    def test_beta_range_goes_from_hot_to_cold(self):
        bqm, _, _ = build_dispatch_bqm(HERD, 2)
        hot, cold = annealing_beta_range(bqm)
        self.assertLess(hot, 1.0)
        self.assertGreater(cold, 100.0)

    def test_local_ocean_samplers_find_the_optimal_pair(self):
        expected = _exact_best_pair(HERD)
        for name in OCEAN_SAMPLERS:
            with self.subTest(sampler=name):
                result = solve_dispatch_with_ocean(HERD, 2, sampler_name=name, num_reads=20)
                self.assertTrue(result.feasible)
                self.assertEqual(set(result.selected_device_ids), expected)
                self.assertEqual(result.num_reads, 20)
                self.assertEqual(result.num_variables, len(HERD))

    def test_any_dimod_sampler_can_be_injected(self):
        result = solve_dispatch_with_ocean(HERD, 2, sampler=dimod.ExactSolver(), num_reads=1)
        self.assertEqual(result.sampler, "ExactSolver")
        self.assertEqual(set(result.selected_device_ids), _exact_best_pair(HERD))

    def test_unknown_sampler_and_penalty_mode_are_rejected(self):
        with self.assertRaises(ValueError):
            solve_dispatch_with_ocean(HERD, 2, sampler_name="quantum_magic")
        with self.assertRaises(ValueError):
            build_dispatch_bqm(HERD, 2, penalty_mode="huge")


if __name__ == "__main__":
    unittest.main()
