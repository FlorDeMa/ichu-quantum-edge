"""Download the raw evidence of finished IBM jobs: counts, energies, circuits' qubits and calibration.

    python scripts/save_ibm_evidence.py JOB_ID [JOB_ID ...]

Uses no QPU time. Writes one JSON per job to docs/data/evidence/, without account identifiers.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def job_circuits(job):
    inputs = job.inputs
    if "quantum_program" in inputs:
        return [item.circuit for item in inputs["quantum_program"].items]
    return [pub[0] if isinstance(pub, (tuple, list)) else pub.circuit for pub in inputs["pubs"]]


def describe(circuit) -> dict:
    pairs = [[circuit.find_bit(q).index for q in ins.qubits] for ins in circuit.data
             if len(ins.qubits) == 2 and ins.operation.name != "barrier"]
    return {"physical_qubits": sorted({q for pair in pairs for q in pair}),
            "two_qubit_gates": len(pairs), "depth": circuit.depth()}


def calibration(properties, qubits) -> dict:
    return {"last_update": str(properties.last_update_date), "qubits": {
        str(q): {"t1_us": properties.t1(q) * 1e6, "t2_us": properties.t2(q) * 1e6,
                 "readout_error": properties.readout_error(q)} for q in sorted(qubits)}}


def main() -> None:
    from qiskit_ibm_runtime import QiskitRuntimeService

    service = QiskitRuntimeService()
    for job_id in sys.argv[1:]:
        job = service.job(job_id)
        backend = job.backend()
        circuits = [describe(c) for c in job_circuits(job)]
        results = []
        for pub in job.result():
            if hasattr(pub.data, "meas"):
                results.append({"counts": pub.data.meas.get_counts()})
            else:
                results.append({"energy": float(pub.data.evs), "std": float(pub.data.stds)})
        qubits = {q for c in circuits for q in c["physical_qubits"]}
        data = {"job_id": job_id, "backend": backend.name, "created": job.creation_date.isoformat(),
                "status": str(job.status()), "circuits": circuits, "results": results,
                "calibration": calibration(backend.properties(datetime=job.creation_date), qubits)}
        path = ROOT / "docs" / "data" / "evidence" / f"{job.creation_date:%Y-%m-%d}-{job_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        print(path.name, len(results), "results")


if __name__ == "__main__":
    main()
