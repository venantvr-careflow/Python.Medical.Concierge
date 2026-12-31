"""Reviewed erasure, propagated to subscribers holding a copy (ch. 15).

Requesting erases nothing: a person first sees the impact, then approves.
The erasure is complete only when every subscriber has answered.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from medical_concierge.routing import rules
from medical_concierge.routing.audit_log import DecisionAuditLog
from medical_concierge.routing.erasure import ErasureSaga

RESPONSE_DEADLINE_DAYS = 30


@dataclass(frozen=True)
class PatientDataErased:
    """Domain event: tells subscribers to erase their copy, then answer."""

    erasure_id: str
    patient: str


@dataclass(frozen=True)
class ErasureImpact:
    """What the reviewer sees before deciding."""

    patient: str
    local_counts: dict[str, int]
    subscribers: tuple[str, ...]


@dataclass
class _Erasure:
    patient: str
    approved: bool = False
    local_copies_erased: bool = False
    rejected_reason: str | None = None
    response_due_on: date | None = None
    awaiting: list[str] = field(default_factory=list)


class ErasureWorkflow:
    def __init__(self, saga: ErasureSaga, audit_log: DecisionAuditLog) -> None:
        self._saga = saga
        self._audit_log = audit_log
        self._subscribers: dict[str, Callable[[PatientDataErased], None]] = {}
        self._erasures: dict[str, _Erasure] = {}

    def subscribe(self, name: str, handler: Callable[[PatientDataErased], None]) -> None:
        self._subscribers[name] = handler

    def request(
        self,
        erasure_id: str,
        patient: str,
        requested_on: date | None = None,
    ) -> ErasureImpact:
        if erasure_id in self._erasures:
            raise ValueError(f"erasure already requested: {erasure_id}")
        due_on = (
            requested_on + timedelta(days=RESPONSE_DEADLINE_DAYS)
            if requested_on is not None
            else None
        )
        self._erasures[erasure_id] = _Erasure(patient, response_due_on=due_on)
        fields = {"response_due_on": due_on.isoformat()} if due_on is not None else {}
        self._audit_log.append(erasure_id, "erasure_requested", **fields)
        return ErasureImpact(patient, self._saga.preview(patient), tuple(self._subscribers))

    def approve(self, erasure_id: str, reviewer_name: str, role: str) -> str:
        if role not in rules.CARE_TEAM_ROLES:
            return "rejected: care team role required"
        erasure = self._erasures.get(erasure_id)
        if erasure is None or erasure.approved or erasure.rejected_reason is not None:
            return "rejected: nothing to approve"
        erasure.approved = True
        erasure.awaiting = list(self._subscribers)
        self._audit_log.append(erasure_id, "erasure_approved", reviewer=reviewer_name, role=role)
        self._erase_local_copies(erasure)
        self._notify_pending(erasure_id)
        return "approved"

    def reject(self, erasure_id: str, reviewer_name: str, role: str, reason: str) -> str:
        if role not in rules.CARE_TEAM_ROLES:
            return "rejected: care team role required"
        if not reason.strip():
            return "rejected: rejection reason required"
        erasure = self._erasures.get(erasure_id)
        if erasure is None or erasure.approved or erasure.rejected_reason is not None:
            return "rejected: nothing to reject"
        erasure.rejected_reason = reason.strip()
        self._audit_log.append(
            erasure_id,
            "erasure_rejected",
            reviewer=reviewer_name,
            role=role,
            reason=erasure.rejected_reason,
        )
        return "rejected"

    def overdue_requests(self, today: date) -> list[str]:
        return [
            erasure_id
            for erasure_id, erasure in self._erasures.items()
            if not erasure.approved
            and erasure.rejected_reason is None
            and erasure.response_due_on is not None
            and today > erasure.response_due_on
        ]

    def acknowledge(self, erasure_id: str, subscriber: str, outcome: str, reason: str = "") -> str:
        erasure = self._erasures.get(erasure_id)
        if erasure is None or subscriber not in erasure.awaiting:
            return "rejected: no answer expected"
        if outcome not in ("erased", "retained"):
            return "rejected: unknown outcome"
        if outcome == "retained" and not reason.strip():
            return "rejected: legal reason required"
        erasure.awaiting.remove(subscriber)
        self._audit_log.append(
            erasure_id, "erasure_acknowledged",
            subscriber=subscriber, outcome=outcome, reason=reason,
        )
        return "acknowledged"

    def remind(self, erasure_id: str) -> list[str]:
        """Resumes a failed local erasure, then notifies the subscribers that have not answered yet."""
        self._erase_local_copies(self._erasures[erasure_id])
        self._notify_pending(erasure_id)
        return self.pending_subscribers(erasure_id)

    def pending_subscribers(self, erasure_id: str) -> list[str]:
        return list(self._erasures[erasure_id].awaiting)

    def status(self, erasure_id: str) -> str:
        erasure = self._erasures[erasure_id]
        if erasure.rejected_reason is not None:
            return "rejected"
        if not erasure.approved:
            return "review_required"
        if not erasure.local_copies_erased:
            return "awaiting_local_erasure"
        return "awaiting_subscribers" if erasure.awaiting else "completed"

    def _erase_local_copies(self, erasure: _Erasure) -> None:
        if erasure.approved and not erasure.local_copies_erased:
            self._saga.execute(erasure.patient)
            erasure.local_copies_erased = True

    def _notify_pending(self, erasure_id: str) -> None:
        erasure = self._erasures[erasure_id]
        event = PatientDataErased(erasure_id, erasure.patient)
        for name in list(erasure.awaiting):
            try:
                self._subscribers[name](event)
            except Exception as error:  # one unreachable subscriber must not block the others
                self._audit_log.append(
                    erasure_id, "erasure_delivery_failed",
                    subscriber=name, error=type(error).__name__,
                )
