# Second Hardware Run: Error Bars and Kernel Decay

The experiments of [`quantum-hardware.md`](quantum-hardware.md) (2026-12-10 UTC) were repeated on
`ibm_kingston` on 2026-12-28 UTC with `scripts/repeat_ibm_hardware.py`: the 12 kernel pairs, QAOA and
VQE three times each, plus 21 new pairs of close readings from 2 to 8 qubits. 4000 shots per Sampler
circuit; Estimator precision 0.01.

## Kernel decay

Fit of K(measured) = K(exact) · exp(−εN) on the pairs of close readings, where N is the number of
two-qubit gates (least squares through the origin on the logarithm).

| Source | Pairs | ε per two-qubit gate | Gates to lose half the kernel |
|---|---|---|---|
| Hardware, 2026-12-10 | 6 | 0.33 ± 0.01 % | 211 |
| Hardware, 2026-12-28 | 27 | 0.53 ± 0.01 % | 130 |
| Device-noise simulation, 2026-12-28 | 27 | 0.27 ± 0.01 % | 255 |

ε is effective: it also absorbs single-qubit gates, decoherence and readout.

## What was repeated and what was not

| Result | 2026-12-10 | 2026-12-28 |
|---|---|---|
| Kernel, 8 qubits, first close pair (exact 0.372) | 0.203 | 0.138 (mean of 3) |
| Largest gap between device-noise simulation and hardware | 0.031 | 0.164 |
| QAOA, P(optimal dispatch) | 0.122 | 0.127 (0.120 to 0.133) |
| VQE error, raw | 0.068 | 0.063, 0.070, 0.053 |
| VQE error, this project's ZNE | 0.049 | 0.045, 0.050, 0.018 |

- The exponential decay holds, but its rate changed between the two dates.
- The device-noise simulation matched the first run and not the second one.
- This project's ZNE lowered the VQE error in all four runs. IBM's built-in ZNE was only run once.

## Limits

- Two dates cannot describe how the noise drifts over time.
- The 8-qubit circuits used the same physical qubits on both dates (1, 2, 3, 16, 20, 21, 22, 23); the
  2- and 4-qubit circuits did not. The median T2 of those eight qubits went from 192 to 125 µs, which
  may explain part of the change but does not prove it.
- The readings are synthetic.

## Evidence

Raw counts, energies, physical qubits and calibration of each job are in
[`data/evidence/`](data/evidence/), saved with `scripts/save_ibm_evidence.py`. File names use the
Lima date of the job.

Jobs: `dccvtjco4aoc73fgqgi0`, `dcd15q8290vc7396bj3g`, `dcd19jko4aoc73fgshmg` (first run),
`dcoud8cf4m3s73cmd240`, `dcoud8kf4m3s73cmd250` (second run).
