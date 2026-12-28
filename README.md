# ICHU Edge Service

`ichu_edge_service` is the edge gateway software of the ICHU ranch-monitoring
solution. It runs on the **Portable Edge Gateway** installed on the ranch, where
connectivity to the cloud is intermittent. The service receives telemetry from
**Cattle Band** smart collars over the local network, stores every reading
locally, raises alerts from cached rules even while offline, and synchronizes
pending data with the ICHU cloud API (Operations & Monitoring) when the
connection is available.

The service follows a Domain-Driven Design (DDD) approach. It separates device
authentication (IAM) from cattle monitoring (Monitoring), and both contexts reach
other systems only through anti-corruption layers.

## Current Scope

The service implements the edge side of the monitoring capability:

- **Implemented**
  - device authentication with `device_id` and `X-API-Key`
  - ingestion of body temperature, activity index, heart rate, methane index, battery level and GPS position
  - ingestion of water trough temperature, or the reason a failed probe could not capture one, with the heater state
  - idempotent persistence in SQLite with a per-reading synchronization status
  - local alerting from cached thresholds and geofences, with deduplication by severity
  - store-and-forward synchronization of readings and alerts in batches, and of water readings one at a time
  - periodic synchronization as a separate command (`flask --app app synchronize`)
  - refresh of the cached monitoring rules from the cloud, with revision checks
  - refresh of the collar assignments (lot and life stage) from the cloud
  - registration of collars with `flask --app app register-device`
  - an operational status endpoint and a local alert listing for the display panel
  - development seeding of devices
- **Not implemented yet**
  - alert acknowledgement
  - Bluetooth Low Energy (BLE) communication with the collars

## Why DDD for an IoT Edge Service?

Collars, rules, alerts, and cloud contracts change at different speeds. DDD keeps
those concerns separate: the monitoring rules can evolve without touching how
devices authenticate, and the cloud contract can change without touching the
domain model.

### 1. IAM (Identity and Access Management)

- **Core concept**: `Device`
- **Primary responsibility**: verify the API key of a registered device

### 2. Monitoring

- **Core concepts**: `TelemetryReading`, `MonitoringAlert`, `MonitoringRuleSet`
- **Primary responsibility**: validate and persist readings, evaluate them against
  the cached rules, and synchronize the results with the cloud

Monitoring delegates device authentication to IAM through the
`IamAntiCorruptionLayer`. It talks to the ICHU cloud API through the
`IchuCloudAntiCorruptionLayer`, which translates the camelCase cloud contract into
Monitoring's domain language.

## Layered Architecture

Each bounded context follows the same structure:

- **Domain**: value objects, aggregates, domain services, and repository protocols;
  no Flask, Peewee, or `requests` imports
- **Application**: use-case services that coordinate aggregates and repositories
- **Infrastructure**: Peewee models, repository implementations, and the cloud HTTP client
- **Integration**: anti-corruption layers to other contexts and to the cloud
- **Interfaces**: Flask Blueprints and Pydantic request models

### Project Structure

```text
ichu-edge-service/
├── app.py                      application factory and development runner
├── config.py                   environment configuration loader
├── shared/
│   ├── infrastructure/         SQLite database singleton and table creation
│   └── interfaces/             status endpoint
├── iam/
│   ├── domain/
│   ├── application/
│   ├── infrastructure/
│   └── interfaces/
├── monitoring/
│   ├── domain/
│   ├── application/
│   ├── infrastructure/
│   ├── integration/
│   └── interfaces/
├── tests/
└── docs/
```

## Technical Stories

Technical stories describe the integration contract from the perspective of the
collar and gateway firmware and of the platform developers.

- Source of truth: [`docs/user-stories.md`](docs/user-stories.md)
- Story style: `As a ... I want to ... so that ...` with Gherkin acceptance
  criteria (`Given/When/Then`)

### Story-to-Context Mapping

- **Monitoring bounded context**: `TS-EDGE-001`, `TS-EDGE-003`, `TS-EDGE-004`,
  `TS-EDGE-005`, `TS-EDGE-006`, `TS-EDGE-008`, `TS-EDGE-009`
- **IAM bounded context**: `TS-EDGE-002`
- **Application bootstrap and shared infrastructure**: `TS-EDGE-007`

## Technology Stack

- Python 3.13
- Flask 3.1 (Blueprints and application factory)
- Peewee 4.5 and SQLite
- Pydantic 2
- python-dotenv
- requests

Exact dependency versions are declared in [`requirements.txt`](requirements.txt).

## Getting Started

### 1. Create a virtual environment and install dependencies

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

bash:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure local development settings

The development profile starts without any cloud or secret: cloud synchronization is
disabled (`CLOUD_API_BASE_URL` is empty) and development seeding is off. To seed the
development devices, set the values below. Use placeholder values that are unique to
your machine and never commit them.

Windows PowerShell:

```powershell
$env:APP_ENV = "development"
$env:SEED_DEVELOPMENT_DATA = "true"
$env:DEVELOPMENT_DEVICE_API_KEY = "replace-with-a-unique-local-device-key"
```

bash:

```sh
export APP_ENV=development
export SEED_DEVELOPMENT_DATA=true
export DEVELOPMENT_DEVICE_API_KEY='replace-with-a-unique-local-device-key'
```

