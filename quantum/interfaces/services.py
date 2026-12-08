"""Flask Blueprint exposing QML, VQE, QAOA, noise, and Quantum vs Classical benchmark endpoints."""

from flask import Blueprint, current_app, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from quantum.domain.vqe_health import CollarSensorSample

quantum_api = Blueprint("quantum_api", __name__)


class QuantumSampleRequest(BaseModel):
    """Telemetry sensor payload compatible with ICHU Cattle Band measurements."""

    model_config = ConfigDict(extra="ignore")

    body_temperature: float | None = Field(None, ge=30.0, le=45.0)
    activity_index: float | None = Field(None, ge=0.0, le=100.0)
    heart_rate: float | None = Field(None, ge=30.0, le=200.0)
    methane_index: float | None = Field(None, ge=0.0, le=100.0)


@quantum_api.route("/api/v1/quantum/analyze-reading", methods=["POST"])
def analyze_reading():
    """Classify one collar sample with QML and evaluate its VQE stress Hamiltonian."""
    if not request.is_json:
        return jsonify({"error": "Content-Type must be application/json"}), 415

    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "Invalid JSON request body"}), 400

    try:
        parsed = QuantumSampleRequest.model_validate(payload)
    except ValidationError:
        return jsonify({"error": "Invalid collar sensor measurements"}), 400

    if (
        parsed.body_temperature is None
        and parsed.activity_index is None
        and parsed.heart_rate is None
        and parsed.methane_index is None
    ):
        return jsonify({"error": "At least one sensor measurement is required"}), 400

    sample = CollarSensorSample.from_optional(
        body_temperature=parsed.body_temperature,
        activity_index=parsed.activity_index,
        heart_rate=parsed.heart_rate,
        methane_index=parsed.methane_index,
    )
    analysis = current_app.extensions["quantum_analytics_service"].analyze_sample(sample)
    return jsonify(analysis), 200


@quantum_api.route("/api/v1/quantum/health-analysis", methods=["GET"])
def health_analysis():
    """Run QML and VQE analysis over the latest stored telemetry readings."""
    device_id = request.args.get("device_id")
    try:
        limit = int(request.args.get("limit", 10))
    except ValueError:
        limit = 0
    if not 1 <= limit <= 50:
        return jsonify({"error": "limit must be an integer between 1 and 50"}), 400

    result = current_app.extensions["quantum_analytics_service"].analyze_latest_readings(
        device_id=device_id, limit=limit
    )
    return jsonify(result), 200


@quantum_api.route("/api/v1/quantum/dispatch-plan", methods=["GET"])
def dispatch_plan():
    """Compute an optimal collar inspection plan via QAOA and Simulated Annealing."""
    try:
        select_count = int(request.args.get("k", 2))
    except ValueError:
        select_count = 0
    if not 1 <= select_count <= 6:
        return jsonify({"error": "k must be an integer between 1 and 6"}), 400

    include_demo = request.args.get("include_demo_herd", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    try:
        plan = current_app.extensions["quantum_analytics_service"].optimize_dispatch(
            select_count=select_count, include_demo_herd=include_demo
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(plan), 200


@quantum_api.route("/api/v1/quantum/noise-analysis", methods=["GET"])
def noise_analysis():
    """Compare noiseless and noisy VQE and QAOA for one two-qubit gate error rate."""
    try:
        two_qubit_error = float(request.args.get("two_qubit_error", 0.01))
    except ValueError:
        two_qubit_error = -1.0
    if not 0.0 <= two_qubit_error <= 0.1:
        return jsonify({"error": "two_qubit_error must be a number between 0 and 0.1"}), 400

    report = current_app.extensions["quantum_analytics_service"].analyze_noise(two_qubit_error)
    return jsonify(report), 200


@quantum_api.route("/api/v1/quantum/benchmark", methods=["GET"])
def benchmark():
    """Return a full Quantum vs Classical benchmark across QML, VQE, QAOA, and Annealing."""
    report = current_app.extensions["quantum_analytics_service"].run_full_benchmark()
    return jsonify(report), 200
