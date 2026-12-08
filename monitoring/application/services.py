"""Application services for the Monitoring bounded context."""

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable, Protocol

from monitoring.application.errors import (
    CloudBatchRejected,
    CloudCredentialsRejected,
    CloudReadingRefused,
    CloudUnavailable,
    DeviceAuthenticationFailed,
)
from monitoring.domain.entities import MonitoringAlert, MonitoringRuleSet, TelemetryReading, WaterReading
from monitoring.domain.repositories import (
    DeviceAssignmentRepository,
    MonitoringAlertRepository,
    MonitoringRuleSetRepository,
    TelemetryReadingRepository,
    WaterReadingRepository,
)
from monitoring.domain.services import RuleEvaluator, RuleViolation
from monitoring.domain.value_objects import DeviceAssignment, GeoPosition, SyncStatus
from monitoring.integration.iam_anti_corruption_layer import IamAntiCorruptionLayer

logger = logging.getLogger(__name__)

MAX_SYNC_ATTEMPTS = 5
_ACCEPTED_STATUSES = frozenset({"Accepted", "Duplicate"})
_REJECTED_STATUSES = frozenset({"Rejected"})
_CONFLICT_STATUS = "Conflict"
_ANSWERED_STATUSES = _ACCEPTED_STATUSES | _REJECTED_STATUSES | {_CONFLICT_STATUS}
_DEFAULT_REJECTION_REASON = "Rejected by the ICHU cloud API"
_REFUSED_BATCH_REASON = "Refused by the ICHU cloud API as invalid"


def _utc_now() -> datetime:
    """Return the current UTC instant."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class IngestionResult:
    """Outcome of accepting one telemetry submission."""

    reading: TelemetryReading
    created: bool
    raised_alerts: list[MonitoringAlert]


@dataclass(frozen=True)
class WaterIngestionResult:
    """Outcome of accepting one water reading submission."""

    reading: WaterReading
    created: bool


@dataclass(frozen=True)
class RuleRefreshResult:
    """Outcome of asking the cloud for newer monitoring rules."""

    updated: bool
    revision: int


@dataclass(frozen=True)
class SyncResult:
    """Outcome of pushing one batch of pending records to the cloud."""

    sent_readings: int
    sent_alerts: int
    synced: int
    rejected: int
    deferred: int


@dataclass(frozen=True)
class WaterSyncResult:
    """Outcome of pushing pending water readings, one cloud request each."""

    sent: int
    synced: int
    rejected: int
    deferred: int


@dataclass(frozen=True)
class SynchronizationResult:
    """Combined outcome of a rules and assignments refresh and a batch push."""

    rules_updated: bool
    rules_revision: int
    sent_readings: int
    sent_alerts: int
    sent_water_readings: int
    synced: int
    rejected: int
    deferred: int
    assignments: int


@dataclass(frozen=True)
class EdgeStatus:
    """Operational snapshot of the gateway."""

    rules_revision: int
    pending_readings: int
    pending_alerts: int


@dataclass(frozen=True)
class CloudEntryResult:
    """Per-entry outcome reported by the cloud for one pushed reading or alert."""

    kind: str
    entry_id: str
    status: str
    reason: str | None = None


class CloudGateway(Protocol):
    """Outbound port to the ICHU cloud API used by the synchronization service."""

    def fetch_rules(self, after_revision: int) -> MonitoringRuleSet | None:
        """Return rules newer than ``after_revision``, or ``None`` when unchanged."""
        ...

    def fetch_assignments(self) -> list[DeviceAssignment]:
        """Return the collar assignments that the cloud lists for this gateway's ranch."""
        ...

    def send_batch(
        self, readings: list[TelemetryReading], alerts: list[MonitoringAlert]
    ) -> list[CloudEntryResult]:
        """Push a batch of readings and alerts and return the per-entry outcomes."""
        ...

    def send_water_reading(self, reading: WaterReading) -> None:
        """Push one water reading; the cloud refuses a single reading with CloudReadingRefused."""
        ...


