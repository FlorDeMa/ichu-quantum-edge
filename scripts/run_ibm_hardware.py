"""Run the kernel, dispatch and VQE experiments on an IBM Quantum QPU and write a report.

First save your API key once with ``python scripts/save_ibm_account.py``. Then:

    python scripts/run_ibm_hardware.py --fake      # rehearsal on a local fake device, free
    python scripts/run_ibm_hardware.py             # least busy real QPU, asks before submitting

A real run sends one Sampler job (13 circuits) and up to two Estimator jobs, roughly one to two
minutes of QPU time on the Open Plan. The report goes to docs/quantum-hardware.md and the raw
counts and job ids to var/.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qiskit.transpiler import generate_preset_pass_manager  # noqa: E402

from quantum.domain.hardware import (  # noqa: E402
    build_dispatch_experiment,
    build_kernel_experiment,
    build_vqe_experiment,
    dispatch_probabilities,
    fold_with_barriers,
    kernel_estimate,
    linear_zero_noise,
    two_qubit_gate_count,
)
from quantum.domain.noise import ZNE_SCALE_FACTORS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SEED = 7


def _runtime():
    try:
        import qiskit_ibm_runtime
    except ImportError:
        sys.exit("Install the hardware extras first: pip install -r requirements-hardware.txt")
    return qiskit_ibm_runtime


def get_backend(fake: bool, name: str | None):
    runtime = _runtime()
    if fake:
        from qiskit_ibm_runtime.fake_provider import FakeFez

        return FakeFez()
    try:
        service = runtime.QiskitRuntimeService()
    except Exception as error:  # no saved account, expired key...
        sys.exit(f"Could not open your IBM Quantum account ({error}). "
                 "Run: python scripts/save_ibm_account.py")
    if name:
        return service.backend(name)
    return service.least_busy(simulator=False, operational=True)


def prepare(backend):
    """Build and transpile every circuit for the backend."""
    optimized = generate_preset_pass_manager(optimization_level=3, backend=backend, seed_transpiler=SEED)
    kernel = build_kernel_experiment()
    dispatch = build_dispatch_experiment()
    vqe = build_vqe_experiment()
    kernel_isa = [optimized.run(pair.circuit) for pair in kernel]
    dispatch_isa = optimized.run(dispatch.circuit)
    vqe_isa = optimized.run(vqe.circuit)
    # Every folded circuit runs on the same physical qubits, so only the noise scale changes.
    pinned = generate_preset_pass_manager(
        optimization_level=3, backend=backend, seed_transpiler=SEED,
        initial_layout=vqe_isa.layout.initial_index_layout(filter_ancillas=True),
    )
    folded = [pinned.run(fold_with_barriers(vqe.circuit, scale)) for scale in ZNE_SCALE_FACTORS]
    observables = [vqe.observable.apply_layout(circuit.layout) for circuit in folded]
    return {
        "kernel": kernel, "kernel_isa": kernel_isa, "dispatch": dispatch, "dispatch_isa": dispatch_isa,
        "vqe": vqe, "vqe_isa": folded[0], "observables": observables, "folded": folded,
    }


def print_plan(backend, plan, shots: int, skip_vqe: bool) -> None:
    print(f"Backend: {backend.name} ({backend.num_qubits} qubits)")
    rows = [("Kernel fidelity", plan["kernel_isa"], f"{shots} shots each"),
            ("QAOA dispatch", [plan["dispatch_isa"]], f"{shots} shots")]
    if not skip_vqe:
        rows.append(("VQE + folding", plan["folded"], "Estimator, precision 0.01"))
    for label, circuits, budget in rows:
        gates = max(two_qubit_gate_count(c) for c in circuits)
        depth = max(c.depth() for c in circuits)
        print(f"  {label:16s} {len(circuits):2d} circuits, up to {gates} two-qubit gates, depth {depth}, {budget}")


def run_sampler(backend, circuits, shots: int):
    runtime = _runtime()
    sampler = runtime.SamplerV2(mode=backend)
    sampler.options.default_shots = shots
    job = sampler.run(circuits)
    print(f"Sampler job {job.job_id()} running locally...")
    result = job.result()
    return job, [pub.data.meas.get_counts() for pub in result]


def simulate_device_noise(backend, circuits, shots: int):
    """Same circuits on Aer with the device's calibrated noise; None if it cannot be built."""
    try:
        from qiskit_aer import AerSimulator

        simulator = AerSimulator.from_backend(backend)
        result = simulator.run(circuits, shots=shots, seed_simulator=SEED).result()
        return [result.get_counts(index) for index in range(len(circuits))]
    except Exception as error:
        print(f"Device-noise simulation skipped: {error}")
        return None


