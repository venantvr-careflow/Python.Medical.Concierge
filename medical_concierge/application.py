"""Application service orchestrating all CareFlow Bounded Contexts (ch. 23)."""
from medical_concierge.directory.specialists import RppsDirectory
from medical_concierge.eligibility.contracts import EligibilityService
from medical_concierge.routing import rules
from medical_concierge.routing.audit_log import MASKED_RED_FLAG, DecisionAuditLog
from medical_concierge.routing.care_request import CareRequest, detect_red_flag
from medical_concierge.routing.emergency import (
    EMERGENCY_CALL_LINK,
    EMERGENCY_VERDICT,
    EmergencyDesk,
)
from medical_concierge.routing.memory import LogisticsMemoryRepository
from medical_concierge.routing.translator import (
    UntranslatableError,
    pseudonymize_for_llm,
    translate_proposal,
)
from medical_concierge.security.mandate import AccessGuardian, MandateService, SignedMandate

ROUTING_AGENT_NAME = "routing"
HDS_LLM_HOST = "llm-hds.internal"
RPPS_DIRECTORY_HOST = "rpps-directory.internal"


class MedicalConciergeApp:
    def __init__(
        self,
        eligibility: EligibilityService,
        directory: RppsDirectory,
        mandate_service: MandateService,
        guardian: AccessGuardian,
        agent,
        care_requests: list[CareRequest] | None = None,
    ):
        self.eligibility = eligibility
        self.directory = directory
        self.mandate_service = mandate_service
        self.guardian = guardian
        self.agent = agent
        self.care_requests = {r.request_id: r for r in (care_requests or [])}
        self.audit_log = DecisionAuditLog()
        self.memory = LogisticsMemoryRepository()
        self.emergency_desk = EmergencyDesk()
        self.halted = False
        self._pending_reviews: dict[str, CareRequest] = {}
        self._request_by_command: dict[str, int] = {}

    def execute_with_mandate(
        self,
        mandate: SignedMandate,
        agent_name: str,
        action: str,
        request_id: int,
        destination: str,
        now: int,
    ) -> str:
        """Action gateway: every sensitive action must pass through AccessGuardian."""
        return self.guardian.authorize(
            mandate, agent_name, action, request_id, destination, now
        )

    def handle_request(
        self,
        command_id: str,
        requester: str,
        patient: str,
        request_id: int,
        message: str,
        now: int,
    ) -> dict:
        care_request = self.care_requests.get(request_id)
        is_owner = (
            care_request is not None
            and care_request.requester == requester
            and care_request.patient == patient
        )

        # R2 / ADR-012: vital red-flag detection overrides EVERYTHING,
        # including a mismatched/unknown request_id, halted AI agent, or inactive contract.
        red_flag = detect_red_flag(message)
        if red_flag is not None:
            if is_owner and care_request is not None:
                if command_id in care_request.decisions:
                    return self._emergency_response()
                self.audit_log.append(
                    command_id,
                    "request_received",
                    request_id=request_id,
                    rules_version=rules.RULES_VERSION,
                )
                self.audit_log.append(command_id, "red_flag_detected", expression=MASKED_RED_FLAG)
                care_request.decisions[command_id] = EMERGENCY_VERDICT
                return self._finish_emergency(command_id, request_id)
            # Do not reveal or touch another patient's record; still guide to 15.
            self.audit_log.append(command_id, "red_flag_detected", expression=MASKED_RED_FLAG)
            return self._finish_emergency(command_id, 0)

        if not is_owner or care_request is None:
            return self._finish(command_id, "rejected: care request not found")

        # The review queue is keyed by command: a reused identifier would silently evict
        # another patient's request. Red flags were already handled above.
        if self._request_by_command.setdefault(command_id, request_id) != request_id:
            return self._finish(command_id, "rejected: command_id already used")

        if command_id in care_request.decisions:
            verdict = care_request.decisions[command_id]
            if verdict == EMERGENCY_VERDICT:
                return self._emergency_response()
            return {"verdict": verdict, "specialists": []}

        self.audit_log.append(
            command_id,
            "request_received",
            request_id=request_id,
            rules_version=rules.RULES_VERSION,
        )

        if self.halted:
            return self._enqueue_human_review(command_id, care_request, "agent halted")

        # 1. Pseudonymize before calling the HDS-hosted LLM.
        # ADR-012: the LLM mandate only grants `propose_routing` (never `query_directory`).
        pseudonymized = pseudonymize_for_llm(message)
        mandate = self.mandate_service.issue(
            agent=ROUTING_AGENT_NAME,
            requester=requester,
            patient=patient,
            request_id=request_id,
            actions={"propose_routing"},
            zone="HDS",
            now=now,
        )
        llm_auth = self.execute_with_mandate(
            mandate, ROUTING_AGENT_NAME, "propose_routing",
            request_id, HDS_LLM_HOST, now,
        )
        if llm_auth != "authorized":
            if llm_auth == "denied: review overdue":
                return self._enqueue_human_review(command_id, care_request, "review overdue")
            return self._finish(command_id, llm_auth)

        # ADR-021: LLM outage or timeout degrades safely into the human review queue.
        try:
            raw_output = self.agent(pseudonymized, request_id)
        except Exception:
            self.audit_log.append(command_id, "llm_error", reason="llm unavailable")
            return self._enqueue_human_review(command_id, care_request, "llm unavailable")

        # 2. Anti-Corruption Layer: validates meaning against closed taxonomies.
        try:
            proposal = translate_proposal(raw_output)
        except UntranslatableError as reason:
            # Only the category: the log is append-only, it must never quote the LLM.
            category = str(reason).partition(":")[0]
            return self._enqueue_human_review(command_id, care_request, category)
        # The translated proposal only: the raw output may hold free-text health data that
        # an erasure request could never remove from a hash-chained log.
        self.audit_log.append(
            command_id, "agent_output",
            request_id=proposal.request_id, pathway=proposal.pathway,
            specialty=proposal.specialty, max_sector=proposal.max_sector,
        )

        # 3. Guardian: verifies mandate matches the target request_id proposed by the LLM.
        scope_auth = self.execute_with_mandate(
            mandate, ROUTING_AGENT_NAME, "propose_routing",
            proposal.request_id, HDS_LLM_HOST, now,
        )
        if scope_auth != "authorized":
            return self._finish(command_id, scope_auth)

        # 4. Short-circuit vital emergency proposed by the LLM BEFORE touching NON_HDS eligibility (ADR-015 / R5).
        if proposal.pathway == "emergency_15":
            care_request.decisions[command_id] = EMERGENCY_VERDICT
            return self._finish_emergency(command_id, request_id)

        # 5. Eligibility check (NON_HDS zone: zero health data sent, R5).
        is_eligible, eligibility_reason = self.eligibility.verify(requester, patient, proposal.pathway)
        is_minor = self.eligibility.is_minor(requester, patient)
        self.audit_log.append(
            command_id, "eligibility_checked",
            is_eligible=is_eligible, reason=eligibility_reason,
        )

        # 6. Aggregate root enforces invariants R2, R4, R6 (orchestrator enforces R1..R6).
        verdict = care_request.evaluate(
            command_id=command_id,
            proposal=proposal,
            red_flag=red_flag,
            is_eligible=is_eligible,
            is_minor=is_minor,
        )

        if verdict == EMERGENCY_VERDICT:
            return self._finish_emergency(command_id, request_id)

        specialists: list[str] = []
        if verdict == "supervised_search" and proposal.specialty and proposal.city:
            # ADR-012 / ADR-015: the deterministic orchestrator (not the LLM agent)
            # queries the public RPPS directory with zero patient identity or symptom.
            matches = self.directory.search(proposal.specialty, proposal.city, proposal.max_sector)
            specialists = [
                f"{p.full_name} (RPPS {p.rpps_number}, secteur {p.fee_sector}, {p.wait_days} j)"
                for p in matches
            ]
        elif verdict in ("coordinator_review_required", "physician_review_required"):
            self._pending_reviews[command_id] = care_request

        return self._finish(command_id, verdict, specialists=specialists)

    def approve(self, command_id: str, reviewer_name: str, role: str) -> str:
        care_request = self._pending_reviews.get(command_id)
        if care_request is None:
            return "rejected: nothing to approve"
        outcome = care_request.approve(command_id, reviewer_name, role)
        self.audit_log.append(
            command_id, "human_decision",
            reviewer=reviewer_name, role=role, outcome=outcome,
        )
        if outcome == "approved":
            del self._pending_reviews[command_id]
        return outcome

    def reject(self, command_id: str, reviewer_name: str, role: str, reason: str) -> str:
        care_request = self._pending_reviews.get(command_id)
        if care_request is None:
            return "rejected: nothing to reject"
        outcome = care_request.reject(command_id, reviewer_name, role, reason)
        self.audit_log.append(
            command_id, "human_decision",
            reviewer=reviewer_name, role=role, outcome=outcome, reason=reason,
        )
        if outcome == "rejected_by_human":
            del self._pending_reviews[command_id]
        return outcome

    def _enqueue_human_review(
        self, command_id: str, care_request: CareRequest, reason: str
    ) -> dict:
        care_request.decisions[command_id] = "coordinator_review_required"
        self._pending_reviews[command_id] = care_request
        self.audit_log.append(command_id, "human_review_enqueued", reason=reason)
        return self._finish(command_id, f"coordinator_review_required: {reason}")

    def acknowledge_alert(self, command_id: str, nurse_name: str, role: str) -> str:
        if role not in rules.CARE_TEAM_ROLES:
            return "rejected: care team role required"
        if not self.emergency_desk.acknowledge(command_id):
            return "rejected: no pending alert"
        self.audit_log.append(
            command_id, "human_alert_acknowledged", reviewer=nurse_name, role=role,
        )
        return "acknowledged"

    def _emergency_response(self) -> dict:
        return {
            "verdict": EMERGENCY_VERDICT,
            "specialists": [],
            "guidance": self.emergency_desk.guidance(),
            "call_link": EMERGENCY_CALL_LINK,
        }

    def _finish_emergency(self, command_id: str, request_id: int) -> dict:
        self.emergency_desk.open_alert(command_id, request_id)
        self.audit_log.append(command_id, "human_alert_opened", staffed=self.emergency_desk.staffed)
        response = self._emergency_response()
        self._finish(command_id, EMERGENCY_VERDICT, guidance=response["guidance"])
        return response

    def _finish(self, command_id: str, verdict: str, **fields) -> dict:
        self.audit_log.append(command_id, "result", verdict=verdict, **fields)
        return {"verdict": verdict, "specialists": fields.get("specialists", [])}