class TelemetryIngestionService:
    """Coordinate the use case for accepting one device telemetry submission."""

    def __init__(
        self,
        iam_anti_corruption_layer: IamAntiCorruptionLayer,
        reading_repository: TelemetryReadingRepository,
        alert_repository: MonitoringAlertRepository,
        rule_repository: MonitoringRuleSetRepository,
        assignment_repository: DeviceAssignmentRepository,
        evaluator: RuleEvaluator,
        deduplication_window: timedelta,
        clock: Callable[[], datetime] = _utc_now,
        quantum_violation_evaluator: Callable[[TelemetryReading], list[RuleViolation]] | None = None,
    ):
        """Initialize the service with its context integration and collaborators."""
        self._iam = iam_anti_corruption_layer
        self._readings = reading_repository
        self._alerts = alert_repository
        self._rules = rule_repository
        self._assignments = assignment_repository
        self._evaluator = evaluator
        self._deduplication_window = deduplication_window
        self._clock = clock
        self._quantum_evaluator = quantum_violation_evaluator

    def ingest(
        self,
        device_id: str,
        api_key: str,
        event_id: str,
        recorded_at: datetime | None,
        body_temperature: float | None,
        activity_index: float | None,
        battery_level: float | None,
        position: GeoPosition | None,
        invalid_reasons: Mapping[str, str] | None = None,
        heart_rate: float | None = None,
        methane_index: float | None = None,
    ) -> IngestionResult:
        """Accept one telemetry submission and raise local alerts; retries return the stored reading."""
        submitting_device = self._iam.authenticated_submitting_device(device_id, api_key)
        if submitting_device is None:
            raise DeviceAuthenticationFailed
        reading = TelemetryReading.record(
            submitting_device,
            event_id,
            recorded_at,
            body_temperature,
            activity_index,
            battery_level,
            position,
            invalid_reasons,
            heart_rate,
            methane_index,
        )
        saved = self._readings.save_idempotently(reading)
        if not saved.created:
            return IngestionResult(saved.reading, False, [])

        rules = self._rules.get()
        assignment = self._assignments.find(submitting_device.device_id)
        violations = self._evaluator.evaluate(saved.reading, assignment, rules)
        if self._quantum_evaluator is not None:
            violations = self._merge_violations(
                violations, self._quantum_evaluator(saved.reading)
            )
        now = self._clock()
        since = now - self._deduplication_window
        raised: list[MonitoringAlert] = []
        for violation in violations:
            recent = self._alerts.find_recent(submitting_device.device_id, violation.type, since)
            # Escalations raise a newer alert, so the newest recent one holds the window's highest severity.
            if recent is not None and recent.severity.urgency >= violation.severity.urgency:
                continue
            alert = MonitoringAlert.raise_for(
                submitting_device.device_id,
                violation.type,
                violation.severity,
                (saved.reading.reading_id,),
                rules.revision,
                now,
                violation.threshold_min_value,
                violation.threshold_max_value,
                violation.geofence_id,
                violation.distance_to_boundary_meters,
            )
            raised.append(self._alerts.save(alert))
            logger.info(
                "Raised %s alert for device %s", alert.type.value, alert.device_id
            )
        return IngestionResult(saved.reading, True, raised)

    @staticmethod
    def _merge_violations(
        rule_violations: list[RuleViolation], quantum_violations: list[RuleViolation]
    ) -> list[RuleViolation]:
        """Combine rule-based and quantum-inferred violations, keeping highest urgency per type."""
        by_type = {violation.type: violation for violation in rule_violations}
        for violation in quantum_violations:
            existing = by_type.get(violation.type)
            if existing is None or violation.severity.urgency > existing.severity.urgency:
                by_type[violation.type] = violation
        merged = list(by_type.values())
        merged.sort(key=lambda violation: violation.severity.urgency, reverse=True)
        return merged


class WaterReadingIngestionService:
    """Coordinate the use case for accepting one water trough controller submission."""

    def __init__(
        self,
        iam_anti_corruption_layer: IamAntiCorruptionLayer,
        reading_repository: WaterReadingRepository,
    ):
        """Initialize the service with its context integration and repository."""
        self._iam = iam_anti_corruption_layer
        self._readings = reading_repository

    def ingest(
        self,
        device_id: str,
        api_key: str,
        event_id: str,
        recorded_at: datetime | None,
        water_temperature: float | None,
        invalid_reason: str | None,
        heater_state: str,
    ) -> WaterIngestionResult:
        """Accept one water reading; a retry returns the stored reading."""
        submitting_device = self._iam.authenticated_submitting_device(device_id, api_key)
        if submitting_device is None:
            raise DeviceAuthenticationFailed
        reading = WaterReading.record(
            submitting_device, event_id, recorded_at, water_temperature, invalid_reason, heater_state
        )
        saved = self._readings.save_idempotently(reading)
        return WaterIngestionResult(saved.reading, saved.created)


