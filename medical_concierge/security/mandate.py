"""Agent Registry, Signed Mandate, and Access Guardian (ch. 17 and 20)."""
from dataclasses import dataclass
import hashlib
import hmac
import json
import secrets


@dataclass(frozen=True)
class AgentRegistryEntry:
    name: str
    owner: str
    deputy: str
    zone: str                             # "HDS" or "NON_HDS"
    review_due_at: int                    # unix timestamp (seconds)
    approved_destinations: frozenset[str]


class AgentRegistry:
    def __init__(self, entries: list[AgentRegistryEntry]):
        self._entries = {e.name: e for e in entries}

    def get(self, name: str) -> AgentRegistryEntry | None:
        return self._entries.get(name)


@dataclass(frozen=True)
class SignedMandate:
    payload: dict
    signature: str


class MandateService:
    """Issues and revokes signed short-lived mandates.

    Production equivalent: OAuth2/JWT asymmetric signing backed by an HSM/KMS.
    Here: HMAC-SHA256 with an ephemeral secret generated at startup for pedagogy.
    """

    def __init__(self, ttl_seconds: int = 600):
        self._secret_key = secrets.token_bytes(32)
        self._ttl_seconds = ttl_seconds
        self._revoked: set[str] = set()

    def sign(self, payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hmac.new(self._secret_key, canonical, hashlib.sha256).hexdigest()

    def issue(
        self,
        agent: str,
        requester: str,
        patient: str,
        request_id: int,
        actions: set[str] | frozenset[str],
        zone: str,
        now: int,
    ) -> SignedMandate:
        payload = {
            "agent": agent,
            "requester": requester,
            "patient": patient,
            "request_id": request_id,
            "actions": sorted(actions),
            "zone": zone,
            "expires_at": now + self._ttl_seconds,
        }
        return SignedMandate(payload=payload, signature=self.sign(payload))

    def revoke(self, signature: str) -> None:
        self._revoked.add(signature)

    def is_revoked(self, signature: str) -> bool:
        return signature in self._revoked

    def verify_signature(self, mandate: SignedMandate) -> bool:
        expected = self.sign(mandate.payload)
        return hmac.compare_digest(expected, mandate.signature)


class AccessGuardian:
    """Independent Policy Enforcement Point (PEP) executed before every sensitive call.

    Verifies two groups of rules:
    1. Governance (ch. 17): registered agent, active review, approved destination.
    2. Capability (ch. 20): intact signature, not revoked/expired, scoped request and action.
    """

    def __init__(self, registry: AgentRegistry, mandate_service: MandateService):
        self._registry = registry
        self._mandate_service = mandate_service

    def authorize(
        self,
        mandate: SignedMandate,
        agent: str,
        action: str,
        request_id: int,
        destination: str,
        now: int,
    ) -> str:
        entry = self._registry.get(agent)
        if entry is None:
            return "denied: unregistered agent"
        if entry.review_due_at < now:
            return "denied: review overdue"
        if destination not in entry.approved_destinations:
            return "denied: unapproved destination"
        if not self._mandate_service.verify_signature(mandate):
            return "denied: tampered mandate"
        if self._mandate_service.is_revoked(mandate.signature):
            return "denied: revoked mandate"
        if mandate.payload["agent"] != agent:
            return "denied: mandate issued to another agent"
        if now > mandate.payload["expires_at"]:
            return "denied: expired mandate"
        if request_id != mandate.payload["request_id"] or action not in mandate.payload["actions"]:
            return "denied: out of mandate scope"
        return "authorized"