To synchronize with a local ICHU backend, see [Synchronization with the Cloud](#synchronization-with-the-cloud).

### 3. Run the service

Windows PowerShell:

```powershell
.\.venv\Scripts\python app.py
```

bash:

```sh
python app.py
```

### 4. Run the test suite

Windows PowerShell:

```powershell
.\.venv\Scripts\python -m unittest discover -s tests -v
```

bash:

```sh
python -m unittest discover -s tests -v
```

## Configuration

The checked-in environment files define the settings for each environment.
`APP_ENV` selects `.env.development` or `.env.production`, and process environment
variables override values in that file. `config.py` parses and validates every
setting; it does not supply defaults for missing settings.

| Key | Development | Production | Rule |
|---|---|---|---|
| `APP_ENV` | `development` | `production` | Must match the selected file |
| `DEBUG` | `true` | `false` | Must be `false` in production |
| `DATABASE_PATH` | `ichu_edge.db` | `var/ichu_edge.db` | Non-empty; relative paths resolve from the project root |
| `HOST` | `127.0.0.1` | `0.0.0.0` | Non-empty |
| `PORT` | `5000` | `5000` | Integer from 1 to 65535 |
| `SEED_DEVELOPMENT_DATA` | `false` | `false` | Must be `false` in production |
| `DEVELOPMENT_DEVICE_API_KEY` | empty | empty | Required when seeding is enabled |
| `CLOUD_API_BASE_URL` | empty | empty | Empty disables synchronization; otherwise an http(s) URL, which must be https in production except for localhost |
| `EDGE_GATEWAY_KEY` | empty | empty | `{gatewayId}.{secret}` issued by the backend; the gateway id is read from the key; required when `CLOUD_API_BASE_URL` is set; never committed |
| `ALERT_DEDUPLICATION_MINUTES` | `15` | `15` | Integer from 1 to 1440 |
| `SYNC_BATCH_SIZE` | `100` | `100` | Integer from 1 to 500 |
| `SYNC_INTERVAL_SECONDS` | `15` | `15` | Integer from 5 to 3600; the pause between synchronizer cycles |
| `CLOUD_TIMEOUT_SECONDS` | `10` | `10` | Integer from 1 to 60; a Render cold start can take about a minute, so a timed-out cycle is retried by the next one |

For production, set `APP_ENV=production` in the process environment and supply
secrets through the deployment's secret mechanism. Production disables debug mode
and development seeding, and should run behind a production WSGI server rather
than Flask's built-in server.

Keep `EDGE_GATEWAY_KEY` and `DEVELOPMENT_DEVICE_API_KEY` out of the `.env.*` files. Set them as
user environment variables, as shown in [Synchronization with the Cloud](#synchronization-with-the-cloud).

## Runtime Behavior

Before the first request is served, `create_app()`:

- loads and validates the configuration
- initializes the SQLite database and creates the `devices`, `telemetry_readings`,
  `monitoring_alerts`, `monitoring_rule_sets`, `monitoring_thresholds`,
  `monitoring_geofences`, `device_assignments`, and `water_readings` tables when they are
  missing
- migrates stored device credentials to salted PBKDF2 verifiers, adds the
  revocation column to existing device tables, adds the `sync_attempts`
  column to existing reading and alert tables, and adds the `invalid_reasons`,
  `heart_rate`, and `methane_index` columns to existing reading tables
- seeds the development devices only when explicitly enabled

Monitoring then processes each reading in this order:

1. The device is authenticated through the IAM anti-corruption layer.
2. The reading is created through the domain factory and persisted idempotently.
3. A retry of an accepted reading returns the stored reading and raises no alerts.
4. A new reading is evaluated against the cached thresholds and geofences of its
   device assignment.
5. Each violation becomes an alert unless the device raised an alert of the same type with equal or
   higher severity within `ALERT_DEDUPLICATION_MINUTES`. A worsening condition, such as a Warning that
   becomes Critical, raises a new alert. A reading that breaks both the Warning and the Critical rules
   of one metric raises a single violation, at the Critical severity.

A measurement with an invalid reason has no value, so it is not evaluated. A geofence
is violated only when the position is farther outside its polygon than the geofence
tolerance plus the reported `accuracy_meters`, so the GPS error alone does not raise an alert.

Every reading and alert starts with the `pending` synchronization status and is
marked `synced` or `rejected` once the cloud answers. A conflicting answer keeps it
`pending` until its attempts run out (see [Synchronize with the cloud](#synchronize-with-the-cloud)).

## Development Devices

When `SEED_DEVELOPMENT_DATA=true`, the following devices are registered with the
`DEVELOPMENT_DEVICE_API_KEY` value. Their identifiers match the collars seeded in the
backend's development data. The gateway seeds no lots or life stages for them: they arrive
with the cloud assignments at the next synchronization, and a collar is evaluated only after that.

| Device ID | Role |
|---|---|
| `9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93` | collar |
| `ae5b6a4c-4b7f-4a95-9ebb-5f6a7b8c9da4` | collar |
| `bf6c7b5d-5c8a-4ba6-8fcc-6a7b8c9daeb5` | display panel |

The display panel authenticates the alert listing with its own device identifier and key.

Life stages come from the cloud Cattle Information values (`Calf`, `Heifer`,
`MilkingCow`, `FatteningBull`). Threshold matching is case-insensitive.

> [!WARNING]
> These devices are for local development only. Do not enable development seeding
> or reuse development credentials in production or on a real ranch deployment.

## Collar Simulator

`scripts/simulate_collar.py` sends the telemetry JSON of the collar firmware
(`TelemetryPayload.cpp`) to the edge, with the same retry rules: the `event_id` stays the
same on every retry, a `200` or `201` confirms the reading, and a `400` or `409` is a final
rejection. Use it to test the collar, edge, and cloud path without hardware or Wokwi. It only
needs `requests`, which is already in `requirements.txt`.

Modes (`--mode`):

- `normal`: body temperature from 38.3 to 39.0 °C and heart rate from 55 to 75 bpm, inside the
  development lot.
- `fever`: body temperature from 40.0 to 40.6 °C, above the 39.5 °C maximum of the development
  rule, and heart rate from 55 to 75 bpm.
- `escape`: a position about 2 km outside the development lot, and heart rate from 55 to 75 bpm.
- `sensor-failure`: no `body_temperature` or `heart_rate`, and `invalid_reasons` reports both
  failed sensors.
- `tachycardia`: heart rate from 85 to 89 bpm, above the 84 bpm Warning maximum of the development
  rules but within their 90 bpm Critical maximum, so it raises a Warning.
- `tachycardia-critical`: heart rate from 100 to 120 bpm, above the 90 bpm Critical maximum.
- `methane-spike`: methane index from 70 to 80, above the 60 Warning maximum but within the 80 Critical
  maximum, so it raises a Warning, and heart rate from 55 to 75 bpm.
- `methane-critical`: methane index from 85 to 95, above the 80 Critical maximum, and heart rate from
  55 to 75 bpm.

Every mode except `methane-spike` and `methane-critical` sends a `methane_index` from 10 to 30. It is an
index from an uncalibrated MQ-2 sensor, not a concentration in ppm.

Run `python scripts/simulate_collar.py --help` for `--edge-url`, `--device-id`, `--count`,
`--interval`, and `--seed`.

The simulator reads the collar key from `DEVICE_API_KEY`, or from `DEVELOPMENT_DEVICE_API_KEY`
when that is not set, and never prints it. The default device is the development collar
`9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93`, so its key must be the one registered with seeding.

Store the key once as a user environment variable (replace the placeholder):

```powershell
[Environment]::SetEnvironmentVariable("DEVICE_API_KEY", "<collar api key>", "User")
```

Then load it into each new PowerShell session and run the simulator:

```powershell
$env:DEVICE_API_KEY = [Environment]::GetEnvironmentVariable('DEVICE_API_KEY','User')
.\.venv\Scripts\python scripts\simulate_collar.py --mode fever
```

bash: the prompt reads the key without echoing it, so it stays out of the command line and the
shell history.

```sh
read -rsp 'Collar API key: ' DEVICE_API_KEY && echo
export DEVICE_API_KEY
python scripts/simulate_collar.py --mode fever
```

Expected output for `--mode fever`:

```text
sim-9d4a5f3b-3f2a9c1e-000001 201 alerts=Temperature/Critical
```

The edge answers `201` with a `Temperature/Critical` alert when the collar has a synchronized
assignment and rules (see [Synchronization with the Cloud](#synchronization-with-the-cloud)).
Without an assignment, it answers `201` with `alerts=-`. The script exits with `0` when every
reading gets `200` or `201`, with `1` when a reading fails, and with `2` when no key is set.

## Local End-to-End Demo

This walk-through shows the whole path on one computer: collar, edge, ICHU backend, and web
application. Each step checks one segment, so a failure points to the segment that broke.

Before you start:

- The ICHU backend (`ichu-web-service`) runs in the Development environment on `http://localhost:5099`
  with its development seed, which creates the ranch, the collars, the gateway, and the monitoring rules.
- The web application (`ichu-web-app`) runs with `npm start`, and you are signed in as the demo
  manager described in the backend README.
- The development gateway key is listed in the backend README. Store it as the `EDGE_GATEWAY_KEY` user
  environment variable, as shown in [Synchronization with the Cloud](#synchronization-with-the-cloud).
- The `DEVICE_API_KEY` user environment variable holds the device key that the edge seeds and that the
  simulator sends. To use the Wokwi firmware too, give it the `kDeviceApiKey` value of the collar and panel
  secrets files, which is `development-device-key` in their example files.

### 1. Start the edge

In a first terminal, load the gateway key, enable seeding, and start the service:

```powershell
$env:APP_ENV = "development"
$env:SEED_DEVELOPMENT_DATA = "true"
$env:DEVELOPMENT_DEVICE_API_KEY = [Environment]::GetEnvironmentVariable('DEVICE_API_KEY','User')
$env:CLOUD_API_BASE_URL = "http://localhost:5099"
$env:EDGE_GATEWAY_KEY = [Environment]::GetEnvironmentVariable('EDGE_GATEWAY_KEY','User')
.\.venv\Scripts\python app.py
```

`curl http://127.0.0.1:5000/api/v1/status` answers `"status": "ok"` with `rulesRevision` `0`.

### 2. Download the rules and assignments

In a second terminal, with the same variables, run one cycle and then leave the synchronizer running:

```powershell
.\.venv\Scripts\flask --app app synchronize --once
.\.venv\Scripts\flask --app app synchronize
```

The status now shows a `rulesRevision` greater than `0`. Without this step the collars have no
assignment, so the edge stores their readings but raises no alerts.

### 3. Send a normal reading

In a third terminal, run `.\.venv\Scripts\python scripts\simulate_collar.py --mode normal`. The edge
answers `201` with `alerts=-`. Within one synchronizer cycle (15 s by default), the reading appears in the
animal's telemetry in the web application.

### 4. Raise an alert

Run the simulator with `--mode fever`. The edge answers `201` with `alerts=Temperature/Critical` at once,
before the cloud knows about the reading. After the next cycle, the alert is listed on
the web application's alert screen. `--mode escape` raises a `Geofence/Warning` alert in the same way.
The edge does not raise an alert of the same type and severity again for that collar within
`ALERT_DEDUPLICATION_MINUTES`, but a more severe one is raised at once.

### 5. Lose and recover the cloud

1. Stop the backend.
2. Send three readings with `--mode normal --count 3 --interval 2`. The edge still answers `201`, the
   synchronizer logs failed cycles, and `pendingReadings` in the status rises to `3`.
3. Start the backend again. Within the back-off wait, which is at most 5 minutes, the synchronizer sends the
   pending readings and `pendingReadings` returns to `0`.
4. In the web application, each of the three readings appears once. A retried batch is answered as
   `Duplicate`, so nothing is stored twice.

### 6. Use the real firmware

The Wokwi projects of the collar
([`ichu-cattle-band-embedded-app`](https://github.com/five-smart-farm-creators/ichu-cattle-band-embedded-app))
and the alert panel
([`ichu-alert-panel-embedded-app`](https://github.com/five-smart-farm-creators/ichu-alert-panel-embedded-app))
reach this edge at `http://host.wokwi.internal:5000` from Wokwi for VS Code. Repeat steps 3 and 4 with the
simulated collar. The panel turns from `NORMAL` to `URGENT` and sounds its buzzer when a Critical alert arrives.

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| A physical ESP32 cannot reach `localhost` | `localhost` is the ESP32 itself. Use the computer's LAN address, for example `http://192.168.1.20:5000`, and start the edge with `HOST=0.0.0.0`, only on a trusted local network. |
| The ESP32 connects to Wi-Fi but gets no answer | Allow Python through Windows Firewall for private networks, and make sure the network profile is private. |
| The ESP32 never joins the network | The ESP32 supports only 2.4 GHz Wi-Fi. |
| The ESP32 and the computer are on the university network but cannot see each other | Campus networks isolate clients. Use a phone hotspot. |
| Readings are accepted but raise no alerts | The collar has no assignment or the rules are not downloaded. Run step 2 and check `rulesRevision`. |
| A reading gets `400` | A value is outside the contract, for example a body temperature outside 30–45 °C. The error body names the field. |
| The synchronizer reports rejected gateway credentials | `EDGE_GATEWAY_KEY` does not match a gateway registered in the backend, or the variable was not loaded into this terminal. |
| The first cycle against Render times out | The free plan sleeps when idle and can take about a minute to wake up. The next cycle retries. |
| Alerts appear at the wrong time | Every component uses UTC. Check the clock of the computer and the NTP access of the devices. |

## API Contract

Device-facing payloads use `snake_case`. The status and synchronization responses
use `camelCase`, as the cloud contract does. Datetimes are ISO 8601 with a `Z`
suffix. Error bodies have the form `{"error": "<message>"}`. Device endpoints accept the key as `X-API-Key: <key>` or `Authorization: ApiKey <key>`; `X-API-Key` wins when both are sent.

### Status

`GET /api/v1/status` (no authentication)

`200 OK`

```json
{
  "status": "ok",
  "service": "ichu-edge-service",
  "rulesRevision": 0,
  "pendingReadings": 0,
  "pendingAlerts": 0
}
```

```sh
curl http://127.0.0.1:5000/api/v1/status
```

### Authenticate a device

`POST /api/v1/iam/authentications`

Checks that the device is registered, active, and presents its matching API key.

#### Required headers

- `Content-Type: application/json`
- `X-API-Key: <device api key>`

#### Request body

```json
{
  "device_id": "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93"
}
```

#### Responses

- `200 OK`: credentials are valid; body includes `device_id` and `"authenticated": true`
- `400 Bad Request`: invalid JSON shape or unexpected fields
- `401 Unauthorized`: missing or invalid API key, unknown or revoked device, or a
  `device_id` that is not a UUID
- `415 Unsupported Media Type`: request is not JSON

```sh
curl -X POST http://127.0.0.1:5000/api/v1/iam/authentications \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: ${DEVELOPMENT_DEVICE_API_KEY}" \
  --data-binary @- <<'JSON'
{
  "device_id": "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93"
}
JSON
```

### Submit a telemetry reading

`POST /api/v1/monitoring/telemetry-readings`

#### Required headers

- `Content-Type: application/json`
- `X-API-Key: <device api key>`

#### Request body

```json
{
  "device_id": "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93",
  "event_id": "collar-9d4a-000042",
  "recorded_at": "2026-11-07T10:00:00-05:00",
  "body_temperature": 38.5,
  "activity_index": 42.0,
  "heart_rate": 72.0,
  "methane_index": 18.5,
  "position": {
    "latitude": -16.5,
    "longitude": -68.1,
    "accuracy_meters": 4.0
  },
  "invalid_reasons": {
    "battery_level": "Battery sensor did not respond"
  }
}
```

#### Request fields

- `device_id` (`string`, required): canonical UUID of the device
- `event_id` (`string`, required, 1 to 128 characters): device-generated identity,
  reused unchanged when the same reading is retried
- `recorded_at` (`string`, optional): ISO 8601 observation time; when omitted, the
  service uses the current UTC time
- `body_temperature` (`number`, optional): Celsius, from 30.0 to 45.0
- `activity_index` (`number`, optional): from 0 to 100
- `battery_level` (`number`, optional): percentage, from 0 to 100
- `heart_rate` (`number`, optional): pulse in beats per minute, from 30 to 200
- `methane_index` (`number`, optional): relative index from 0 to 100 from an uncalibrated MQ-2
  sensor; it is not ppm
- `position` (`object`, optional): `latitude` from -90 to 90, `longitude` from -180
  to 180, and `accuracy_meters` (required) of zero or more
- `invalid_reasons` (`object`, optional): why a measurement could not be captured, keyed by
  `body_temperature`, `activity_index`, `battery_level`, `position`, `heart_rate`, or
  `methane_index`; each reason is text of 1 to 200 characters after trimming. A field cannot
  have both a value and a reason.

At least one measurement value or invalid reason is required.

#### Success response

`201 Created` for a new reading; `200 OK` for an identical retry, which returns the
original reading and no alerts.

```json
{
  "reading": {
    "reading_id": "a2c9b852-d5f2-458f-9225-e344e2a99056",
    "device_id": "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93",
    "event_id": "collar-9d4a-000042",
    "recorded_at": "2026-11-07T15:00:00Z",
    "body_temperature": 38.5,
    "activity_index": 42.0,
    "battery_level": null,
    "heart_rate": 72.0,
    "methane_index": 18.5,
    "position": {
      "latitude": -16.5,
      "longitude": -68.1,
      "accuracy_meters": 4.0
    },
    "invalid_reasons": {
      "battery_level": "Battery sensor did not respond"
    },
    "sync_status": "pending"
  },
  "alerts": []
}
```

#### Error responses

- `400 Bad Request`: invalid JSON or payload, no measurement value or invalid reason, a value out
  of range, a naive timestamp, a `position` without `accuracy_meters`, an `invalid_reasons` key
  that is not a measurement field, a blank or longer-than-200 reason, or a field that has both a
  value and a reason
- `401 Unauthorized`: missing `device_id` or `X-API-Key`, or an invalid device and key pair
- `409 Conflict`: the `event_id` was already used for different telemetry
- `415 Unsupported Media Type`: request is not JSON

```sh
curl -X POST http://127.0.0.1:5000/api/v1/monitoring/telemetry-readings \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: ${DEVELOPMENT_DEVICE_API_KEY}" \
  --data-binary @- <<'JSON'
{
  "device_id": "9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93",
  "event_id": "collar-9d4a-000042",
  "recorded_at": "2026-11-07T10:00:00-05:00",
  "body_temperature": 38.5
}
JSON
```

### Submit a water reading

`POST /api/v1/monitoring/water-readings`

The trough controller reports the water temperature, or the reason its probe could not capture one,
together with the heater state. Register the controller with `flask --app app register-device` first,
as for a collar.

#### Required headers

- `Content-Type: application/json`
- `X-API-Key: <device api key>` (or `Authorization: ApiKey <device api key>`)

#### Request body

```json
{
  "device_id": "6e0b3f5a-2c4d-4b8e-9f10-7a3c5d2e8b41",
  "event_id": "trough-6e0b-000042",
  "recorded_at": "2026-11-07T10:00:00-05:00",
  "water_temperature": 21.5,
  "heater_state": "On"
}
```

#### Request fields

- `device_id` (`string`, required): canonical UUID of the trough controller
- `event_id` (`string`, required, 1 to 128 characters): controller-generated identity, reused
  unchanged when the same reading is retried
- `recorded_at` (`string`, optional): ISO 8601 observation time; when omitted, the service uses the
  current UTC time
- `water_temperature` (`number`, optional): Celsius, from -55.0 to 125.0 (the DS18B20 range)
- `invalid_reason` (`string`, optional): why the probe could not capture a temperature, from 1 to
  200 characters after trimming
- `heater_state` (`string`, required): `Off` or `On`

A reading has exactly one of `water_temperature` and `invalid_reason`.

#### Success response

`201 Created` for a new reading; `200 OK` for an identical retry, which returns the original reading.

```json
{
  "reading": {
    "reading_id": "0d6a2f4e-8b1c-4e3a-9c7d-2f5b8a1e6c90",
    "device_id": "6e0b3f5a-2c4d-4b8e-9f10-7a3c5d2e8b41",
    "event_id": "trough-6e0b-000042",
    "recorded_at": "2026-11-07T15:00:00Z",
    "water_temperature": 21.5,
    "invalid_reason": null,
    "heater_state": "On",
    "sync_status": "pending"
  }
}
```

#### Error responses

- `400 Bad Request`: invalid JSON or payload, a temperature out of range, a blank or longer-than-200
  reason, both or neither of `water_temperature` and `invalid_reason`, an unknown `heater_state`, a
  naive timestamp, or an unknown field
- `401 Unauthorized`: missing `device_id` or `X-API-Key`, or an invalid device and key pair
- `409 Conflict`: the `event_id` was already used for a different water reading
- `415 Unsupported Media Type`: request is not JSON

```sh
curl -X POST http://127.0.0.1:5000/api/v1/monitoring/water-readings \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: ${DEVELOPMENT_DEVICE_API_KEY}" \
  --data-binary @- <<'JSON'
{
  "device_id": "6e0b3f5a-2c4d-4b8e-9f10-7a3c5d2e8b41",
  "event_id": "trough-6e0b-000042",
  "recorded_at": "2026-11-07T10:00:00-05:00",
  "water_temperature": 21.5,
  "heater_state": "On"
}
JSON
```

### List recent alerts

`GET /api/v1/monitoring/alerts?device_id=<uuid>&limit=20`

Returns the newest alerts of the gateway, newest first. The caller identifies itself with its
`device_id` and presents that device's API key, for example the display panel. The listing is
not filtered by device; `device_id` only authenticates the caller.

#### Required headers

- `X-API-Key: <device api key>`

#### Query parameters

- `device_id` (`string`, required): canonical UUID of the calling device
- `limit` (`integer`, optional, default `20`): from 1 to 100

#### Responses

- `200 OK`: body holds `alerts`, each with `alert_id`, `device_id`, `type`
  (`Temperature`, `Activity`, `HeartRate`, `Methane`, or `Geofence`), `severity` (`Informative`,
  `Warning`, or `Critical`), `reading_ids`, `configuration_revision`, `raised_at`, the threshold or
  geofence fields, and `sync_status`
- `400 Bad Request`: `limit` is not an integer from 1 to 100
- `401 Unauthorized`: missing `device_id` or `X-API-Key`, or a device and key pair that does not match

```sh
curl "http://127.0.0.1:5000/api/v1/monitoring/alerts?device_id=bf6c7b5d-5c8a-4ba6-8fcc-6a7b8c9daeb5&limit=5" \
  -H "X-API-Key: ${DEVELOPMENT_DEVICE_API_KEY}"
```

### Synchronize with the cloud

`POST /api/v1/synchronizations`

This is an operator action on the local network. It carries no device credentials. The service
refreshes the cached rules when the cloud has a newer revision, replaces the collar assignments with
the cloud's list, pushes pending readings and alerts in one batch, and then sends each pending water
reading in its own request. The periodic synchronizer runs the same cycle on a timer; see
[Run the synchronizer](#run-the-synchronizer).

#### Responses

- `200 OK`: body holds `rulesUpdated`, `rulesRevision`, `sentReadings`, `sentAlerts`,
  `sentWaterReadings`, `synced`, `rejected`, `deferred` (conflicting entries that stay pending for
  another attempt), and `assignments` (collar assignments received from the cloud)
- `502 Bad Gateway`: the ICHU cloud API rejected the edge gateway credentials; pending records
  are kept
- `503 Service Unavailable`: synchronization is not configured
  (`"Cloud synchronization is not configured"`), or the cloud API cannot be reached (pending
  records are kept)

```sh
curl -X POST http://127.0.0.1:5000/api/v1/synchronizations
```

## Synchronization with the Cloud

Synchronization is disabled in the development profile. To synchronize with an ICHU backend, set
`CLOUD_API_BASE_URL` to the backend address and set the gateway key as a user environment variable.

| Backend | `CLOUD_API_BASE_URL` |
|---|---|
| Local ICHU backend | `http://localhost:5099` |
| Deployed ICHU backend | `https://ichu-web-service.onrender.com` |

The deployed backend runs on Render's free plan, so its first request after an idle period can take
about a minute. A synchronization that times out keeps its records pending, and the next one retries them.

Windows PowerShell:

```powershell
$env:CLOUD_API_BASE_URL = "http://localhost:5099"
[Environment]::SetEnvironmentVariable("EDGE_GATEWAY_KEY", "<gatewayId>.<secret>", "User")
```

bash:

```sh
export CLOUD_API_BASE_URL=http://localhost:5099
export EDGE_GATEWAY_KEY='<gatewayId>.<secret>'
```

The PowerShell user variable is available in new terminals; the bash `export` lasts for the current
shell only.

A gateway key has the form `{gatewayId}.{secret}`. The backend returns it once, when the gateway is
registered with `POST /api/v1/ranches/{ranchId}/edge-gateways`, and stores only a hash of the secret.
The service reads the gateway id from the key, so no separate gateway id is configured. The key of the
gateway seeded in the backend's development data is for local development only and must never be used
on a real deployment.

- **Rules**: the gateway requests `GET /api/v1/edge-gateways/{gatewayId}/monitoring-rules` with the
  `afterRevision` of its cached rules. A `304 Not Modified` answer keeps the cache; a `200 OK`
  answer replaces thresholds, geofences, and revision.
- **Assignments**: the gateway requests `GET /api/v1/edge-gateways/{gatewayId}/device-assignments`
  with the `X-Gateway-Key` header, after the rules and before the batches. The answer replaces the
  local assignments: each collar gets its lot and life stage, and a collar that the cloud no longer
  lists loses its assignment. A collar without an assignment is stored but not evaluated.
- **Batches**: pending readings and alerts are sent to `POST /api/v1/telemetry/batch` with the
  `X-Gateway-Key` header. The cloud's per-entry status decides the local status: `Accepted` and
  `Duplicate` mark the entry `synced`; `Rejected` marks it `rejected` with the cloud's reason.
  Entries missing from the answer stay `pending`.
- **Conflicts**: a `Conflict` keeps the entry `pending` and counts it as `deferred`, because the
  cloud also reports a transient race as a conflict. After 5 conflicting answers the entry is
  `rejected` with the cloud's reason.
- **Refused batches**: a `400` or `422` answer refuses a whole batch. The service splits it in
  halves and sends each half, readings before alerts, until the invalid entry is alone. That entry
  stays `pending` as `deferred` and, after 5 refusals, is `rejected` with `Refused by the ICHU cloud
  API as invalid`; the other entries follow their own answers.
- **Water readings**: each pending water reading is sent alone to
  `POST /api/v1/water-controllers/{controllerId}/readings` with the `X-Gateway-Key` header, where
  `controllerId` is the device id of the trough controller. A failed probe is sent as
  `temperature: 0` with `isValid: false`, so the web and mobile apps never show it as 0 °C.
  `201 Created` and `200 OK` mark the reading `synced`. `400`, `403`, `404`, and `409` reject that
  reading with the problem `title` from the cloud, otherwise its `type`, otherwise the HTTP status; a
  `403` means the controller is not assigned to a trough of this gateway's ranch. An outage (`5xx` or
  no answer) keeps the reading `pending` without counting an attempt, like telemetry, and leaves
  the remaining water readings for the next cycle.
- **Credentials**: an HTTP `401` or `403` from the cloud is reported as rejected gateway
  credentials (`502` from the synchronization endpoint). A `403` for a water reading rejects only
  that reading. Records stay `pending`.
- **Store and forward**: when the cloud cannot be reached, nothing is marked and no record is lost.
  The next synchronization sends the same records again. The exception is a water reading that an
  outage interrupts, which counts an attempt as described above.

### Register a collar

The gateway authenticates only the collars it has registered, so each collar that the cloud assigns
must be registered here once, with the API key set in that collar's firmware. The key is read from the `DEVICE_API_KEY`
process environment variable and is never printed.

Windows PowerShell:

```powershell
$env:DEVICE_API_KEY = "<collar api key>"
.\.venv\Scripts\flask --app app register-device 9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93
Remove-Item Env:DEVICE_API_KEY
```

bash:

```sh
export DEVICE_API_KEY='<collar api key>'
flask --app app register-device 9d4a5f3b-3a6e-4f84-8daa-4e5f6a7b8c93
unset DEVICE_API_KEY
```

The command prints `Device <deviceId> registered`, or `Device <deviceId> already registered` when the
collar is known and changes nothing. An identifier that is not a UUID is rejected.

### Run the synchronizer

The periodic synchronizer is a separate process, so the web server and the synchronizer can be
stopped and restarted on their own. Run it in a second terminal, with the same configuration.

Windows PowerShell:

```powershell
.\.venv\Scripts\flask --app app synchronize
.\.venv\Scripts\flask --app app synchronize --interval 30
.\.venv\Scripts\flask --app app synchronize --once
```

bash:

```sh
flask --app app synchronize
flask --app app synchronize --interval 30
flask --app app synchronize --once
```

`--interval` sets the seconds between cycles, from 5 to 3600; it defaults to `SYNC_INTERVAL_SECONDS`.
Each cycle logs its outcome. After a failed cycle the wait doubles with every consecutive failure, up
to 5 minutes, so a cloud that is down or waking up is not hammered. A full batch that settled records starts the next cycle
at once. `--once` runs a single cycle and exits with status 1 when synchronization is not configured or
the cloud cannot be reached. Ctrl+C stops the synchronizer with status 0.

## Operational Notes

- **Credential management**: development keys are for local use only. Real devices
  need a secure provisioning flow. IAM stores salted verifiers, not the API keys, and
  supports rotation and revocation through application services.
- **Persistence**: SQLite suits a single gateway. It is not designed for high-write
  concurrency or several writer processes.
- **Clock**: the gateway evaluates deduplication with its own UTC clock. Keep the
  gateway time synchronized.
- **Geofences**: distances use a local planar approximation around the reading. It is
  accurate at lot scale; polygons that cross the antimeridian are not supported.
- **Alert listing**: the listing is authenticated per device; it returns the alerts of every
  device on the gateway.
- **Observability**: the service logs alert creation and synchronization outcomes.
  Add structured logging and a process supervisor before production use.
- **Synchronizer process**: the web server does not start `flask --app app synchronize`. Run it under
  a process supervisor next to the service.
- **Schema changes**: tables are created when missing. Use a versioned migration
  workflow and back up the SQLite database before changing a deployed schema.

## Documentation

Additional documentation is available in [`docs/`](docs):

- [`docs/user-stories.md`](docs/user-stories.md): technical stories and acceptance
  criteria for the collar, gateway, and cloud integration
- [`docs/class-diagram.puml`](docs/class-diagram.puml): PlantUML diagram of the
  bounded contexts, layers, and relationships
- [`docs/adrs.md`](docs/adrs.md): architecture decisions and their consequences
- [`docs/quantum-benchmark.md`](docs/quantum-benchmark.md): quantum versus classical
  benchmark tables generated by `scripts/run_quantum_benchmark.py`
- [`docs/quantum-scalability.md`](docs/quantum-scalability.md): how the dispatch solvers and the
  quantum kernel scale, generated by `scripts/run_scalability_benchmark.py`
- [`docs/quantum-hardware.md`](docs/quantum-hardware.md): kernel, QAOA and VQE results measured on
  the IBM QPU `ibm_kingston`, generated by `scripts/run_ibm_hardware.py`
- [`docs/quantum-hardware-repeat.md`](docs/quantum-hardware-repeat.md): second run with error bars, the
  kernel decay per gate and the raw evidence of every job
- [`docs/que-es-y-para-que-sirve.md`](docs/que-es-y-para-que-sirve.md): plain-language overview in
  Spanish of what the project is, what it is useful for today and what it will be useful for
- [`notebooks/quantum_math_walkthrough.ipynb`](notebooks/quantum_math_walkthrough.ipynb):
  the mathematics behind each quantum module, with executed outputs

Project history is tracked in [`CHANGELOG.md`](CHANGELOG.md) using the Keep a
Changelog format.

Environment configuration defaults:

- [`.env.development`](.env.development): local development defaults without secrets
- [`.env.production`](.env.production): production defaults without secrets; provide
  real secrets externally

## Quantum Computing & Wokwi Hybrid Extension

This fork (`ichu-quantum-edge`) extends the original ICHU Edge Service (SmartFarm) with a dedicated **`quantum` bounded context** built with **Qiskit** and **NumPy**, while preserving 100% compatibility with the Wokwi ESP32-S3 Cattle Band collar and ESP32 Alert Panel firmwares.

![From the Wokwi collar to the alert panel, through the edge and its quantum context](docs/img/architecture.png)

![A collar reading crosses 40 °C and the edge raises a critical temperature alert](docs/img/edge-alerts-demo.png)

*Stills from the project's promotional video; the second one is an animated recreation of the live
Wokwi demo.*

### Implemented Quantum Modules (`quantum/`)

| Module | Technique | Purpose in ICHU |
|---|---|---|
| [`quantum/domain/linear_algebra.py`](quantum/domain/linear_algebra.py) | NumPy statevector simulator, unitary/Hermitian checks, `np.kron`, `np.linalg.eigh` | Verifies multi-qubit Hilbert space math and exact ground-state eigenvalues from scratch |
| [`quantum/domain/qml_estrus.py`](quantum/domain/qml_estrus.py) | **QML** (`QSVC` + `FidelityQuantumKernel` + `ZZFeatureMap`) vs `SVC` & `RandomForest` | Classifies 4 collar sensors (`body_temperature`, `activity_index`, `heart_rate`, `methane_index`) into `normal`, `possible_estrus` (US-18), or `critical_anomaly` |
| [`quantum/domain/vqe_health.py`](quantum/domain/vqe_health.py) | **VQE** (`StatevectorEstimator` + `RealAmplitudes` + `COBYLA`) vs `NumPyMinimumEigensolver` | Evaluates a 2-qubit Hermitian stress-coupling Ising Hamiltonian and computes a physiological stress score |
| [`quantum/domain/qaoa_routing.py`](quantum/domain/qaoa_routing.py) | **QAOA** (`MinimumEigenOptimizer`) over QUBO (`QuadraticProgram`) | Prioritizes `k` high-risk collars and orders an inspection route using Haversine GPS (`NEO-6M`) distances |
| [`quantum/domain/annealing_comparison.py`](quantum/domain/annealing_comparison.py) | **Simulated Annealing** over the exact QUBO | Benchmarks QAOA and exact solver against thermal/simulated annealing |
| [`quantum/domain/ocean_annealing.py`](quantum/domain/ocean_annealing.py) | **D-Wave Ocean**: dimod `BinaryQuadraticModel`, `SimulatedAnnealingSampler` and `PathIntegralAnnealingSampler` (simulated quantum annealing) | Solves the same dispatch QUBO in the format D-Wave hardware consumes, with a tight constraint penalty |
| [`quantum/domain/noise.py`](quantum/domain/noise.py) | **Noise and error mitigation**: `qiskit-aer` depolarizing and readout noise model, Aer `EstimatorV2`/`SamplerV2`, zero-noise extrapolation by global gate folding | Measures how hardware-like noise degrades VQE and QAOA, and how much ZNE recovers |
| [`quantum/domain/scalability.py`](quantum/domain/scalability.py) | **Scaling study**: NumPy-built dispatch QUBO up to 1000 collars, Ocean tabu / SA / path-integral samplers, greedy local search, exact HiGHS MILP; ZZ kernel concentration from 2 to 16 qubits | Tests where, if anywhere, the quantum approaches could pay off on a large ranch |
| [`quantum/domain/hardware.py`](quantum/domain/hardware.py) | **Real hardware**: kernel fidelity circuits, a QAOA dispatch circuit and a VQE energy with gate folding, run through `qiskit-ibm-runtime` | Measures the same modules on an IBM QPU instead of a simulator |

### Quantum HTTP Endpoints

- `POST /api/v1/quantum/analyze-reading` — Run live QML + VQE evaluation on one collar sensor payload.
- `GET /api/v1/quantum/health-analysis?device_id=<uuid>&limit=10` — Analyze the latest stored readings in SQLite.
- `GET /api/v1/quantum/dispatch-plan?k=2&include_demo_herd=true` — Run QAOA, simulated annealing and the D-Wave Ocean samplers against the exact optimum for herd dispatch.
- `GET /api/v1/quantum/noise-analysis?two_qubit_error=0.01` — Run VQE (with zero-noise extrapolation) and QAOA under a hardware-like noise model.
- `GET /api/v1/quantum/benchmark` — Return a unified Quantum vs Classical benchmark summary.

### Live Wokwi Demo with Quantum Alerts

Set `QUANTUM_ALERTS_ENABLED=true` so incoming Wokwi collar readings (`POST /api/v1/monitoring/telemetry-readings`) also trigger QML estrus/anomaly alerts (`GET /api/v1/monitoring/alerts`) on the Wokwi Alert Panel even without cloud rules:

```powershell
$env:APP_ENV = "development"
$env:SEED_DEVELOPMENT_DATA = "true"
$env:DEVELOPMENT_DEVICE_API_KEY = "development-device-key"
$env:QUANTUM_ALERTS_ENABLED = "true"
.\.venv\Scripts\python app.py
```

In a second terminal, test without hardware using the collar simulator (including the new `--mode estrus` mode):

```powershell
$env:DEVICE_API_KEY = "development-device-key"
.\.venv\Scripts\python scripts\simulate_collar.py --mode estrus
```

Or connect your Wokwi for VS Code collar and alert panel to `http://host.wokwi.internal:5000`.

### Guided Demo for a Recording

Two scripts prepare a repeatable demo with the existing Wokwi firmware, which does not need to be
rebuilt:

1. [`scripts/start_quantum_demo.ps1`](scripts/start_quantum_demo.ps1) starts the edge with its own
   database (`var/quantum-demo.db`) and quantum alerts on, registers the devices listed in a
   private tab-separated file (`device_id`, `api_key`, `label`), optionally opens an ngrok tunnel
   for firmware built against a public URL, and warms up the quantum classifier.
2. [`scripts/demo_quantum_tour.py`](scripts/demo_quantum_tour.py) walks through eight scenes in the
   terminal: a simulated collar sends normal, estrus and fever readings, the alerts the Wokwi panel
   polls are listed, and the QML, VQE, dispatch and noise endpoints are shown. `--pause` waits for
   Enter between scenes; the readings are seeded, so every run shows the same values.

```powershell
.\scripts\start_quantum_demo.ps1 -DevicesFile C:\path\to\demo-devices.local.tsv -ResetDatabase
$env:DEVICE_API_KEY = "<key of the simulated collar>"
.\.venv\Scripts\python scripts\demo_quantum_tour.py --pause
```

Keep the devices file outside the repository: it holds device keys. With the current 0.55
confidence threshold, about 80% of simulated estrus readings raise an alert and about 7% of normal
readings raise a false one.

### Math Walkthrough Notebook

[`notebooks/quantum_math_walkthrough.ipynb`](notebooks/quantum_math_walkthrough.ipynb) explains the
mathematics of each module and checks it with the project's code: unitary and Hermitian operators,
tensor products and a Bell state; how collar sensors become an Ising Hamiltonian solved with VQE;
the ZZ feature map kernel; the dispatch QUBO and why a tight constraint penalty matters; and
depolarizing noise with zero-noise extrapolation. It is committed with its outputs, so GitHub shows
the results and figures without running it.

```powershell
.\.venv\Scripts\pip install -r requirements-notebook.txt
.\.venv\Scripts\python -m unittest tests.test_notebook
```

The test executes the whole notebook (about 10 seconds) and is skipped when the notebook tooling is
not installed.

### Benchmark Results: Quantum vs Classical

Seeded runs of [`scripts/run_quantum_benchmark.py`](scripts/run_quantum_benchmark.py) on a noiseless
statevector simulator. The full report, with every scenario and the environment, is in
[`docs/quantum-benchmark.md`](docs/quantum-benchmark.md).

| Task | Quantum method | Classical baseline | Result |
|---|---|---|---|
| Estrus and anomaly classification (3 classes, 90 train / 30 test, 5 seeds) | QSVC, ZZ feature map, 4 qubits: **0.900 ± 0.067** accuracy, ~11 s fit | SVC (RBF): **0.993 ± 0.015**, ~1 ms fit; Random Forest: **0.980 ± 0.018** | Classical models win in accuracy and cost |
| Same task, 45 train / 15 test | QSVC: **0.800 ± 0.082** | SVC (RBF): **1.000 ± 0.000**; Random Forest: **0.960 ± 0.060** | QSVC improves with more data but stays behind |
| Collar stress Hamiltonian (2 qubits, 5 clinical scenarios) | VQE, `RealAmplitudes` (reps=2), COBYLA | Exact diagonalization (`np.linalg.eigh`) | Error below 1e-6 in 4 of 5 scenarios; 4.6e-2 in the tachycardia case (local minimum) |
| Alert dispatch QUBO, choose 2 of 4, 6 or 8 collars (3 random herds each) | QAOA (p=1, COBYLA) | Simulated annealing and the exact optimum | Both reach the optimum in 9 of 9 runs; QAOA takes 0.7 s to 13 s, annealing about 0.01 s |
| Same QUBO with 12, 20 and 30 collars (3 random herds each) | D-Wave Ocean path-integral (simulated quantum) annealing | D-Wave Ocean simulated annealing | With Qiskit's automatic penalty both miss the optimum in most runs; with a tight penalty both find it in 9 of 9 runs |
| VQE under depolarizing and readout noise (two-qubit error 0.1% to 5%) | Zero-noise extrapolation (gate folding 1x, 3x, 5x) | Unmitigated noisy VQE | ZNE cuts the energy error by 58% to 85%; at 1% error, from 0.067 to 0.014 |
| QAOA dispatch under the same noise (4 and 6 collars) | Probability that one shot returns the optimum | Random guess (1/2^n) | Without noise 2.0x (4 collars) and 1.5x (6 collars) a random guess; at 1% error with 6 collars, equal to a random guess |

What these results mean:

- **No quantum advantage here, as expected.** The problems fit in 2 to 8 qubits and the data is
  synthetic and easy to separate, so classical methods solve them exactly and faster.
  The goal of this project is to integrate and validate the hybrid pipeline end to end, not to claim
  a speed-up.
- **QSVC needs more data and a better feature map.** Its accuracy rises from 0.80 to 0.90 when the
  training set doubles, while the kernel cost grows quadratically with the number of samples.
- **VQE is only as good as its optimizer.** One scenario stops in a local minimum; more ansatz layers,
  several initial points or a different optimizer would close the gap.
- **QAOA scales poorly on a simulator.** Its runtime grows with 2^n, while annealing stays flat. At
  this size, sampling the final state already finds the optimum, so the comparison says little about
  QAOA on larger herds.
- **For annealing, the QUBO formulation matters more than the sampler.** Qiskit's automatic penalty
  for the capacity constraint grows with the herd (16 to 70), and that wall between valid selections
  keeps both samplers from swapping collars. A tight penalty (1.3) lets both reach the optimum with
  30 collars, and classical simulated annealing does it about 35 times faster than the path-integral
  simulation. The samplers' default temperature schedule also ended too hot for this problem, so
  `annealing_beta_range` derives it from the model.
- **Ready for a D-Wave QPU.** `solve_dispatch_with_ocean` accepts any dimod sampler, so the same model
  can be sent to `EmbeddingComposite(DWaveSampler())` from `dwave-system` with a Leap account. That
  path has not been run here.
- **Error mitigation works where the circuit is shallow.** The VQE circuit has 2 CX gates, so
  zero-noise extrapolation recovers most of the noise-free energy up to 2% two-qubit error. Its gain
  shrinks at 5%, where the linear fit no longer describes the decay.
- **QAOA at p=1 barely concentrates on the answer.** Without noise, one shot returns the optimal
  dispatch only 2.0x (4 collars) and 1.5x (6 collars) as often as a random guess. With 30 CX gates
  and 1% error the advantage is gone. `MinimumEigenOptimizer` still reports the optimum because it
  keeps the best of 4096 shots, which on 6 qubits is close to trying every answer.
- **Reproducibility needs explicit seeds.** `qiskit-algorithms` draws the optimizer's initial point
  from a global generator, so the noisy runs pass an explicit initial point and transpiler seed.
- **Next steps:** run on a real QPU (IBM Quantum or D-Wave Leap), deepen QAOA (p>1, warm starts),
  and test with real collar data.

Regenerate the tables with:

```powershell
.\.venv\Scripts\python scripts\run_quantum_benchmark.py --output docs\quantum-benchmark.md
```

### Scalability: from 25 to 1000 collars

The small benchmarks above say nothing about a large ranch, so
[`scripts/run_scalability_benchmark.py`](scripts/run_scalability_benchmark.py) grows the dispatch
problem to 1000 collars (visiting 10% of them) and the quantum kernel to 16 qubits. The full tables
are in [`docs/quantum-scalability.md`](docs/quantum-scalability.md). Gaps are to the best answer any
solver found, averaged over 3 random herds.

| Solver (1000 collars, 100 visits) | Gap, distance weight 0.25 | Gap, distance weight 1.0 | Time |
|---|---|---|---|
| Top risk (ignores distance) | 0.2 % | 4.1 % | < 0.01 s |
| Greedy + local search (swaps) | 0.0 % | 0.0 % | 0.01 to 0.06 s |
| Ocean tabu search (classical) | 0.0 % | 0.0 % | 1.2 s |
| Ocean simulated annealing | 8.1 % | 21.1 % | 3 to 4 s |
| Exact MILP (HiGHS, 30 s limit) | 46.1 % | 56.3 % | 30 s, no proof |

![Gap to the best answer by herd size for each dispatch solver](docs/img/dispatch-scaling.png)

![Variance of the kernel entries by number of qubits](docs/img/kernel-concentration.png)

What the scaling study shows:

- **The dispatch problem gets hard, but a classical heuristic still solves it.** The exact MILP
  proves the optimum up to 200 collars when risk dominates and up to 100 when distance matters; past
  that it runs out of time with a weak bound. Swap-based local search and Ocean's tabu search reach
  the same answers in milliseconds to a second at every size.
- **Annealing a penalty-encoded constraint degrades with size.** Simulated annealing falls from 1.6%
  to 8.1% behind the best answer (5.2% to 21.1% when distance matters), and the path-integral
  simulation of quantum annealing does worse and runs much slower. Swapping one collar for another
  takes two single-bit flips through an infeasible state that pays the capacity penalty, so
  single-flip dynamics freeze. A QPU anneals with the same local dynamics, so this formulation would
  likely hit the same wall. A constraint-aware solver such as D-Wave's hybrid CQM solver, which keeps
  the capacity as a real constraint, is the fair quantum next step.
- **A dense 1000-variable model does not fit a QPU directly.** Every pair of collars interacts, so
  the QUBO is a complete graph; a quantum annealer would need long chains of physical qubits or a
  hybrid solver. `--leap` adds a Leap hybrid column for anyone with an account; it has not been run
  here.
- **The quantum kernel concentrates exponentially.** With features in [0, π], the variance of the
  off-diagonal ZZ kernel entries falls from 5e-2 at 2 qubits to 1e-7 at 16. Telling two readings
  apart on hardware would then take about 8000 shots per kernel entry, and the kernel has one entry
  per pair of training readings. Shrinking the feature bandwidth to 0.1 cuts that to about 1200
  shots, but the trend stays exponential, while the classical RBF kernel barely concentrates. More
  sensors per collar make the QSVC harder to train, not easier.
- **Bottom line:** at ranch scale classical solvers win on both problems. The useful outcome is
  knowing why: the constraint encoding of the QUBO and the concentration of the kernel are the two
  things to fix before a quantum version is worth running on hardware.

Regenerate the scaling tables (about 12 minutes) with:

```powershell
.\.venv\Scripts\python scripts\run_scalability_benchmark.py --output docs\quantum-scalability.md
```

and redraw the figures in `docs/img` from the reports with
`.\.venv\Scripts\python scripts\make_doc_figures.py`.

### Running on IBM Quantum hardware

[`scripts/run_ibm_hardware.py`](scripts/run_ibm_hardware.py) sends three small experiments from
[`quantum/domain/hardware.py`](quantum/domain/hardware.py) to a real IBM QPU, about one to two
minutes of QPU time on the free Open Plan:

- **Kernel fidelity** of the QSVC's ZZ feature map for 2, 4 and 8 qubits, on pairs of close and
  independent readings, measured as P(all zeros) after U(x) U(y)^†.
- **QAOA dispatch** for 4 collars: how often the device samples the optimal dispatch.
- **VQE energy** of the fever scenario, raw, with this project's zero-noise extrapolation (gate
  folding 1x, 3x, 5x with barriers so the transpiler keeps the folds) and with IBM's built-in ZNE.

Each run also simulates the same circuits with the device's calibrated noise, so the report shows
noiseless, simulated-noise and hardware values side by side.

```powershell
.\.venv\Scripts\python -m pip install -r requirements-hardware.txt
.\.venv\Scripts\python scripts\save_ibm_account.py
.\.venv\Scripts\python scripts\run_ibm_hardware.py --fake
.\.venv\Scripts\python scripts\run_ibm_hardware.py
```

`save_ibm_account.py` reads the API key from a hidden prompt and stores it in `~/.qiskit`, outside
the repository. `--fake` rehearses everything locally on a fake 156-qubit device (`fake_fez`) for
free. A real run prints the circuits and asks before it submits anything. All jobs are queued at
once and their ids saved to `var/ibm-jobs-*.json`, so a long queue can be left running: `--no-wait`
exits after queueing, and `--collect var\ibm-jobs-<id>.json` writes the report later without
spending QPU time again. The report goes to `docs/quantum-hardware.md`, and the raw counts to
`var/`.

#### Results on `ibm_kingston`

The experiments ran on `ibm_kingston`, a 156-qubit IBM Heron processor, on 2026-12-10, using
16 seconds of QPU time for the kernel and QAOA job. The full tables, with job ids, are in
[`docs/quantum-hardware.md`](docs/quantum-hardware.md).

![Kernel values: exact, simulated with the device's noise and measured on ibm_kingston](docs/img/hardware-kernel.png)

| Experiment | Noiseless | Device-noise simulation | `ibm_kingston` |
|---|---|---|---|
| Kernel, 2 qubits, close readings | 0.978 | 0.964 | 0.935 |
| Kernel, 4 qubits, close readings | 0.869 | 0.797 | 0.782 |
| Kernel, 8 qubits, close readings | 0.372 | 0.234 | 0.203 |
| QAOA, P(optimal dispatch) (random guess 0.062) | 0.135 | 0.125 | 0.122 |
| QAOA, P(2 collars chosen) (random guess 0.375) | 0.724 | 0.700 | 0.700 |

| VQE energy, fever scenario (exact −2.9176) | Energy | Error |
|---|---|---|
| Raw measurement | −2.8497 | 0.068 |
| This project's ZNE (folds 1x, 3x, 5x) | −2.8687 | 0.049 |
| IBM built-in ZNE (same factors, linear) | −2.8420 | 0.076 |

What the hardware run shows:

- **The simulator with the device's calibrated noise matched this run, but not the next one.** On
  2026-12-10 every kernel value sat within about 0.03 of the noisy simulation. On 2026-12-28 the gap
  reached 0.164. A device noise model helps to plan an experiment, but it does not replace measuring.
- **The kernel decays exponentially with the number of two-qubit gates.** The rate went from 0.33% to
  0.53% per gate between both dates. See
  [`docs/quantum-hardware-repeat.md`](docs/quantum-hardware-repeat.md) for the fit, the error bars
  and the raw evidence.
- **Circuit depth decides whether the kernel survives.** At 2 and 4 qubits the kernel keeps its
  shape. At 8 qubits routing on the heavy-hex lattice turns the circuit into 177 two-qubit gates,
  and the kernel of close readings falls from 0.37 to 0.20, about halfway to the uniform floor.
  Together with the concentration seen in the scaling study, this is why the QSVC is not ready for
  hardware at more than a handful of features.
- **QAOA keeps most of its advantage.** Its 18 two-qubit gates cost little: the device samples the
  optimal dispatch 12.2% of the time, close to the noiseless 13.5% and about twice a random guess.
  With p=1 that advantage is small in absolute terms, so the optimum still has to be confirmed
  classically.
- **Zero-noise extrapolation helped here, but only modestly.** Gate folding with linear
  extrapolation cut the VQE error from 0.068 to 0.049. IBM's built-in ZNE did not improve on the
  raw value in this run; with a precision of 0.01 per point and the extrapolation amplifying that
  noise, a single run cannot separate the two methods, so this is an observation, not a ranking.
  In the second run, gate folding lowered the error again in its three repetitions.

## License

This project is proprietary. See [`LICENSE.md`](LICENSE.md) for details.
Base edge gateway architecture derived from SmartFarm's `ichu-edge-service`.