def submit_sampler(backend, circuits, shots: int):
    """Queue the Sampler job and return it without waiting."""
    sampler = _runtime().SamplerV2(mode=backend)
    sampler.options.default_shots = shots
    job = sampler.run(circuits)
    print(f"Sampler job {job.job_id()} submitted")
    return job


def submit_estimators(backend, plan, precision: float, ibm_zne: bool) -> dict:
    """Queue the folded-circuit Estimator job and, optionally, IBM's built-in ZNE job."""
    runtime = _runtime()
    estimator = runtime.EstimatorV2(mode=backend)
    estimator.options.resilience_level = 0
    estimator.options.default_precision = precision
    jobs = {"folded": estimator.run(list(zip(plan["folded"], plan["observables"])))}
    print(f"Estimator job {jobs['folded'].job_id()} submitted (raw and folded circuits)")
    if ibm_zne:
        estimator = runtime.EstimatorV2(mode=backend)
        estimator.options.resilience_level = 0
        estimator.options.default_precision = precision
        estimator.options.resilience.zne_mitigation = True
        estimator.options.resilience.zne.noise_factors = ZNE_SCALE_FACTORS
        estimator.options.resilience.zne.extrapolator = "linear"
        jobs["ibm_zne"] = estimator.run([(plan["vqe_isa"], plan["observables"][0])])
        print(f"Estimator job {jobs['ibm_zne'].job_id()} submitted (IBM built-in ZNE)")
    return jobs


def save_job_ids(backend, shots: int, sampler_job, estimator_jobs: dict) -> Path:
    """Record the job ids so the results can be collected later, from any terminal."""
    path = ROOT / "var" / f"ibm-jobs-{sampler_job.job_id()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "backend": backend.name, "shots": shots, "sampler": sampler_job.job_id(),
        "estimator": {kind: job.job_id() for kind, job in estimator_jobs.items()},
    }, indent=2), encoding="utf-8")
    return path


def _circuits_of(job, fallback):
    """The circuits a job really ran, so the report matches them even if calibration changed."""
    try:
        inputs = job.inputs
        if "quantum_program" in inputs:  # newer runtime: one CircuitItem per circuit
            circuits = [item.circuit for item in inputs["quantum_program"].items]
        else:
            circuits = [pub[0] if isinstance(pub, (tuple, list)) else pub.circuit
                        for pub in inputs["pubs"]]
        return circuits if len(circuits) == len(fallback) else fallback
    except Exception:
        return fallback


def collect(path: Path, output: Path | None) -> int:
    """Wait for the jobs listed in ``path`` and write the report; no new QPU time is used."""
    ids = json.loads(path.read_text(encoding="utf-8"))
    runtime = _runtime()
    service = runtime.QiskitRuntimeService()
    backend = service.backend(ids["backend"])
    plan = prepare(backend)
    sampler_job = service.job(ids["sampler"])
    print(f"Waiting for Sampler job {sampler_job.job_id()} ({sampler_job.status()})...")
    hardware_counts = [pub.data.meas.get_counts() for pub in sampler_job.result()]
    circuits = _circuits_of(sampler_job, plan["kernel_isa"] + [plan["dispatch_isa"]])
    plan["kernel_isa"], plan["dispatch_isa"] = circuits[:-1], circuits[-1]
    jobs, vqe_values = [sampler_job], None
    if "folded" in ids["estimator"]:
        folded_job = service.job(ids["estimator"]["folded"])
        print(f"Waiting for Estimator job {folded_job.job_id()} ({folded_job.status()})...")
        folded = [float(pub.data.evs) for pub in folded_job.result()]
        jobs.append(folded_job)
        ibm_value = None
        if "ibm_zne" in ids["estimator"]:
            zne_job = service.job(ids["estimator"]["ibm_zne"])
            print(f"Waiting for Estimator job {zne_job.job_id()} ({zne_job.status()})...")
            ibm_value = float(zne_job.result()[0].data.evs)
            jobs.append(zne_job)
        vqe_values = (folded, ibm_value)
    simulated_counts = simulate_device_noise(backend, circuits, ids["shots"])
    write_outputs(backend, plan, hardware_counts, simulated_counts, vqe_values, False, jobs,
                  ids["shots"], output)
    return 0


def write_outputs(backend, plan, hardware_counts, simulated_counts, vqe_values, fake: bool, jobs,
                  shots: int, output: Path | None) -> None:
    report = build_report(backend, plan, hardware_counts, simulated_counts, vqe_values, fake, jobs, shots)
    output = output or (ROOT / ("var/quantum-hardware-fake.md" if fake else "docs/quantum-hardware.md"))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw = ROOT / "var" / f"ibm-hardware-{backend.name}-{stamp}.json"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text(json.dumps({
        "backend": backend.name, "fake": fake, "shots": shots,
        "jobs": [job.job_id() for job in jobs], "counts": hardware_counts,
        "simulated_counts": simulated_counts, "vqe": vqe_values,
    }, indent=2), encoding="utf-8")
    print(report)
    print(f"Report: {output}\nRaw data: {raw}")


