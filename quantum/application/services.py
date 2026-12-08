"""Application orchestration for QML, VQE, QAOA, and Simulated Annealing over ICHU telemetry."""

from dataclasses import asdict
from threading import Lock
from typing import Any

from monitoring.domain.entities import TelemetryReading
from monitoring.domain.services import RuleViolation
from monitoring.domain.value_objects import AlertSeverity, AlertType
from monitoring.infrastructure.repositories import TelemetryReadingRepository
from quantum.domain.annealing_comparison import solve_dispatch_with_simulated_annealing
from quantum.domain.linear_algebra import HADAMARD, PAULI_Z, QuantumStateSimulator, expectation_value, tensor_product
from quantum.domain.noise import evaluate_qaoa_under_noise, evaluate_vqe_under_noise
from quantum.domain.ocean_annealing import OCEAN_SAMPLERS, solve_dispatch_with_ocean
from quantum.domain.qaoa_routing import CollarNode, QaoaDispatchOptimizer
from quantum.domain.qml_estrus import QuantumEstrusClassifier
from quantum.domain.vqe_health import CollarSensorSample, VqeHealthEvaluator

_DEMO_HERD_NODES = (
    CollarNode("virtual-cow-01", -16.5015, -68.1012, 0.25, "normal"),
    CollarNode("virtual-cow-02", -16.5042, -68.0975, 0.82, "possible_estrus"),
    CollarNode("virtual-cow-03", -16.4988, -68.1035, 0.94, "critical_anomaly"),
    CollarNode("virtual-cow-04", -16.5060, -68.1050, 0.40, "normal"),
)


def _reading_to_sample(reading: TelemetryReading) -> CollarSensorSample:
    return CollarSensorSample.from_optional(
        body_temperature=None if reading.body_temperature is None else reading.body_temperature.celsius,
        activity_index=None if reading.activity_index is None else reading.activity_index.value,
        heart_rate=None if reading.heart_rate is None else reading.heart_rate.beats_per_minute,
        methane_index=None if reading.methane_index is None else reading.methane_index.value,
    )


def _present_metric_count(reading: TelemetryReading) -> int:
    return sum(
        metric is not None
        for metric in (
            reading.body_temperature,
            reading.activity_index,
            reading.heart_rate,
            reading.methane_index,
        )
    )


