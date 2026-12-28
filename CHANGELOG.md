# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the
project intends to follow [Semantic Versioning](https://semver.org/) for published
releases. Implementation-only commits are consolidated instead of being listed
individually.

## [Unreleased]

## [1.10.0] - 2026-12-28

### Added

- Second run on `ibm_kingston` with repetitions and new kernel sizes: `docs/quantum-hardware-repeat.md`,
  `scripts/repeat_ibm_hardware.py` and `docs/data/ibm-kingston-2026-12-28.json`.
- Raw counts, energies and calibration of the five IBM jobs in `docs/data/evidence/`, saved with
  `scripts/save_ibm_evidence.py`.

### Changed

- The README and the Spanish overview no longer present the device-noise simulation as a reliable
  predictor: it matched the first run but not the second one.

## [1.9.1] - 2026-12-10

### Added

- `docs/que-es-y-para-que-sirve.md`: plain-language overview in Spanish of the project, its results
  on IBM hardware and its next steps, linked from the README.

## [1.9.0] - 2026-12-10

### Added

- First run on real quantum hardware: `docs/quantum-hardware.md` and `docs/img/hardware-kernel.png`
  with the kernel, QAOA and VQE results from `ibm_kingston`, interpreted in the README.
- `scripts/run_ibm_hardware.py` queues all jobs at once and saves their ids; `--collect`,
  `--no-wait` and `--sampler-job` let a long queue be waited out without spending QPU time again.
- The hardware figure adds the simulation with the device's noise next to the measured values.

### Removed

- `docs/img/hardware-kernel-rehearsal.png`, replaced by the figure from the real run.

## [1.8.0] - 2026-12-09

### Added

- `quantum/domain/hardware.py` and `scripts/run_ibm_hardware.py`: kernel fidelity, QAOA dispatch and
  VQE energy (raw, with gate-folding ZNE and with IBM's built-in ZNE) on an IBM Quantum QPU, next to a
  simulation with the device's calibrated noise; `--fake` rehearses the run locally for free.
- `scripts/save_ibm_account.py` stores the IBM API key from a hidden prompt, outside the repository;
  `requirements-hardware.txt` adds `qiskit-ibm-runtime`.
- `scripts/make_doc_figures.py` draws the figures in `docs/img` from the generated reports; the README
  now shows them with stills of the architecture and the alert demo.

## [1.7.0] - 2026-12-08

### Added

- `quantum/domain/scalability.py`: dispatch instances built with NumPy for herds of up to 1000
  collars, solved with top risk, greedy local search, Ocean tabu, simulated and path-integral
  annealing, and an exact HiGHS MILP; and a kernel concentration experiment for the ZZ feature map
  from 2 to 16 qubits.
- `scripts/run_scalability_benchmark.py` and `docs/quantum-scalability.md` with the results, plus an
  optional `--leap` column for the D-Wave Leap hybrid solver.

## [1.6.0] - 2026-12-08

### Added

- `scripts/start_quantum_demo.ps1` starts a demo edge with its own database and quantum alerts,
  registers devices from a private file, optionally opens an ngrok tunnel, and warms up the
  classifier.
- `scripts/demo_quantum_tour.py` runs a seeded, paced terminal tour of the quantum features for a
  screen recording alongside the Wokwi collar and alert panel.

## [1.5.0] - 2026-12-07

### Added

- `notebooks/quantum_math_walkthrough.ipynb`: the mathematics behind each quantum module (linear
  algebra, the sensor Ising Hamiltonian and VQE, the quantum kernel, the dispatch QUBO and its
  penalty, noise and zero-noise extrapolation), committed with executed outputs and figures.
- `requirements-notebook.txt` and a test that executes the notebook when its tooling is installed.

## [1.4.0] - 2026-12-07

### Added

- Noise analysis with `qiskit-aer`: a depolarizing and readout noise model scaled by the two-qubit
  error rate, VQE mitigated with zero-noise extrapolation (global gate folding), and QAOA measured by
  the probability of sampling the optimal dispatch. `GET /api/v1/quantum/noise-analysis` returns
  both for one error rate.
- The benchmark sweeps the two-qubit error from 0 to 5% for VQE and QAOA.

## [1.3.0] - 2026-12-07

### Added

- D-Wave Ocean solver for the alert dispatch QUBO: a dimod binary quadratic model sampled with
  simulated annealing and path-integral (simulated quantum) annealing, a tight capacity penalty, and
  a temperature schedule derived from the model. `GET /api/v1/quantum/dispatch-plan` and
  `GET /api/v1/quantum/benchmark` return both results under `oceanAnnealing`.
- The benchmark compares the Ocean samplers on herds of up to 30 collars with Qiskit's automatic
  penalty and the tight penalty.

## [1.2.0] - 2026-12-07

### Added

- `scripts/run_quantum_benchmark.py` compares QSVC, VQE and QAOA with classical baselines over fixed
  seeds and writes Markdown tables; results are in `docs/quantum-benchmark.md` and summarized in the
  README.

## [1.1.0] - 2026-12-07

### Added

- `quantum` bounded context built with Qiskit and NumPy: a linear algebra toolkit and statevector
  simulator, a VQE stress score over a 2-qubit Ising Hamiltonian built from collar sensors, a quantum
  kernel SVM (QSVC) that classifies estrus and critical anomalies, and a QUBO alert dispatch solved with
  QAOA and compared with simulated annealing and an exact solver.
- Quantum endpoints: `POST /api/v1/quantum/analyze-reading`, `GET /api/v1/quantum/health-analysis`,
  `GET /api/v1/quantum/dispatch-plan` and `GET /api/v1/quantum/benchmark`.
- `QUANTUM_ALERTS_ENABLED` (default `false`): incoming collar readings also go through the quantum
  classifier, and possible estrus or critical anomalies raise local alerts for the Wokwi alert panel.
- `--mode estrus` in the collar simulator.

## [1.0.0] - 2026-12-04

### Added

- Device endpoints accept the API key as `Authorization: ApiKey <key>` in addition to `X-API-Key`, so
  collars that send only the Authorization header can authenticate; `X-API-Key` wins when both are sent.
- Water trough readings: `POST /api/v1/monitoring/water-readings` accepts the water temperature, or the
  reason the probe could not capture one, with the heater state. Retries are idempotent by `event_id`,
  and synchronization sends each reading to the ICHU cloud in its own request.

## [0.2.0] - 2026-11-14

### Removed

- The water trough controller is no longer planned; the edge serves the collar and the alert display panel.

### Added

- README guide for a local end-to-end demo (collar, edge, backend, and web application) with a
  troubleshooting table.
- GitHub Actions `test` job that runs the unit test suite on pull requests.
- Periodic synchronizer command, `flask --app app synchronize`, with `--interval` and `--once`,
  back-off after failed cycles, and a clean stop on Ctrl+C.
- `SYNC_INTERVAL_SECONDS` configuration, from 5 to 3600 seconds (default 15).
- `deferred` count in the `POST /api/v1/synchronizations` response.
- Collar assignments (lot and life stage) are downloaded from the cloud on every synchronization, and a
  collar that the cloud no longer lists loses its assignment. Each cycle logs the number downloaded.
- `assignments` count in the `POST /api/v1/synchronizations` response.
- `flask --app app register-device DEVICE_ID` registers a collar with the key in the `DEVICE_API_KEY`
  environment variable, so a collar that exists only in the cloud can authenticate.
- `invalid_reasons` in telemetry readings: a collar reports why a measurement it could not capture is
  missing. The reason is stored, echoed in the response, and sent to the cloud as `invalidReason`.
  Existing databases gain the column when the service starts.
- Collar simulator, `scripts/simulate_collar.py`, which sends the firmware telemetry JSON with its
  retry rules to the edge, for tests without hardware.
- `heart_rate` (30 to 200 bpm) and `methane_index` (0 to 100, an uncalibrated MQ-2 index, not ppm) in
  telemetry readings. Both are optional, echoed in the response, and sent to the cloud as `heartRate`
  and `methaneIndex`. A `HeartRate` threshold raises a `HeartRate` alert, and a `MethaneIndex` threshold
  raises a `Methane` alert. Existing databases gain the columns when the service starts.
- Warning and Critical thresholds for the same metric and life stage. A reading that breaks both raises
  one alert, at the Critical severity.
- Collar simulator modes `tachycardia` (85 to 89 bpm, a Warning), `tachycardia-critical` (100 to 120 bpm),
  `methane-spike`, and `methane-critical`. Every simulated reading now includes a `methane_index` and
  either a `heart_rate` or the reason its pulse sensor failed.

### Changed

- Documented the backend gateway key format `{gatewayId}.{secret}` and the key of the
  seeded development gateway, which replaces the backend's development simulation.
- The gateway id is derived from `EDGE_GATEWAY_KEY`; `EDGE_GATEWAY_ID` is removed.
- Production requires an https `CLOUD_API_BASE_URL`, except for localhost.
- SQLite runs in WAL mode so reads continue while another process writes.
- A cloud `Conflict` keeps the entry pending and is retried up to 5 times before the entry is
  rejected with the cloud's reason.
- A batch that the cloud refuses with HTTP 400 or 422 is split, so only the invalid entries are retried and, after 5 refusals, rejected.
- Existing databases gain the `sync_attempts` column when the service starts.
- Development seeding registers the development devices only; their lots and life stages come from the cloud.
- `position.accuracy_meters` is required, and a geofence is violated only when the position is farther
  outside than the tolerance plus the GPS accuracy.
- A threshold for a metric that the edge does not know is skipped with a warning, so the other
  rules still apply after the cloud adds a metric.
- Alert deduplication compares severity: a recent alert of the same type suppresses a new one only when
  its severity is equal or higher, so a violation that worsens within the window raises a new alert.

## [0.1.0] - 2026-11-07

### Added

- Device authentication with `device_id` and `X-API-Key` through the IAM bounded
  context, with salted PBKDF2 verifiers, rotation, and revocation at the domain level.
- Telemetry ingestion for body temperature, activity index, battery level, and GPS
  position, with idempotent retries and `409 Conflict` for reused event IDs.
- Local alerting against cached thresholds by life stage and geofences by lot, with
  alert deduplication per device and type.
- Store-and-forward synchronization with the ICHU cloud API: rules refresh with
  revision checks, and batched readings and alerts with per-entry outcomes.
- `GET /api/v1/status`, `GET /api/v1/monitoring/alerts` (authenticated per device), and
  `POST /api/v1/synchronizations` endpoints.
- Application factory, environment-specific configuration with validation, and
  development seeding of devices and lot assignments.
- Architecture decision records, technical user stories, and a class diagram.
- Cloud answers of `Conflict` mark entries rejected with the cloud's reason.
- Rejected gateway credentials (HTTP 401 or 403) return `502 Bad Gateway` from synchronization
  and keep records pending.
- Cloud synchronization is disabled in the development profile until `CLOUD_API_BASE_URL` is set.
