"""Draw the documentation figures in docs/img from the generated Markdown reports.

The reports stay the single source of truth (and the table view of every figure):

    python scripts/make_doc_figures.py

reads docs/quantum-scalability.md and docs/quantum-hardware.md (or, before a real run, the
rehearsal in var/quantum-hardware-fake.md, labelled as such) and writes PNG figures.
"""

import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "docs" / "img"
# Categorical slots in fixed order, validated for colour-vision deficiency on white.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
MARKERS = ["o", "s", "D", "^", "v", "P"]
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "legend.frameon": False, "figure.dpi": 150, "savefig.bbox": "tight",
})


def tables(markdown: str) -> dict[str, list[list[str]]]:
    """Map each section heading to the rows of the first table below it."""
    found, heading, rows = {}, None, []
    for line in markdown.splitlines() + [""]:
        if line.startswith("#"):
            heading, rows = line.lstrip("# ").strip(), []
        elif line.startswith("|") and heading:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not set("".join(cells)) <= set("-: "):
                rows.append(cells)
        elif rows and heading and heading not in found:
            found[heading] = rows
    return found


def number(cell: str) -> float | None:
    match = re.match(r"-?[\d.,]+(e-?\d+)?", cell.replace(",", ""))
    return float(match.group(0)) if match else None


def dispatch_figure(sections) -> Path:
    panels = [(name, rows) for name, rows in sections.items() if name.startswith(("Edge default", "Distance matters"))]
    fig, axes = plt.subplots(1, len(panels), figsize=(14, 4.6), sharey=True)
    for ax, (name, rows) in zip(axes, panels):
        header, body = rows[0], rows[1:]
        sizes = [int(row[0]) for row in body]
        methods = header[2:-1]
        ends = []
        for index, method in enumerate(methods):
            points = [(size, number(row[2 + index])) for size, row in zip(sizes, body)
                      if number(row[2 + index]) is not None]
            if not points:
                continue
            xs, ys = zip(*points)
            ax.plot(xs, ys, color=SERIES[index], marker=MARKERS[index], lw=2, ms=6, label=method)
            ends.append((ys[-1], xs[-1], method))
        _label_ends(ax, ends, spacing=1.5)
        ax.set_xscale("log")
        ax.set_xticks(sizes, [str(s) for s in sizes])
        ax.minorticks_off()
        ax.set_title(name, loc="left", color=TEXT, fontsize=11)
        ax.set_xlabel("collars in the herd")
        ax.set_xlim(sizes[0] * 0.85, sizes[-1] * 4.5)
        ax.set_ylim(-12, 62)
        ax.set_yticks(range(0, 61, 10))
    axes[0].set_ylabel("gap to the best answer found (%)")
    axes[0].legend(loc="upper left", fontsize=9)
    fig.suptitle("Dispatch at scale: classical heuristics stay at 0 %, annealing and the exact MILP fall behind",
                 x=0.01, ha="left", color=TEXT, fontsize=12)
    return _save(fig, "dispatch-scaling.png")


def _label_ends(ax, ends, spacing: float) -> None:
    """Direct labels at the line ends; lines that end together share one stacked label."""
    groups: list[list] = []
    for value, x, name in sorted(ends):
        if groups and x == groups[-1][0][1] and value - groups[-1][0][0] < spacing:
            groups[-1].append((value, x, name))
        else:
            groups.append([(value, x, name)])
    for group in groups:
        value, x = group[0][0], group[0][1]
        names = [item[2] for item in group]
        text = names[0] if len(names) == 1 else "within 1.5 points:\n" + "\n".join(names)
        ax.annotate(text, (x, value), xytext=(6, 0 if len(names) == 1 else -4),
                    textcoords="offset points", va="center" if len(names) == 1 else "top",
                    fontsize=9 if len(names) == 1 else 8, color=TEXT)


