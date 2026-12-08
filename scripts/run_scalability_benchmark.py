"""Benchmark how the dispatch solvers and the quantum kernel scale, and print Markdown tables.

Every run is seeded. Reproduce docs/quantum-scalability.md with:

    python scripts/run_scalability_benchmark.py --output docs/quantum-scalability.md

With a D-Wave Leap account and ``pip install dwave-system``, ``--leap`` adds a column for the
Leap hybrid BQM solver (it uses Leap solver time).
"""

import argparse
import platform
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import dimod  # noqa: E402
import qiskit  # noqa: E402
import scipy  # noqa: E402
from dwave.samplers import __version__ as dwave_samplers_version  # noqa: E402

from quantum.domain.scalability import (  # noqa: E402
    DispatchSolution,
    kernel_concentration,
    random_dispatch_instance,
    solve_exact_milp,
    solve_local_search,
    solve_top_risk,
    solve_with_ocean,
)

SIZES = (25, 50, 100, 200, 500, 1000)
SEEDS = (0, 1, 2)
WEIGHTS = ((0.25, "edge default (distance weight 0.25)"), (1.0, "distance matters (weight 1.0)"))
SELECT_FRACTION = 0.1
PIMC_MAX_SIZE = 200
MILP_TIME_LIMIT = 30.0
KERNEL_QUBITS = (2, 4, 6, 8, 10, 12, 14, 16)
KERNEL_BANDWIDTHS = (1.0, 0.1)
METHODS = ("top risk", "greedy + local search", "Ocean tabu", "Ocean SA", "Ocean PIMC",
           "exact MILP (HiGHS)")


def solve_all(instance, seed: int, time_limit: float, leap_sampler=None) -> dict[str, DispatchSolution]:
    """Run every solver on one instance."""
    results = {
        "top risk": solve_top_risk(instance),
        "greedy + local search": solve_local_search(instance),
        "Ocean tabu": solve_with_ocean(instance, "tabu", num_reads=10, seed=seed),
        "Ocean SA": solve_with_ocean(instance, "simulated_annealing", num_reads=10, seed=seed),
    }
    if instance.size <= PIMC_MAX_SIZE:
        results["Ocean PIMC"] = solve_with_ocean(
            instance, "path_integral_annealing", num_reads=10, seed=seed
        )
    if leap_sampler is not None:
        results["Leap hybrid"] = solve_with_ocean(instance, "Leap hybrid", sampler=leap_sampler)
    results["exact MILP (HiGHS)"] = solve_exact_milp(instance, time_limit)
    return results


def _cell(gaps: list[float], times: list[float], missing: int, runs: int) -> str:
    if not gaps:
        return "no feasible answer" if missing else "—"
    text = f"{statistics.mean(gaps):.1f} % · {statistics.mean(times):.2f} s"
    if missing:
        text += f" ({missing}/{runs} without answer)"
    return text


def dispatch_table(
    distance_weight: float, sizes, seeds, time_limit: float, leap_sampler=None
) -> list[str]:
    """One row per herd size: mean gap to the best known answer and mean time of each solver."""
    methods = list(METHODS)
    if leap_sampler is not None:
        methods.insert(-1, "Leap hybrid")
    lines = [
        "| Collars | Visits | " + " | ".join(methods) + " | MILP proven bound gap |",
        "|---|---|" + "---|" * len(methods) + "---|",
    ]
    for size in sizes:
        stats = {method: {"gaps": [], "times": [], "missing": 0} for method in methods}
        bound_gaps, statuses, visits = [], [], 0
        for seed in seeds:
            instance = random_dispatch_instance(size, seed, SELECT_FRACTION, distance_weight)
            visits = instance.select_count
            results = solve_all(instance, seed, time_limit, leap_sampler)
            answered = [r.objective for r in results.values() if r.selected]
            best = max(answered)
            for method in methods:
                result = results.get(method)
                if result is None:
                    continue
                if not result.selected:
                    stats[method]["missing"] += 1
                    continue
                stats[method]["gaps"].append(100.0 * (best - result.objective) / best)
                stats[method]["times"].append(result.seconds)
            milp = results["exact MILP (HiGHS)"]
            statuses.append(milp.status)
            if milp.upper_bound is not None:
                bound_gaps.append(100.0 * max(0.0, milp.upper_bound - best) / best)
        cells = [_cell(s["gaps"], s["times"], s["missing"], len(seeds)) for s in stats.values()]
        proven = sum(status == "optimal" for status in statuses)
        bound = f"{statistics.mean(bound_gaps):.1f} %" if bound_gaps else "—"
        lines.append(
            f"| {size} | {visits} | " + " | ".join(cells) + f" | {bound} ({proven}/{len(seeds)} optimal) |"
        )
    return lines