def run_fake_estimator(backend, plan, precision: float) -> list[float]:
    """Rehearsal only: the local runtime Estimator cannot hold a 156-qubit observable, so the
    folded 2-qubit circuits run on Aer with the fake device's noise model instead."""
    from qiskit_aer.noise import NoiseModel
    from qiskit_aer.primitives import EstimatorV2 as AerEstimator

    noise = NoiseModel.from_backend(backend)
    native = generate_preset_pass_manager(
        optimization_level=3, basis_gates=noise.basis_gates, seed_transpiler=SEED
    )
    estimator = AerEstimator(options={
        "backend_options": {"noise_model": noise, "seed_simulator": SEED},
        "default_precision": precision,
    })
    pubs = [(native.run(fold_with_barriers(plan["vqe"].circuit, scale)), plan["vqe"].observable)
            for scale in ZNE_SCALE_FACTORS]
    return [float(pub.data.evs) for pub in estimator.run(pubs).result()]


def _quantum_seconds(job):
    try:
        return job.metrics().get("usage", {}).get("quantum_seconds")
    except Exception:
        return None


def build_report(backend, plan, hardware_counts, simulated_counts, vqe_values, fake: bool,
                 jobs, shots: int) -> str:
    kernel, dispatch, vqe = plan["kernel"], plan["dispatch"], plan["vqe"]
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    used = [s for s in (_quantum_seconds(job) for job in jobs) if s is not None]
    device = (f"`{backend.name}` ({backend.num_qubits} qubits)"
              + (", a local fake backend with that device's noise, not real hardware" if fake else ""))
    lines = [
        "# Quantum Hardware Run" + (" (rehearsal on a fake backend)" if fake else ""),
        "",
        f"Generated by `scripts/run_ibm_hardware.py` on {when}. Device: {device}. "
        f"{shots} shots per circuit, transpiled at optimization level 3 with seed {SEED}, no "
        "error mitigation unless stated.",
        "",
        "Jobs: " + ", ".join(f"`{job.job_id()}`" for job in jobs)
        + (f". QPU time reported by IBM: {sum(used):.0f} s." if used else "."),
        "",
        "## Kernel fidelity",
        "",
        "P(all zeros) after U(x) U(y)^† for the ZZ feature map of the QSVC. On a fully noisy "
        "device it tends to the uniform floor 1/2^n.",
        "",
        "| Qubits | Pair | Exact K | " + ("Device-noise simulation | " if simulated_counts else "")
        + ("Fake device" if fake else "Hardware") + " | Uniform floor | Two-qubit gates | Depth |",
        "|---|---|---|" + ("---|" if simulated_counts else "") + "---|---|---|---|",
    ]
    for index, pair in enumerate(kernel):
        isa = plan["kernel_isa"][index]
        cells = [str(pair.num_qubits), pair.kind, f"{pair.exact:.3f}"]
        if simulated_counts:
            cells.append(f"{kernel_estimate(simulated_counts[index], pair.num_qubits):.3f}")
        cells += [f"{kernel_estimate(hardware_counts[index], pair.num_qubits):.3f}",
                  f"{1 / 2 ** pair.num_qubits:.3f}", str(two_qubit_gate_count(isa)), str(isa.depth())]
        lines.append("| " + " | ".join(cells) + " |")

    hw_opt, hw_feasible = dispatch_probabilities(hardware_counts[-1], dispatch)
    lines += [
        "",
        "## QAOA dispatch: 4 collars, choose 2",
        "",
        f"QAOA p=1 with angles optimized without noise (β={dispatch.parameters[0]:.3f}, "
        f"γ={dispatch.parameters[1]:.3f}); optimal dispatch `{dispatch.optimal_key}` "
        f"(little-endian). Circuit: {two_qubit_gate_count(plan['dispatch_isa'])} two-qubit gates, "
        f"depth {plan['dispatch_isa'].depth()}.",
        "",
        "| Source | P(optimal dispatch) | P(2 collars chosen) |",
        "|---|---|---|",
        f"| Noiseless simulation | {dispatch.ideal_optimal_probability:.3f} "
        f"| {dispatch.ideal_feasible_probability:.3f} |",
    ]
    if simulated_counts:
        sim_opt, sim_feasible = dispatch_probabilities(simulated_counts[-1], dispatch)
        lines.append(f"| Device-noise simulation | {sim_opt:.3f} | {sim_feasible:.3f} |")
    lines += [
        f"| {'Fake device' if fake else 'Hardware'} | {hw_opt:.3f} | {hw_feasible:.3f} |",
        f"| Random guess | {dispatch.random_guess_probability:.3f} "
        f"| {len(dispatch.feasible_keys) * dispatch.random_guess_probability:.3f} |",
    ]
    if vqe_values is not None:
        folded, ibm_value = vqe_values
        ours = linear_zero_noise(ZNE_SCALE_FACTORS, folded)
        rows = [("Exact ground energy", vqe.exact_energy),
                ("Noiseless VQE optimum", vqe.ideal_energy),
                ("Raw measurement (fold 1x)", folded[0]),
                (f"Our ZNE (folds {', '.join(map(str, ZNE_SCALE_FACTORS))}: "
                 + ", ".join(f"{v:.3f}" for v in folded) + ")", ours)]
        if ibm_value is not None:
            rows.append(("IBM built-in ZNE (same factors, linear)", ibm_value))
        lines += [
            "",
            "## VQE: fever scenario of the stress Hamiltonian",
            "",
            f"2 qubits, RealAmplitudes with angles optimized without noise. Circuit: "
            f"{two_qubit_gate_count(plan['vqe_isa'])} two-qubit gates. Estimator precision 0.01.",
            "",
            "| Method | Energy | Error vs exact |",
            "|---|---|---|",
            *[f"| {label} | {value:.4f} | {abs(value - vqe.exact_energy):.4f} |" for label, value in rows],
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fake", action="store_true", help="rehearse on a local fake device")
    parser.add_argument("--backend", help="QPU name; default: the least busy one")
    parser.add_argument("--shots", type=int, default=4000)
    parser.add_argument("--precision", type=float, default=0.01, help="Estimator precision")
    parser.add_argument("--skip-vqe", action="store_true")
    parser.add_argument("--skip-ibm-zne", action="store_true", help="skip the built-in ZNE job")
    parser.add_argument("--yes", action="store_true", help="submit without asking")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--no-wait", action="store_true",
                        help="queue the jobs, save their ids and exit; collect later")
    parser.add_argument("--collect", type=Path, metavar="IDS_FILE",
                        help="wait for the jobs saved in var/ibm-jobs-*.json and write the report")
    parser.add_argument("--sampler-job", metavar="JOB_ID",
                        help="reuse a Sampler job already submitted instead of sending a new one")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.collect:
        return collect(args.collect, args.output)

    reused = None
    if args.sampler_job and not args.fake:  # the new jobs must run on the same QPU
        reused = _runtime().QiskitRuntimeService().job(args.sampler_job)
        backend = reused.backend()
    else:
        backend = get_backend(args.fake, args.backend)
    plan = prepare(backend)
    print_plan(backend, plan, args.shots, args.skip_vqe)

    if args.fake:  # local rehearsal: every job runs immediately on this computer
        circuits = plan["kernel_isa"] + [plan["dispatch_isa"]]
        sampler_job, hardware_counts = run_sampler(backend, circuits, args.shots)
        # IBM's server-side ZNE has no local equivalent, so the rehearsal skips it.
        vqe_values = None if args.skip_vqe else (run_fake_estimator(backend, plan, args.precision), None)
        write_outputs(backend, plan, hardware_counts, None, vqe_values, True, [sampler_job],
                      args.shots, args.output)
        return 0

    what = "the Estimator jobs" if args.sampler_job else "these jobs"
    if args.sampler_job and args.skip_vqe:
        what = None
    if what and not args.yes:
        if input(f"Submit {what} to the real QPU? [y/N] ").strip().lower() not in ("y", "yes", "s", "si"):
            print("Nothing submitted.")
            return 0
    if reused is not None:
        sampler_job = reused
        print(f"Reusing Sampler job {sampler_job.job_id()} ({sampler_job.status()})")
    else:
        sampler_job = submit_sampler(backend, plan["kernel_isa"] + [plan["dispatch_isa"]], args.shots)
    # The Estimator jobs queue right away, in parallel with the Sampler job.
    estimator_jobs = {} if args.skip_vqe else submit_estimators(
        backend, plan, args.precision, ibm_zne=not args.skip_ibm_zne
    )
    ids = save_job_ids(backend, args.shots, sampler_job, estimator_jobs)
    print(f"Job ids saved to {ids}. You can close this window and later run:\n"
          f"  python scripts/run_ibm_hardware.py --collect {ids.relative_to(ROOT)}")
    if args.no_wait:
        return 0
    return collect(ids, args.output)


if __name__ == "__main__":
    sys.exit(main())
