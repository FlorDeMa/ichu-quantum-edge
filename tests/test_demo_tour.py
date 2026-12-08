"""Tests for the guided demo tour script, with a fake edge instead of HTTP."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts.demo_quantum_tour import SCENES, Tour, bar, main, short

COLLAR = "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93"


class FakeResponse:
    def __init__(self, body, status_code=200):
        self._body = body
        self.status_code = status_code

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"HTTP {self.status_code}")


class FakeEdge:
    """Answer each endpoint the tour calls with a minimal valid body."""

    def __init__(self):
        self.readings = []

    def post(self, url, json=None, headers=None, timeout=None):
        if url.endswith("/telemetry-readings"):
            self.readings.append(json)
            alerts = [{"type": "Activity", "severity": "Warning"}] if json["activity_index"] > 70 else []
            return FakeResponse({"alerts": alerts}, 201)
        label = "possible_estrus" if json["activity_index"] > 70 else "normal"
        return FakeResponse({
            "qml": {"label": label, "confidence": 0.9,
                    "probabilities": {"normal": 0.1, "possible_estrus": 0.9, "critical_anomaly": 0.0}},
            "vqe": {"vqe_ground_energy": -3.99, "exact_ground_energy": -3.99, "energy_error": 0.0,
                    "stress_score": 1.0},
        })

    def get(self, url, params=None, headers=None, timeout=None):
        if url.endswith("/status"):
            return FakeResponse({"status": "ok"})
        if url.endswith("/alerts"):
            return FakeResponse({"alerts": [{"type": "Activity", "severity": "Warning",
                                             "raised_at": "2026-12-08T00:00:00Z", "device_id": COLLAR}]})
        if url.endswith("/dispatch-plan"):
            plan = {"exact_selected_device_ids": [COLLAR, "virtual-cow-03"],
                    "selected_device_ids": [COLLAR, "virtual-cow-03"], "approximation_ratio": 1.0,
                    "ordered_route": ["virtual-cow-03", COLLAR]}
            ocean = [{"sampler": "simulated_annealing", "selected_device_ids": [COLLAR], "penalty": 1.29}]
            return FakeResponse({"qaoa": plan, "oceanAnnealing": ocean})
        return FakeResponse({
            "vqe": {"noisy_error": 0.11, "mitigated_error": 0.02},
            "qaoa": {"optimal_probability": 0.13, "random_guess_probability": 0.06},
        })


class DemoTourTestCase(unittest.TestCase):
    def test_helpers_shorten_ids_and_draw_bars(self):
        self.assertEqual(short([COLLAR, "virtual-cow-03"]), "9d4a5f3b, virtual-cow-03")
        self.assertEqual(bar(0.5, width=4), "██··")

    def test_all_scenes_run_against_the_edge(self):
        edge = FakeEdge()
        output = io.StringIO()
        with redirect_stdout(output):
            Tour("http://edge", COLLAR, "key", wait=lambda: None, session=edge).run(list(SCENES))
        text = output.getvalue()
        self.assertEqual(len(edge.readings), 3)
        self.assertIn("possible_estrus", text)
        self.assertIn("Activity / Warning", text)
        self.assertIn("Fin del recorrido", text)

    def test_same_seed_sends_the_same_readings(self):
        first, second = FakeEdge(), FakeEdge()
        for edge in (first, second):
            with redirect_stdout(io.StringIO()):
                Tour("http://edge", COLLAR, "key", wait=lambda: None, seed=3, session=edge).run(["normal"])
        strip = [{k: v for k, v in r.items() if k not in ("event_id", "recorded_at")} for r in first.readings]
        again = [{k: v for k, v in r.items() if k not in ("event_id", "recorded_at")} for r in second.readings]
        self.assertEqual(strip, again)

    def test_missing_api_key_is_reported(self):
        with patch.dict("os.environ", {"DEVICE_API_KEY": ""}), redirect_stdout(io.StringIO()):
            with patch("sys.stderr", new_callable=io.StringIO):
                self.assertEqual(main(["--scenes", "intro"]), 2)


if __name__ == "__main__":
    unittest.main()
