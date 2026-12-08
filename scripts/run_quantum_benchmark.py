"""Benchmark the quantum algorithms against classical baselines and print Markdown tables.

Every run is seeded, so the tables in the README can be reproduced with:

    python scripts/run_quantum_benchmark.py --output docs/quantum-benchmark.md
"""

import argparse
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import qiskit  # noqa: E402
import qiskit_machine_learning  # noqa: E402
import sklearn  # noqa: E402
from qiskit.circuit.library import zz_feature_map  # noqa: E402
from qiskit_algorithms.utils import algorithm_globals  # noqa: E402
from qiskit_machine_learning.algorithms import QSVC  # noqa: E402
from qiskit_machine_learning.kernels import FidelityQuantumKernel  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402
from sklearn.metrics import accuracy_score  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.preprocessing import MinMaxScaler  # noqa: E402
from sklearn.svm import SVC  # noqa: E402

from quantum.domain.annealing_comparison import (  # noqa: E402
    solve_dispatch_with_simulated_annealing,
)
from quantum.domain.qaoa_routing import (  # noqa: E402
    CollarNode,
    QaoaDispatchOptimizer,
    build_dispatch_quadratic_program,
)
from quantum.domain.qml_estrus import generate_synthetic_collar_dataset  # noqa: E402
from quantum.domain.vqe_health import CollarSensorSample, VqeHealthEvaluator  # noqa: E402

QML_SEEDS = (0, 1, 2, 3, 4)
QML_SAMPLES_PER_CLASS = (20, 40)
VQE_SCENARIOS = (
    ("Normal", CollarSensorSample(38.6, 45.0, 65.0, 20.0)),
    ("Possible estrus", CollarSensorSample(39.4, 85.0, 84.0, 25.0)),
    ("Fever", CollarSensorSample(40.6, 30.0, 95.0, 25.0)),
    ("Tachycardia", CollarSensorSample(39.2, 50.0, 118.0, 30.0)),
    ("Combined stress", CollarSensorSample(40.3, 85.0, 108.0, 75.0)),
)
DISPATCH_HERD_SIZES = (4, 6, 8)
DISPATCH_SEEDS = (0, 1, 2)
DISPATCH_SELECT_COUNT = 2


def _mean_std(values: list[float]) -> str:
    mean = statistics.mean(values)
    std = statistics.stdev(values) if len(values) > 1 else 0.0
    return f"{mean:.3f} ± {std:.3f}"


def _timed(function):
    start = time.perf_counter()
    result = function()
    return result, time.perf_counter() - start


def benchmark_qml() -> list[str]:
    """Compare QSVC with SVC (RBF) and Random Forest over several seeds and dataset sizes."""
    lines = [
        "| Samples per class | Train / test | Model | Test accuracy (mean ± std) | Fit time (s) |",
        "|---|---|---|---|---|",
    ]
    for samples_per_class in QML_SAMPLES_PER_CLASS:
        scores: dict[str, list[float]] = {"QSVC (ZZ, 4 qubits)": [], "SVC (RBF)": [], "Random Forest": []}
        times: dict[str, list[float]] = {name: [] for name in scores}
        split = ""
        for seed in QML_SEEDS:
            algorithm_globals.random_seed = seed
            features, labels = generate_synthetic_collar_dataset(samples_per_class, seed)
            x_train, x_test, y_train, y_test = train_test_split(
                features, labels, test_size=0.25, stratify=labels, random_state=seed
            )
            scaler = MinMaxScaler(feature_range=(0.0, np.pi))
            x_train = scaler.fit_transform(x_train)
            x_test = scaler.transform(x_test)
            split = f"{len(x_train)} / {len(x_test)}"
            models = {
                "QSVC (ZZ, 4 qubits)": QSVC(
                    quantum_kernel=FidelityQuantumKernel(
                        feature_map=zz_feature_map(feature_dimension=4, reps=1)
                    ),
                    random_state=seed,
                ),
                "SVC (RBF)": SVC(kernel="rbf", random_state=seed),
                "Random Forest": RandomForestClassifier(n_estimators=50, random_state=seed),
            }
            for name, model in models.items():
                _, elapsed = _timed(lambda: model.fit(x_train, y_train))
                scores[name].append(float(accuracy_score(y_test, model.predict(x_test))))
                times[name].append(elapsed)
        for name in scores:
            lines.append(
                f"| {samples_per_class} | {split} | {name} | {_mean_std(scores[name])} "
                f"| {statistics.mean(times[name]):.3f} |"
            )
    return lines


