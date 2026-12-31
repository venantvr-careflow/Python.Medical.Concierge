"""CareRequest Aggregate Root and deterministic red-flag detection (ch. 11 and 14)."""
from dataclasses import dataclass, field
import unicodedata

from medical_concierge.routing import rules
from medical_concierge.routing.translator import RoutingProposal


def _normalize(text: str) -> str:
    stripped = "".join(
        ch for ch in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(stripped.split())


def detect_red_flag(text: str) -> str | None:
    """Returns the matched red-flag expression in patient text, or None."""
    normalized = _normalize(text)
    for expression in rules.RED_FLAGS:
        if expression in normalized:
            return expression
    return None


@dataclass
class CareRequest:
    request_id: int
    requester: str
    patient: str
    decisions: dict[str, str] = field(default_factory=dict)
    reviewer: str | None = None

    def evaluate(
        self,
        command_id: str,
        proposal: RoutingProposal,
        red_flag: str | None,
        is_eligible: bool,
        is_minor: bool,
    ) -> str:
        """Enforces invariants R2, R4, and R6. No LLM can bypass this method."""
        if command_id in self.decisions:
            return self.decisions[command_id]

        # R2: vital red flag overrides EVERYTHING (ineligibility and AI opinion included).
        if red_flag is not None or proposal.pathway == "emergency_15":
            verdict = "emergency_15_immediate"
        elif not is_eligible:
            verdict = "rejected_ineligible"
        elif is_minor:
            verdict = "coordinator_review_required"
        elif proposal.pathway == "logistics_info":
            verdict = "auto_logistics"
        elif proposal.pathway == "specialist_search":
            verdict = "supervised_search"
        elif proposal.pathway in ("teleconsultation", "nurse_coordination"):
            verdict = "coordinator_review_required"
        else:
            verdict = "physician_review_required"

        self.decisions[command_id] = verdict
        return verdict

    def approve(self, command_id: str, reviewer_name: str, role: str) -> str:
        status = self.decisions.get(command_id)
        if status not in ("coordinator_review_required", "physician_review_required"):
            return "rejected: nothing to approve"
        if status == "physician_review_required" and role != "physician":
            return "rejected: physician approval required"
        if status == "coordinator_review_required" and role not in rules.CARE_TEAM_ROLES:
            return "rejected: care team role required"
        self.reviewer = f"{reviewer_name} ({role})"
        self.decisions[command_id] = "approved"
        return "approved"

    def reject(self, command_id: str, reviewer_name: str, role: str, reason: str) -> str:
        status = self.decisions.get(command_id)
        if status not in ("coordinator_review_required", "physician_review_required"):
            return "rejected: nothing to reject"
        if status == "physician_review_required" and role != "physician":
            return "rejected: physician approval required"
        if status == "coordinator_review_required" and role not in rules.CARE_TEAM_ROLES:
            return "rejected: care team role required"
        if not reason or not reason.strip():
            return "rejected: reason required"
        self.reviewer = f"{reviewer_name} ({role})"
        self.decisions[command_id] = "rejected_by_human"
        return "rejected_by_human"
