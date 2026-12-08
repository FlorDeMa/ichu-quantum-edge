"""Guided terminal tour of the quantum edge, paced for a screen recording.

Each scene prints a title, a one-line explanation, and the edge's answer: a simulated collar sends
normal, estrus and fever readings (the Wokwi alert panel reacts to the alerts they raise), then the
quantum endpoints show the QML probabilities, the VQE energy, the dispatch plan and the noise study.
Like the collar simulator, it is only an HTTP client.

    $env:DEVICE_API_KEY = "<key of the simulated collar>"
    .\\.venv\\Scripts\\python scripts\\demo_quantum_tour.py --pause
"""

import argparse
import os
import random
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from simulate_collar import DEFAULT_DEVICE_ID, DEFAULT_EDGE_URL, READINGS_PATH, build_reading  # noqa: E402

SCENES = ("intro", "normal", "estrus", "fever", "alerts", "analysis", "dispatch", "noise")
TIMEOUT_SECONDS = 180
COLORS = {"title": "1;36", "ok": "32", "warn": "33", "bad": "31", "dim": "2", "bold": "1"}


def paint(text: str, style: str) -> str:
    """Wrap text in an ANSI color code when the output is a terminal."""
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{COLORS[style]}m{text}\033[0m"


def short(device_ids: list[str]) -> str:
    """Shorten UUIDs so a dispatch plan fits on one line; demo herd names stay whole."""
    return ", ".join(device_id[:8] if len(device_id) == 36 else device_id for device_id in device_ids)


def bar(probability: float, width: int = 30) -> str:
    """Draw a probability as a horizontal bar."""
    filled = round(probability * width)
    return "█" * filled + "·" * (width - filled)


class Tour:
    """Run the scenes against one edge with one simulated collar."""

    def __init__(self, edge_url: str, device_id: str, api_key: str, wait, seed: int = 9, session=None):
        self.edge_url = edge_url.rstrip("/")
        self.device_id = device_id
        self.api_key = api_key
        self.wait = wait
        self.session = session or requests.Session()
        # A fixed seed makes the recording repeatable; most seeds show the same outcomes.
        self.rng = random.Random(seed)
        self.sequence = 0

    def title(self, number: int, text: str, explanation: str) -> None:
        print()
        print(paint(f"━━ {number}. {text} " + "━" * max(0, 60 - len(text)), "title"))
        print(paint(explanation, "dim"))

    def get(self, path: str, **params) -> dict:
        response = self.session.get(f"{self.edge_url}{path}", params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: dict) -> dict:
        response = self.session.post(f"{self.edge_url}{path}", json=body, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()

    def send(self, mode: str) -> dict:
        """Send one simulated collar reading and return the edge response."""
        self.sequence += 1
        reading = build_reading(
            mode, self.device_id, str(uuid.uuid4()), self.sequence, self.rng, datetime.now(timezone.utc)
        )
        response = self.session.post(
            f"{self.edge_url}{READINGS_PATH}",
            json=reading,
            headers={"X-API-Key": self.api_key},
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code == 401:
            raise SystemExit("The edge rejected the collar key: check DEVICE_API_KEY and --device-id")
        response.raise_for_status()
        return {"reading": reading, "body": response.json()}

    def show_reading(self, mode: str) -> None:
        result = self.send(mode)
        reading = result["reading"]
        print(
            f"  collar → edge   temp {reading['body_temperature']:.2f} °C | "
            f"actividad {reading['activity_index']:.1f} | "
            f"pulso {reading['heart_rate']:.1f} bpm | metano {reading['methane_index']:.1f}"
        )
        sample = {key: reading[key] for key in ("body_temperature", "activity_index", "heart_rate", "methane_index")}
        qml = self.post("/api/v1/quantum/analyze-reading", sample)["qml"]
        style = {"normal": "ok", "possible_estrus": "warn", "critical_anomaly": "bad"}[qml["label"]]
        print(f"  QSVC cuántico   {paint(qml['label'], style)} (confianza {qml['confidence']:.0%})")
        alerts = result["body"].get("alerts", [])
        if alerts:
            for alert in alerts:
                severity_style = "bad" if alert["severity"] == "Critical" else "warn"
                print(f"  alerta local    {paint(alert['type'] + ' / ' + alert['severity'], severity_style)}"
                      "  → el panel Wokwi enciende su LED")
        else:
            print(f"  alerta local    {paint('ninguna', 'ok')}")

    def intro(self, number: int) -> None:
        self.title(number, "ICHU Quantum Edge", "Edge IoT de ganadería con un contexto cuántico en Qiskit y D-Wave Ocean.")
        status = self.get("/api/v1/status")
        print(f"  edge en {self.edge_url}: {paint(status.get('status', 'ok'), 'ok')}")
        print(f"  collar simulado {self.device_id}")

    def normal(self, number: int) -> None:
        self.title(number, "Lectura normal", "Signos vitales en rango: el clasificador no levanta alertas.")
        self.show_reading("normal")

    def estrus(self, number: int) -> None:
        self.title(number, "Celo (historia US-18)", "Actividad alta, temperatura y pulso algo elevados: ninguna regla fija lo detecta.")
        self.show_reading("estrus")

    def fever(self, number: int) -> None:
        self.title(number, "Fiebre", "Temperatura sobre 40 °C: anomalía crítica.")
        self.show_reading("fever")

    def alerts(self, number: int) -> None:
        self.title(number, "Alertas que consulta el panel", "El panel Wokwi pide esta lista cada 3 segundos.")
        response = self.session.get(
            f"{self.edge_url}/api/v1/monitoring/alerts",
            params={"device_id": self.device_id, "limit": 5},
            headers={"X-API-Key": self.api_key},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        for alert in response.json()["alerts"]:
            style = "bad" if alert["severity"] == "Critical" else "warn"
            label = paint(f"{alert['type']} / {alert['severity']}", style)
            print(f"  {alert['raised_at']}  {label}  collar {alert['device_id'][:8]}…")

    def analysis(self, number: int) -> None:
        self.title(number, "Dentro del análisis: QML + VQE", "Kernel cuántico de 4 qubits y Hamiltoniano de Ising de 2 qubits.")
        sample = {"body_temperature": 40.3, "activity_index": 85.0, "heart_rate": 108.0, "methane_index": 75.0}
        result = self.post("/api/v1/quantum/analyze-reading", sample)
        print("  probabilidades del QSVC:")
        for label, probability in result["qml"]["probabilities"].items():
            print(f"    {label:<17} {bar(probability)} {probability:.0%}")
        vqe = result["vqe"]
        print(f"  VQE   E0 = {vqe['vqe_ground_energy']:.4f}   exacto = {vqe['exact_ground_energy']:.4f}"
              f"   error = {vqe['energy_error']:.1e}")
        score = paint(f"{vqe['stress_score']:.2f}", "bad")
        print(f"  puntaje de estrés fisiológico = {score}")

    def dispatch(self, number: int) -> None:
        self.title(number, "Despacho de inspección: QAOA vs annealing", "Elegir 2 collares por riesgo y distancia GPS (QUBO).")
        plan = self.get("/api/v1/quantum/dispatch-plan", k=2)
        qaoa = plan["qaoa"]
        print(f"  óptimo exacto        {short(qaoa['exact_selected_device_ids'])}")
        print(f"  QAOA                 {short(qaoa['selected_device_ids'])}  (razón {qaoa['approximation_ratio']:.3f})")
        for result in plan["oceanAnnealing"]:
            print(f"  Ocean {result['sampler']:<23} {short(result['selected_device_ids'])}"
                  f"  (penalización {result['penalty']:.2f})")
        print(f"  ruta sugerida        {short(qaoa['ordered_route']).replace(', ', ' → ')}")

    def noise(self, number: int) -> None:
        self.title(number, "Ruido de hardware y mitigación", "Modelo de ruido de qiskit-aer y zero-noise extrapolation.")
        for level in (0.01, 0.02):
            report = self.get("/api/v1/quantum/noise-analysis", two_qubit_error=level)
            vqe, qaoa = report["vqe"], report["qaoa"]
            mitigated = paint(f"{vqe['mitigated_error']:.3f}", "ok")
            print(f"  error de 2 qubits {level:.0%}:  VQE error {vqe['noisy_error']:.3f} → {mitigated} con ZNE"
                  f"   |   QAOA P(óptimo) {qaoa['optimal_probability']:.3f}"
                  f" vs azar {qaoa['random_guess_probability']:.3f}")

    def run(self, scenes: list[str]) -> None:
        for number, name in enumerate(scenes, start=1):
            getattr(self, name)(number)
            if number < len(scenes):
                self.wait()
        print()
        print(paint("Fin del recorrido.", "title"))


def _parse_arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--edge-url", default=os.environ.get("EDGE_URL", DEFAULT_EDGE_URL))
    parser.add_argument("--device-id", default=DEFAULT_DEVICE_ID, help="simulated collar device id")
    parser.add_argument("--seed", type=int, default=9, help="seed of the simulated readings")
    parser.add_argument("--scenes", nargs="+", choices=SCENES, default=list(SCENES))
    pacing = parser.add_mutually_exclusive_group()
    pacing.add_argument("--pause", action="store_true", help="wait for Enter between scenes")
    pacing.add_argument("--delay", type=float, default=4.0, help="seconds between scenes")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_arguments(argv)
    # Redirected output on Windows defaults to cp1252, which lacks the box-drawing characters.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    api_key = os.environ.get("DEVICE_API_KEY", "").strip()
    if not api_key:
        print("Set DEVICE_API_KEY to the simulated collar key", file=sys.stderr)
        return 2
    if args.pause:
        def wait():
            input(paint("  [Enter] siguiente escena", "dim"))
    else:
        def wait():
            time.sleep(args.delay)
    try:
        Tour(args.edge_url, args.device_id, api_key, wait, seed=args.seed).run(args.scenes)
    except requests.ConnectionError:
        print(f"The edge does not answer at {args.edge_url}: run scripts/start_quantum_demo.ps1 first",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