class MonitoringQueryService:
    """Answer read-only questions about alerts and the gateway's state."""

    def __init__(
        self,
        reading_repository: TelemetryReadingRepository,
        alert_repository: MonitoringAlertRepository,
        rule_repository: MonitoringRuleSetRepository,
    ):
        """Initialize the service with its repositories."""
        self._readings = reading_repository
        self._alerts = alert_repository
        self._rules = rule_repository

    def latest_alerts(self, limit: int) -> list[MonitoringAlert]:
        """Return the newest alerts first, up to ``limit``."""
        return self._alerts.find_latest(limit)

    def status(self) -> EdgeStatus:
        """Return the cached rules revision and the pending synchronization counts."""
        return EdgeStatus(
            self._rules.get().revision,
            self._readings.count_pending(),
            self._alerts.count_pending(),
        )


class SynchronizationService:
    """Coordinate store-and-forward synchronization with the ICHU cloud API."""

    def __init__(
        self,
        cloud_gateway: CloudGateway,
        reading_repository: TelemetryReadingRepository,
        alert_repository: MonitoringAlertRepository,
        rule_repository: MonitoringRuleSetRepository,
        assignment_repository: DeviceAssignmentRepository,
        water_reading_repository: WaterReadingRepository,
        batch_size: int,
    ):
        """Initialize the service with the cloud port and its repositories."""
        self._cloud = cloud_gateway
        self._readings = reading_repository
        self._alerts = alert_repository
        self._rules = rule_repository
        self._assignments = assignment_repository
        self._water_readings = water_reading_repository
        self._batch_size = batch_size

    def refresh_rules(self) -> RuleRefreshResult:
        """Replace the cached rules when the cloud has a newer revision."""
        current = self._rules.get()
        fetched = self._cloud.fetch_rules(after_revision=current.revision)
        if fetched is None:
            return RuleRefreshResult(False, current.revision)
        self._rules.replace(fetched)
        return RuleRefreshResult(True, fetched.revision)

    def refresh_assignments(self) -> int:
        """Replace the cached assignments with the cloud's list, which is authoritative."""
        assignments = self._cloud.fetch_assignments()
        self._assignments.replace_all(assignments)
        return len(assignments)

    def push_pending(self) -> SyncResult:
        """Send one batch of pending records and apply the per-entry answer; missing entries stay pending."""
        readings = self._readings.find_pending(self._batch_size)
        alerts = self._alerts.find_pending(self._batch_size)
        if not readings and not alerts:
            return SyncResult(0, 0, 0, 0, 0)
        outcome: Counter[SyncStatus] = Counter()
        self._push_batch(readings, alerts, outcome)
        # Conflicts that still have attempts left stay pending; those are the deferred ones.
        return SyncResult(
            len(readings),
            len(alerts),
            outcome[SyncStatus.SYNCED],
            outcome[SyncStatus.REJECTED],
            outcome[SyncStatus.PENDING],
        )

    def push_pending_water_readings(self) -> WaterSyncResult:
        """Send pending water readings one request each; the first outage ends the cycle."""
        outcome: Counter[SyncStatus] = Counter()
        for reading in self._water_readings.find_pending(self._batch_size):
            settled = self._water_readings.update_sync_status(self._send_water_reading(reading))
            outcome[settled.sync_status] += 1
            if settled.sync_status is SyncStatus.PENDING:
                # Only an outage leaves a water reading pending, so the readings behind it wait.
                break
        return WaterSyncResult(
            sum(outcome.values()),
            outcome[SyncStatus.SYNCED],
            outcome[SyncStatus.REJECTED],
            outcome[SyncStatus.PENDING],
        )

    def _send_water_reading(self, reading: WaterReading) -> WaterReading:
        """Send one water reading and return it in the state that the cloud's answer implies."""
        try:
            self._cloud.send_water_reading(reading)
        except CloudReadingRefused as refusal:
            return reading.mark_rejected(str(refusal))
        except CloudUnavailable:
            # Like telemetry, an outage costs no attempt, so a slow cloud start cannot reject the reading.
            return reading
        return reading.mark_synced()

    def _push_batch(
        self,
        readings: list[TelemetryReading],
        alerts: list[MonitoringAlert],
        outcome: Counter[SyncStatus],
    ) -> None:
        """Send one batch and, if the cloud refuses it as invalid, split it and send each half."""
        try:
            entries = self._cloud.send_batch(readings, alerts)
        except CloudBatchRejected:
            size = len(readings) + len(alerts)
            if size == 1:
                # Retried a few times, so a cloud-side contract fault fixed soon does not discard the record.
                if readings:
                    settled = self._readings.update_sync_status(
                        readings[0].defer_retry(_REFUSED_BATCH_REASON, MAX_SYNC_ATTEMPTS)
                    )
                else:
                    settled = self._alerts.update_sync_status(
                        alerts[0].defer_retry(_REFUSED_BATCH_REASON, MAX_SYNC_ATTEMPTS)
                    )
                outcome[settled.sync_status] += 1
                return
            # Readings come first, so an alert never reaches the cloud before a reading it cites.
            middle = size // 2
            alert_cut = max(0, middle - len(readings))
            self._push_batch(readings[:middle], alerts[:alert_cut], outcome)
            self._push_batch(readings[middle:], alerts[alert_cut:], outcome)
            return
        self._apply_answers(entries, readings, alerts, outcome)

    def _apply_answers(
        self,
        entries: list[CloudEntryResult],
        readings: list[TelemetryReading],
        alerts: list[MonitoringAlert],
        outcome: Counter[SyncStatus],
    ) -> None:
        """Persist the state that each cloud answer implies and count the outcomes."""
        readings_by_id = {str(reading.reading_id): reading for reading in readings}
        alerts_by_id = {str(alert.alert_id): alert for alert in alerts}
        handled: set[str] = set()
        for entry in entries:
            if entry.status not in _ANSWERED_STATUSES or entry.entry_id in handled:
                continue
            kind = entry.kind.casefold()
            if kind == "reading" and entry.entry_id in readings_by_id:
                settled = self._answered(readings_by_id[entry.entry_id], entry)
                self._readings.update_sync_status(settled)
            elif kind == "alert" and entry.entry_id in alerts_by_id:
                settled = self._answered(alerts_by_id[entry.entry_id], entry)
                self._alerts.update_sync_status(settled)
            else:
                continue
            handled.add(entry.entry_id)
            outcome[settled.sync_status] += 1

    def _answered(
        self, record: TelemetryReading | MonitoringAlert, entry: CloudEntryResult
    ) -> TelemetryReading | MonitoringAlert:
        """Return the record in the state that the cloud's answer implies."""
        if entry.status in _ACCEPTED_STATUSES:
            return record.mark_synced()
        reason = self._rejection_reason(entry.reason)
        if entry.status in _REJECTED_STATUSES:
            return record.mark_rejected(reason)
        return record.defer_retry(reason, MAX_SYNC_ATTEMPTS)

    def synchronize(self) -> SynchronizationResult:
        """Refresh the cached rules and assignments, then push pending records."""
        try:
            refresh = self.refresh_rules()
            assignments = self.refresh_assignments()
            push = self.push_pending()
            water = self.push_pending_water_readings()
        except CloudUnavailable:
            logger.warning("Cloud synchronization deferred; records remain pending")
            raise
        except CloudCredentialsRejected:
            logger.warning("ICHU cloud rejected the edge gateway credentials; records remain pending")
            raise
        synced = push.synced + water.synced
        rejected = push.rejected + water.rejected
        deferred = push.deferred + water.deferred
        logger.info(
            "Refreshed %d assignments; synchronized %d readings, %d alerts and %d water readings "
            "(%d synced, %d rejected, %d deferred)",
            assignments,
            push.sent_readings,
            push.sent_alerts,
            water.sent,
            synced,
            rejected,
            deferred,
        )
        return SynchronizationResult(
            refresh.updated,
            refresh.revision,
            push.sent_readings,
            push.sent_alerts,
            water.sent,
            synced,
            rejected,
            deferred,
            assignments,
        )

    @staticmethod
    def _rejection_reason(reason: str | None) -> str:
        """Return the cloud's reason, or a default when the cloud gave none."""
        if reason is None or not reason.strip():
            return _DEFAULT_REJECTION_REASON
        return reason.strip()