def benchmark_vqe() -> list[str]:
    """Compare the VQE ground energy with exact diagonalization for clinical scenarios."""
    evaluator = VqeHealthEvaluator()
    lines = [
        "| Scenario | Exact energy | VQE energy | Absolute error | Stress score | VQE time (s) |",
        "|---|---|---|---|---|---|",
    ]
    for name, sample in VQE_SCENARIOS:
        result, elapsed = _timed(lambda: evaluator.evaluate(sample))
        # Energies are rounded to 6 decimals, so a zero error means below 1e-6.
        error = "< 1e-6" if result.energy_error < 1e-6 else f"{result.energy_error:.2e}"
        lines.append(
            f"| {name} | {result.exact_ground_energy:.4f} | {result.vqe_ground_energy:.4f} "
            f"| {error} | {result.stress_score:.3f} | {elapsed:.3f} |"
        )
    return lines


def _random_herd(size: int, seed: int) -> list[CollarNode]:
    rng = np.random.default_rng(seed)
    return [
        CollarNode(
            device_id=f"cow-{index:02d}",
            latitude=-16.50 + rng.uniform(-0.01, 0.01),
            longitude=-68.10 + rng.uniform(-0.01, 0.01),
            risk_score=round(float(rng.uniform(0.1, 1.0)), 3),
        )
        for index in range(size)
    ]


def benchmark_dispatch() -> list[str]:
    """Compare QAOA and simulated annealing with the exact optimum of the dispatch QUBO."""
    optimizer = QaoaDispatchOptimizer()
    lines = [
        "| Collars (qubits) | Method | Optimal runs | Mean ratio to optimum | Mean time (s) |",
        "|---|---|---|---|---|",
    ]
    for size in DISPATCH_HERD_SIZES:
        qaoa_hits, qaoa_ratios, qaoa_times = 0, [], []
        sa_hits, sa_ratios, sa_times = 0, [], []
        for seed in DISPATCH_SEEDS:
            herd = _random_herd(size, seed)
            problem = build_dispatch_quadratic_program(herd, DISPATCH_SELECT_COUNT)
            plan, elapsed = _timed(lambda: optimizer.optimize(herd, DISPATCH_SELECT_COUNT))
            qaoa_times.append(elapsed)
            qaoa_ratios.append(plan.approximation_ratio)
            qaoa_hits += sorted(plan.selected_device_ids) == sorted(plan.exact_selected_device_ids)

            annealing, elapsed = _timed(
                lambda: solve_dispatch_with_simulated_annealing(
                    herd, DISPATCH_SELECT_COUNT, seed=seed
                )
            )
            sa_times.append(elapsed)
            chosen = [
                1 if node.device_id in annealing.annealing_selected_device_ids else 0
                for node in herd
            ]
            feasible = problem.is_feasible(chosen)
            sa_ratios.append(annealing.annealing_objective / plan.exact_objective if feasible else 0.0)
            sa_hits += feasible and sorted(annealing.annealing_selected_device_ids) == sorted(
                plan.exact_selected_device_ids
            )
        runs = len(DISPATCH_SEEDS)
        lines.append(
            f"| {size} | QAOA (p=1, COBYLA) | {qaoa_hits}/{runs} "
            f"| {statistics.mean(qaoa_ratios):.3f} | {statistics.mean(qaoa_times):.3f} |"
        )
        lines.append(
            f"| {size} | Simulated annealing | {sa_hits}/{runs} "
            f"| {statistics.mean(sa_ratios):.3f} | {statistics.mean(sa_times):.3f} |"
        )
    return lines


def build_report() -> str:
    """Run every benchmark and return the Markdown report."""
    environment = (
        f"Python {platform.python_version()}, Qiskit {qiskit.__version__}, "
        f"qiskit-machine-learning {qiskit_machine_learning.__version__}, "
        f"scikit-learn {sklearn.__version__}, noiseless statevector simulation on "
        f"{platform.system()} {platform.machine()}."
    )
    sections = [
        "# Quantum Benchmark",
        "",
        "Generated by `scripts/run_quantum_benchmark.py`. " + environment,
        "",
        "## QML: estrus and anomaly classification",
        "",
        f"Synthetic collar dataset, 3 classes, 4 features, seeds {list(QML_SEEDS)}.",
        "",
        *benchmark_qml(),
        "",
        "## VQE: collar stress Hamiltonian (2 qubits)",
        "",
        *benchmark_vqe(),
        "",
        "## Alert dispatch QUBO: choose 2 collars",
        "",
        f"Random herds around one ranch, seeds {list(DISPATCH_SEEDS)}; the optimum comes from "
        "exact diagonalization. Infeasible annealing results count as ratio 0.",
        "",
        *benchmark_dispatch(),
        "",
    ]
    return "\n".join(sections)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, help="Also write the report to this file")
    args = parser.parse_args()
    report = build_report()
    print(report)
    if args.output is not None:
        args.output.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