def kernel_figure(sections) -> Path:
    rows = sections["Quantum kernel concentration"]
    header, body = rows[0], rows[1:]
    qubits = [int(row[0]) for row in body]
    series = [("ZZ kernel, bandwidth 1", header.index("variance (bw 1)")),
              ("ZZ kernel, bandwidth 0.1", header.index("variance (bw 0.1)")),
              ("Classical RBF kernel", header.index("RBF variance"))]
    fig, ax = plt.subplots(figsize=(7.5, 4.4))
    for index, (label, column) in enumerate(series):
        values = [number(row[column]) for row in body]
        ax.plot(qubits, values, color=SERIES[index], marker=MARKERS[index], lw=2, ms=6, label=label)
        ax.annotate(label, (qubits[-1], values[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9, color=TEXT)
    ax.set_yscale("log")
    ax.set_xticks(qubits)
    ax.set_xlim(qubits[0] - 0.5, qubits[-1] + 5)
    ax.set_xlabel("qubits (sensor features)")
    ax.set_ylabel("variance of off-diagonal kernel entries")
    ax.legend(loc="lower left", fontsize=9)
    ax.set_title("The quantum kernel concentrates exponentially; the classical one does not",
                 loc="left", color=TEXT, fontsize=12)
    return _save(fig, "kernel-concentration.png")


def hardware_figure(markdown: str, rehearsal: bool) -> Path:
    sections = tables(markdown)
    rows = sections["Kernel fidelity"]
    header, body = rows[0], rows[1:]
    measured = header.index("Fake device" if rehearsal else "Hardware")
    labels = [f"{row[0]} qubits\n{row[1]}" for row in body]
    exact = [number(row[2]) for row in body]
    device = [number(row[measured]) for row in body]
    floor = [number(row[header.index("Uniform floor")]) for row in body]
    simulated_column = "Device-noise simulation"
    series = [(exact, SERIES[0], "exact (noiseless)")]
    if simulated_column in header:
        simulated = [number(row[header.index(simulated_column)]) for row in body]
        series.append((simulated, SERIES[2], "simulation with the device's noise"))
    series.append((device, SERIES[1], "fake device (rehearsal)" if rehearsal else "IBM QPU"))
    fig, ax = plt.subplots(figsize=(12, 4.6))
    width = 0.8 / len(series)
    xs = range(len(labels))
    for index, (values, color, label) in enumerate(series):
        offset = (index - (len(series) - 1) / 2) * (width + 0.01)
        ax.bar([x + offset for x in xs], values, width, color=color, label=label)
    ax.scatter(list(xs), floor, marker="_", s=400, color=TEXT, zorder=3, label="uniform floor 1/2ⁿ")
    ax.set_xticks(list(xs), labels, rotation=0, fontsize=9)
    ax.set_ylabel("kernel value K(x, y)")
    ax.set_ylim(0, 1.05)
    ax.legend(loc="upper right", fontsize=9)
    title = "Kernel fidelity on " + ("a fake IBM device (rehearsal)" if rehearsal else "IBM quantum hardware")
    ax.set_title(title + ": noise pulls values toward the floor as circuits deepen",
                 loc="left", color=TEXT, fontsize=12)
    return _save(fig, "hardware-kernel-rehearsal.png" if rehearsal else "hardware-kernel.png")


def _save(fig, name: str) -> Path:
    IMG.mkdir(parents=True, exist_ok=True)
    path = IMG / name
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def main() -> int:
    written = [dispatch_figure(tables((ROOT / "docs/quantum-scalability.md").read_text(encoding="utf-8"))),
               kernel_figure(tables((ROOT / "docs/quantum-scalability.md").read_text(encoding="utf-8")))]
    real, fake = ROOT / "docs/quantum-hardware.md", ROOT / "var/quantum-hardware-fake.md"
    if real.exists():
        written.append(hardware_figure(real.read_text(encoding="utf-8"), rehearsal=False))
    elif fake.exists():
        written.append(hardware_figure(fake.read_text(encoding="utf-8"), rehearsal=True))
    for path in written:
        print("wrote", path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
