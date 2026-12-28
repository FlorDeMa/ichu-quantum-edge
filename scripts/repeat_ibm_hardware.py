"""Repeat the IBM hardware experiments to get error bars and the kernel decay per two-qubit gate.

    python scripts/repeat_ibm_hardware.py --plan        # transpile and print the plan, free
    python scripts/repeat_ibm_hardware.py --submit      # queue the jobs on ibm_kingston
    python scripts/repeat_ibm_hardware.py --collect var/ibm-repeat-<job>.json

One Sampler job holds the 12 original kernel pairs and the QAOA circuit (three times each) plus
near pairs from 2 to 8 qubits; one Estimator job holds the folded VQE circuits, three times each.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from qiskit.transpiler import generate_preset_pass_manager  # noqa: E402

from quantum.domain.hardware import (  # noqa: E402
    build_kernel_experiment,
    dispatch_probabilities,
    kernel_estimate,
    linear_zero_noise,
    two_qubit_gate_count,
)
from quantum.domain.noise import ZNE_SCALE_FACTORS  # noqa: E402
from run_ibm_hardware import ROOT, SEED, _circuits_of, _quantum_seconds, prepare, simulate_device_noise  # noqa: E402

REPEATS = 3
DECAY_QUBITS = (2, 3, 4, 5, 6, 7, 8)
DECAY_SEED = 11
SHOTS = 4000
PRECISION = 0.01


def build(backend):
    plan = prepare(backend)
    decay = build_kernel_experiment(DECAY_QUBITS, ("near",) * 3, DECAY_SEED)
    manager = generate_preset_pass_manager(optimization_level=3, backend=backend, seed_transpiler=SEED)
    decay_isa = [manager.run(pair.circuit) for pair in decay]
    base = plan["kernel_isa"] + [plan["dispatch_isa"]]
    return plan, decay, base, decay_isa


def submit(backend, plan, base, decay_isa) -> None:
    from qiskit_ibm_runtime import EstimatorV2, SamplerV2

    sampler = SamplerV2(mode=backend)
    sampler.options.default_shots = SHOTS
    sampler_job = sampler.run(base * REPEATS + decay_isa)
    estimator = EstimatorV2(mode=backend)
    estimator.options.resilience_level = 0
    estimator.options.default_precision = PRECISION
    estimator_job = estimator.run(list(zip(plan["folded"], plan["observables"])) * REPEATS)
    path = ROOT / "var" / f"ibm-repeat-{sampler_job.job_id()}.json"
    path.write_text(json.dumps({"backend": backend.name, "sampler": sampler_job.job_id(),
                                "estimator": estimator_job.job_id()}, indent=2), encoding="utf-8")
    print(f"Submitted. Collect with: --collect {path.relative_to(ROOT)}")


def collect(service, path: Path) -> None:
    ids = json.loads(path.read_text(encoding="utf-8"))
    backend = service.backend(ids["backend"])
    plan, decay, base, decay_isa = build(backend)
    sampler_job, estimator_job = service.job(ids["sampler"]), service.job(ids["estimator"])
    counts = [pub.data.meas.get_counts() for pub in sampler_job.result()]
    circuits = _circuits_of(sampler_job, base * REPEATS + decay_isa)
    size, runs = len(base), REPEATS * len(base)
    unique = circuits[:size] + circuits[runs:]
    simulated = simulate_device_noise(backend, unique, SHOTS)

    def simulated_kernel(index, qubits):
        return kernel_estimate(simulated[index], qubits) if simulated else None

    kernel = [{"qubits": p.num_qubits, "kind": p.kind, "exact": p.exact,
               "gates": two_qubit_gate_count(circuits[i]), "simulated": simulated_kernel(i, p.num_qubits),
               "hardware": [kernel_estimate(counts[r * size + i], p.num_qubits) for r in range(REPEATS)]}
              for i, p in enumerate(plan["kernel"])]
    decay_rows = [{"qubits": p.num_qubits, "exact": p.exact, "gates": two_qubit_gate_count(circuits[runs + i]),
                   "simulated": simulated_kernel(size + i, p.num_qubits),
                   "hardware": kernel_estimate(counts[runs + i], p.num_qubits)} for i, p in enumerate(decay)]
    values = [float(pub.data.evs) for pub in estimator_job.result()]
    step = len(ZNE_SCALE_FACTORS)
    folds = [values[r * step:(r + 1) * step] for r in range(REPEATS)]
    out = {
        "backend": backend.name, "created": str(sampler_job.creation_date),
        "jobs": [ids["sampler"], ids["estimator"]],
        "quantum_seconds": [_quantum_seconds(sampler_job), _quantum_seconds(estimator_job)],
        "kernel": kernel, "decay": decay_rows,
        "qaoa_gates": two_qubit_gate_count(circuits[size - 1]),
        "qaoa": [dispatch_probabilities(counts[r * size + size - 1], plan["dispatch"]) for r in range(REPEATS)],
        "qaoa_simulated": dispatch_probabilities(simulated[size - 1], plan["dispatch"]) if simulated else None,
        "vqe_exact": plan["vqe"].exact_energy, "vqe_folds": folds,
        "vqe_zne": [linear_zero_noise(ZNE_SCALE_FACTORS, row) for row in folds],
    }
    target = path.with_name(path.stem + "-results.json")
    target.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=1))
    print(f"Saved to {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", action="store_true")
    group.add_argument("--submit", action="store_true")
    group.add_argument("--collect", type=Path)
    parser.add_argument("--backend", default="ibm_kingston")
    args = parser.parse_args()
    from qiskit_ibm_runtime import QiskitRuntimeService

    service = QiskitRuntimeService()
    if args.collect:
        collect(service, args.collect)
        return
    backend = service.backend(args.backend)
    plan, decay, base, decay_isa = build(backend)
    print(f"{backend.name}: {REPEATS * len(base) + len(decay_isa)} Sampler circuits x {SHOTS} shots, "
          f"{REPEATS * len(plan['folded'])} Estimator circuits")
    for pair, circuit in zip(decay, decay_isa):
        print(f"  {pair.num_qubits} qubits  exact {pair.exact:.3f}  {two_qubit_gate_count(circuit)} two-qubit gates")
    if args.submit:
        submit(backend, plan, base, decay_isa)


if __name__ == "__main__":
    main()
