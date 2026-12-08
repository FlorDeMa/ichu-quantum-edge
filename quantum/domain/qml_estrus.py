"""Quantum Machine Learning (QSVC + FidelityQuantumKernel) for ICHU US-18 estrus/anomaly detection."""

from dataclasses import dataclass

import numpy as np
from qiskit.circuit.library import zz_feature_map
from qiskit_machine_learning.algorithms import QSVC
from qiskit_machine_learning.kernels import FidelityQuantumKernel
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import MinMaxScaler
from sklearn.svm import SVC

from quantum.domain.vqe_health import CollarSensorSample

CLASS_LABELS = ("normal", "possible_estrus", "critical_anomaly")


@dataclass(frozen=True)
class QmlBenchmarkReport:
    """Accuracy comparison between Quantum Kernel SVM and classical ML baselines."""

    train_samples: int
    test_samples: int
    qsvc_accuracy: float
    classical_svc_accuracy: float
    classical_rf_accuracy: float
    num_qubits: int
    feature_map_depth: int


@dataclass(frozen=True)
class QmlPrediction:
    """Classification output for one collar telemetry reading."""

    label: str
    class_index: int
    confidence: float
    probabilities: dict[str, float]
    feature_vector: list[float]
    benchmark: QmlBenchmarkReport


def generate_synthetic_collar_dataset(
    samples_per_class: int = 20, seed: int = 42
) -> tuple[np.ndarray, np.ndarray]:
    """Generate synthetic cattle telemetry using ICHU collar sensor ranges.

    Classes:
      0 -> normal (baseline temperature, moderate activity, resting heart rate, low methane)
      1 -> possible_estrus (US-18: slight temp rise, high activity, elevated heart rate)
      2 -> critical_anomaly (fever, tachycardia, or methane spike)
    """
    rng = np.random.default_rng(seed)

    normal = np.column_stack(
        [
            rng.uniform(38.2, 39.0, samples_per_class),
            rng.uniform(25.0, 55.0, samples_per_class),
            rng.uniform(55.0, 75.0, samples_per_class),
            rng.uniform(10.0, 30.0, samples_per_class),
        ]
    )
    estrus = np.column_stack(
        [
            rng.uniform(39.1, 39.6, samples_per_class),
            rng.uniform(68.0, 95.0, samples_per_class),
            rng.uniform(76.0, 92.0, samples_per_class),
            rng.uniform(15.0, 35.0, samples_per_class),
        ]
    )

    critical_rows = []
    for idx in range(samples_per_class):
        variant = idx % 3
        if variant == 0:  # fever
            critical_rows.append(
                [
                    rng.uniform(40.0, 41.5),
                    rng.uniform(10.0, 40.0),
                    rng.uniform(75.0, 105.0),
                    rng.uniform(15.0, 40.0),
                ]
            )
        elif variant == 1:  # tachycardia
            critical_rows.append(
                [
                    rng.uniform(38.5, 39.8),
                    rng.uniform(30.0, 70.0),
                    rng.uniform(98.0, 130.0),
                    rng.uniform(15.0, 45.0),
                ]
            )
        else:  # methane spike
            critical_rows.append(
                [
                    rng.uniform(38.5, 39.7),
                    rng.uniform(20.0, 55.0),
                    rng.uniform(65.0, 90.0),
                    rng.uniform(72.0, 95.0),
                ]
            )
    critical = np.array(critical_rows, dtype=np.float64)

    features = np.vstack([normal, estrus, critical])
    labels = np.concatenate(
        [
            np.zeros(samples_per_class, dtype=int),
            np.ones(samples_per_class, dtype=int),
            np.full(samples_per_class, 2, dtype=int),
        ]
    )
    return features, labels


class QuantumEstrusClassifier:
    """Quantum Kernel SVM classifier benchmarked against classical scikit-learn models."""

    def __init__(self, samples_per_class: int = 20, seed: int = 42) -> None:
        self._seed = seed
        self._scaler = MinMaxScaler(feature_range=(0.0, np.pi))
        self._feature_map = zz_feature_map(feature_dimension=4, reps=1)
        self._quantum_kernel = FidelityQuantumKernel(feature_map=self._feature_map)
        self._qsvc = QSVC(quantum_kernel=self._quantum_kernel, probability=True, random_state=seed)
        self._classical_svc = SVC(kernel="rbf", probability=True, random_state=seed)
        self._classical_rf = RandomForestClassifier(n_estimators=50, random_state=seed)
        self._benchmark = self._fit_and_benchmark(samples_per_class, seed)

    def _fit_and_benchmark(self, samples_per_class: int, seed: int) -> QmlBenchmarkReport:
        features, labels = generate_synthetic_collar_dataset(
            samples_per_class=samples_per_class, seed=seed
        )
        x_train_raw, x_test_raw, y_train, y_test = train_test_split(
            features, labels, test_size=0.25, stratify=labels, random_state=seed
        )
        x_train = self._scaler.fit_transform(x_train_raw)
        x_test = self._scaler.transform(x_test_raw)

        self._qsvc.fit(x_train, y_train)
        self._classical_svc.fit(x_train, y_train)
        self._classical_rf.fit(x_train, y_train)

        qsvc_acc = float(accuracy_score(y_test, self._qsvc.predict(x_test)))
        svc_acc = float(accuracy_score(y_test, self._classical_svc.predict(x_test)))
        rf_acc = float(accuracy_score(y_test, self._classical_rf.predict(x_test)))

        return QmlBenchmarkReport(
            train_samples=len(x_train),
            test_samples=len(x_test),
            qsvc_accuracy=round(qsvc_acc, 4),
            classical_svc_accuracy=round(svc_acc, 4),
            classical_rf_accuracy=round(rf_acc, 4),
            num_qubits=self._feature_map.num_qubits,
            feature_map_depth=self._feature_map.decompose().depth(),
        )

    @property
    def benchmark(self) -> QmlBenchmarkReport:
        """Return the train/test benchmark report comparing QSVC and classical models."""
        return self._benchmark

    def predict(self, sample: CollarSensorSample) -> QmlPrediction:
        """Classify one collar sample into normal, possible_estrus, or critical_anomaly."""
        raw = np.array(
            [
                [
                    sample.body_temperature,
                    sample.activity_index,
                    sample.heart_rate,
                    sample.methane_index,
                ]
            ],
            dtype=np.float64,
        )
        scaled = self._scaler.transform(raw)
        predicted_index = int(self._qsvc.predict(scaled)[0])
        probs = self._qsvc.predict_proba(scaled)[0]
        prob_map = {
            CLASS_LABELS[idx]: round(float(probs[idx]), 4)
            for idx in range(len(CLASS_LABELS))
        }
        return QmlPrediction(
            label=CLASS_LABELS[predicted_index],
            class_index=predicted_index,
            confidence=round(float(probs[predicted_index]), 4),
            probabilities=prob_map,
            feature_vector=[round(float(v), 4) for v in scaled[0]],
            benchmark=self._benchmark,
        )