def kernel_table(qubits=KERNEL_QUBITS) -> list[str]:
    """Off-diagonal spread of the ZZ kernel and the shots needed to resolve it."""
    header = ["Qubits"]
    for bandwidth in KERNEL_BANDWIDTHS:
        header += [f"mean K (bw {bandwidth:g})", f"variance (bw {bandwidth:g})", f"shots (bw {bandwidth:g})"]
    header.append("RBF variance")
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for count in qubits:
        row = [str(count)]
        classical = 0.0
        for bandwidth in KERNEL_BANDWIDTHS:
            result = kernel_concentration(count, bandwidth=bandwidth)
            mean = result.quantum_mean
            # A kernel entry K measured with S shots has variance K(1-K)/S; resolving the
            # spread between entries needs that below their variance.
            shots = mean * (1.0 - mean) / result.quantum_variance
            row += [f"{mean:.4f}", f"{result.quantum_variance:.1e}", f"{shots:,.0f}"]
            classical = result.classical_variance
        row.append(f"{classical:.1e}")
        lines.append("| " + " | ".join(row) + " |")
    return lines


def build_report(sizes=SIZES, seeds=SEEDS, time_limit=MILP_TIME_LIMIT, kernel_qubits=KERNEL_QUBITS,
                 leap_sampler=None) -> str:
    environment = (
        f"Python {platform.python_version()}, Qiskit {qiskit.__version__}, dimod {dimod.__version__}, "
        f"dwave-samplers {dwave_samplers_version}, SciPy {scipy.__version__} (HiGHS), "
        f"{platform.system()} {platform.machine()}."
    )
    sections = [
        "# Quantum Scalability Benchmark",
        "",
        "Generated by `scripts/run_scalability_benchmark.py`. " + environment,
        "",
        "## Alert dispatch from 25 to 1000 collars",
        "",
        f"Random herds over one ranch (about 2 km across), seeds {list(seeds)}. The edge visits "
        f"{SELECT_FRACTION:.0%} of the herd (at least 2 collars). The objective is the risk of the "
        "visited collars minus the distance weight times their mean pairwise distance (normalized "
        "to the largest distance on the ranch); see `quantum/domain/scalability.py`.",
        "",
        "Each cell is the mean gap to the best answer any solver found on that herd, and the mean "
        "time. Ocean samplers run 10 reads on the QUBO with the tight capacity penalty and keep the "
        f"best read with the right number of collars. Path-integral annealing runs up to "
        f"{PIMC_MAX_SIZE} collars. The MILP has one variable per pair of collars and a "
        f"{time_limit:g} s limit; its proven bound gap says how far the best answer could still "
        "be from the true optimum.",
        "",
    ]
    for weight, label in WEIGHTS:
        sections += [f"### {label[0].upper() + label[1:]}", "",
                     *dispatch_table(weight, sizes, seeds, time_limit, leap_sampler), ""]
    if kernel_qubits:
        sections += [
            "## Quantum kernel concentration",
            "",
            "ZZ feature map with one repetition (the encoding of the QSVC), 24 random readings with "
            "every feature in [0, π] times the bandwidth, exact statevectors. The table shows the "
            "mean and variance of the off-diagonal kernel entries, and roughly how many shots per "
            "entry real hardware would need to tell entries apart (mean·(1−mean)/variance). The "
            "RBF column is a classical Gaussian kernel with scikit-learn's default width on the "
            "same readings.",
            "",
            *kernel_table(kernel_qubits),
            "",
        ]
    return "\n".join(sections)


def _leap_sampler():
    try:
        from dwave.system import LeapHybridSampler
    except ImportError:
        raise SystemExit("--leap needs dwave-system: pip install dwave-system, then dwave setup")
    return LeapHybridSampler()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, help="Also write the report to this file")
    parser.add_argument("--sizes", type=int, nargs="+", default=list(SIZES))
    parser.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    parser.add_argument("--time-limit", type=float, default=MILP_TIME_LIMIT, help="MILP seconds")
    parser.add_argument("--kernel-qubits", type=int, nargs="*", default=list(KERNEL_QUBITS))
    parser.add_argument("--leap", action="store_true", help="add the Leap hybrid solver")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    report = build_report(args.sizes, args.seeds, args.time_limit, args.kernel_qubits,
                          _leap_sampler() if args.leap else None)
    print(report)
    if args.output is not None:
        args.output.write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main()