class QuantumAnalyticsService:
    """Coordinate quantum inference, optimization, and benchmarking for ICHU Edge."""

    def __init__(self, reading_repository: TelemetryReadingRepository) -> None:
        self._readings = reading_repository
        self._init_lock = Lock()
        self._classifier: QuantumEstrusClassifier | None = None
        self._vqe_evaluator: VqeHealthEvaluator | None = None
        self._qaoa_optimizer = QaoaDispatchOptimizer()

    def _get_classifier(self) -> QuantumEstrusClassifier:
        if self._classifier is None:
            with self._init_lock:
                if self._classifier is None:
                    self._classifier = QuantumEstrusClassifier()
        return self._classifier

    def _get_vqe_evaluator(self) -> VqeHealthEvaluator:
        if self._vqe_evaluator is None:
            with self._init_lock:
                if self._vqe_evaluator is None:
                    self._vqe_evaluator = VqeHealthEvaluator()
        return self._vqe_evaluator

    def analyze_sample(self, sample: CollarSensorSample) -> dict[str, Any]:
        """Run QML classification and VQE stress Hamiltonian evaluation on one sensor sample."""
        qml = self._get_classifier().predict(sample)
        vqe = self._get_vqe_evaluator().evaluate(sample)
        return {
            "sensors": asdict(sample),
            "qml": asdict(qml),
            "vqe": asdict(vqe),
        }

    def evaluate_reading_violations(self, reading: TelemetryReading) -> list[RuleViolation]:
        """Raise quantum-inferred monitoring violations for Wokwi / Edge alerting."""
        if _present_metric_count(reading) < 2:
            return []
        sample = _reading_to_sample(reading)
        prediction = self._get_classifier().predict(sample)
        if prediction.confidence < 0.55 or prediction.label == "normal":
            return []
        if prediction.label == "possible_estrus":
            return [
                RuleViolation(
                    type=AlertType.ACTIVITY,
                    severity=AlertSeverity.WARNING,
                    threshold_min_value=0.0,
                    threshold_max_value=68.0,
                )
            ]
        # critical_anomaly maps to Temperature Critical on fever, otherwise HeartRate Critical.
        if reading.body_temperature is not None and reading.body_temperature.celsius >= 39.8:
            return [
                RuleViolation(
                    type=AlertType.TEMPERATURE,
                    severity=AlertSeverity.CRITICAL,
                    threshold_min_value=36.5,
                    threshold_max_value=39.5,
                )
            ]
        return [
            RuleViolation(
                type=AlertType.HEART_RATE,
                severity=AlertSeverity.CRITICAL,
                threshold_min_value=45.0,
                threshold_max_value=95.0,
            )
        ]

    def analyze_latest_readings(
        self, device_id: str | None = None, limit: int = 10
    ) -> dict[str, Any]:
        """Analyze the latest stored collar telemetry readings with QML and VQE."""
        readings = self._readings.find_latest(limit=limit, device_id=device_id)
        results = []
        for reading in readings:
            sample = _reading_to_sample(reading)
            analysis = self.analyze_sample(sample)
            analysis["reading_id"] = str(reading.reading_id)
            analysis["device_id"] = reading.device_id
            analysis["recorded_at"] = reading.recorded_at.value.isoformat()
            results.append(analysis)
        return {
            "readingsAnalyzed": len(results),
            "benchmark": asdict(self._get_classifier().benchmark),
            "results": results,
        }

    def optimize_dispatch(
        self,
        select_count: int = 2,
        include_demo_herd: bool = True,
        distance_weight: float = 0.25,
    ) -> dict[str, Any]:
        """Optimize field inspection dispatch with QAOA and compare it with annealing samplers."""
        latest_per_device = self._readings.find_latest_per_device(limit=6)
        nodes: list[CollarNode] = []
        classifier = self._get_classifier()
        vqe_eval = self._get_vqe_evaluator()

        for reading in latest_per_device:
            if reading.position is None:
                continue
            sample = _reading_to_sample(reading)
            qml = classifier.predict(sample)
            vqe = vqe_eval.evaluate(sample)
            non_normal_prob = 1.0 - qml.probabilities.get("normal", 0.0)
            combined_risk = round(min(1.0, 0.55 * non_normal_prob + 0.45 * vqe.stress_score + 0.15), 4)
            nodes.append(
                CollarNode(
                    device_id=reading.device_id,
                    latitude=reading.position.latitude,
                    longitude=reading.position.longitude,
                    risk_score=combined_risk,
                    status_label=qml.label,
                )
            )

        if include_demo_herd and len(nodes) < 4:
            existing_ids = {node.device_id for node in nodes}
            for demo_node in _DEMO_HERD_NODES:
                if demo_node.device_id not in existing_ids:
                    nodes.append(demo_node)
                if len(nodes) >= 4:
                    break

        if len(nodes) < 2:
            raise ValueError("At least 2 collars with GPS coordinates are required")

        effective_k = min(select_count, len(nodes))
        qaoa_plan = self._qaoa_optimizer.optimize(
            nodes, select_count=effective_k, distance_weight=distance_weight
        )
        annealing_result = solve_dispatch_with_simulated_annealing(
            nodes, select_count=effective_k, distance_weight=distance_weight
        )
        return {
            "herdNodes": [asdict(node) for node in nodes],
            "qaoa": asdict(qaoa_plan),
            "simulatedAnnealing": asdict(annealing_result),
            "oceanAnnealing": [
                asdict(
                    solve_dispatch_with_ocean(
                        nodes,
                        select_count=effective_k,
                        distance_weight=distance_weight,
                        sampler_name=sampler_name,
                    )
                )
                for sampler_name in OCEAN_SAMPLERS
            ],
        }

    def analyze_noise(self, two_qubit_error: float) -> dict[str, Any]:
        """Run VQE (with zero-noise extrapolation) and QAOA under a hardware-like noise model."""
        stress_sample = CollarSensorSample(
            body_temperature=40.3, activity_index=85.0, heart_rate=108.0, methane_index=75.0
        )
        return {
            "twoQubitError": two_qubit_error,
            "vqe": asdict(evaluate_vqe_under_noise(stress_sample, two_qubit_error)),
            "qaoa": asdict(evaluate_qaoa_under_noise(list(_DEMO_HERD_NODES), two_qubit_error)),
        }

    def run_full_benchmark(self) -> dict[str, Any]:
        """Return a unified Quantum vs Classical benchmark summary for ICHU Edge."""
        sim = QuantumStateSimulator(num_qubits=2)
        sim.apply_gate(HADAMARD, 0)
        sim.apply_cnot(0, 1)
        bell_zz = expectation_value(sim.state, tensor_product(PAULI_Z, PAULI_Z))

        stress_sample = CollarSensorSample(
            body_temperature=40.3, activity_index=85.0, heart_rate=108.0, methane_index=75.0
        )
        vqe_stress = self._get_vqe_evaluator().evaluate(stress_sample)
        qml_bench = self._get_classifier().benchmark
        dispatch_bench = self.optimize_dispatch(select_count=2, include_demo_herd=True)

        return {
            "linearAlgebra": {
                "bellStateProbabilities": {k: round(v, 4) for k, v in sim.probabilities().items()},
                "bellZZExpectation": round(bell_zz, 6),
            },
            "qml": asdict(qml_bench),
            "vqeStressTest": asdict(vqe_stress),
            "dispatchOptimization": {
                "qaoa": dispatch_bench["qaoa"],
                "simulatedAnnealing": dispatch_bench["simulatedAnnealing"],
                "oceanAnnealing": dispatch_bench["oceanAnnealing"],
            },
        }
