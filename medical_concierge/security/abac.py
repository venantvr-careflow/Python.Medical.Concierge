"""Attribute-Based Access Control (ABAC) engine following XACML / NIST SP 800-162 (ch. 20).

Provides a pedagogical, zero-dependency PEP/PDP/PIP/PAP implementation inspired by
`venantvr-security/iam.temoin.rbac.abac`:
- PIP (`SubjectStore`): reloads the subject on every decision for immediate revocation.
- PAP (`DEFAULT_POLICIES`): declarative `ALLOW` / `DENY` policies including segregation of duties.
- PDP / PEP (`AbacPolicyEngine`): evaluates with `deny-overrides`, then `deny-by-default`.
"""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Subject:
    actor_id: str
    role: str              # "physician", "care_coordinator", "admin_desk", "it_admin"
    department: str
    clearance_level: int   # 1 (logistics), 2 (coordination), 3 (sensitive medical)
    active: bool = True
    on_call: bool = False


@dataclass(frozen=True)
class Resource:
    request_id: int
    department: str
    sensitivity: int       # 1 (logistics/admin), 2 (standard coordination), 3 (sensitive medical)
    owner_id: str


@dataclass(frozen=True)
class Environment:
    hour: int              # 0..23


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    effect: str            # "ALLOW" or "DENY"
    matched_policies: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class AccessPolicy:
    policy_id: str
    effect: str            # "ALLOW" or "DENY"
    actions: frozenset[str]
    description: str
    condition: Callable[[Subject, Resource, Environment], bool]


class SubjectStore:
    """Policy Information Point (PIP) reloading subject attributes on every request."""

    def __init__(self, subjects: list[Subject]):
        self._subjects = {s.actor_id: s for s in subjects}

    def get(self, actor_id: str) -> Subject | None:
        return self._subjects.get(actor_id)

    def deactivate(self, actor_id: str) -> None:
        current = self._subjects.get(actor_id)
        if current is None:
            raise KeyError(f"unknown subject: {actor_id}")
        self._subjects[actor_id] = Subject(
            actor_id=current.actor_id,
            role=current.role,
            department=current.department,
            clearance_level=current.clearance_level,
            active=False,
            on_call=False,
        )


DEFAULT_POLICIES: tuple[AccessPolicy, ...] = (
    AccessPolicy(
        policy_id="POL-01-NEED-TO-KNOW",
        effect="ALLOW",
        actions=frozenset({"read_care_request"}),
        description="Medical or coordination staff in the same department with sufficient clearance.",
        condition=lambda subject, resource, _env: (
            subject.role in {"physician", "care_coordinator"}
            and subject.department == resource.department
            and subject.clearance_level >= resource.sensitivity
        ),
    ),
    AccessPolicy(
        policy_id="POL-02-OWNER-UPDATE",
        effect="ALLOW",
        actions=frozenset({"update_care_request"}),
        description="Anti-IDOR rule: only the referring owner may update a care request.",
        condition=lambda subject, resource, _env: (
            subject.role in {"physician", "care_coordinator"}
            and resource.owner_id == subject.actor_id
        ),
    ),
    AccessPolicy(
        policy_id="POL-03-ADMIN-DESK-LEVEL-1",
        effect="ALLOW",
        actions=frozenset({"read_care_request"}),
        description="Administrative desk may only read level-1 logistics requests.",
        condition=lambda subject, resource, _env: (
            subject.role == "admin_desk" and resource.sensitivity == 1
        ),
    ),
    AccessPolicy(
        policy_id="POL-90-DENY-OFF-HOURS-NON-PHYSICIAN",
        effect="DENY",
        actions=frozenset({"read_care_request", "update_care_request"}),
        description="Explicit deny outside 06:00-22:00 for non-physicians (overrides ALLOW).",
        condition=lambda subject, _resource, env: (
            subject.role != "physician"
            and not subject.on_call
            and (env.hour < 6 or env.hour >= 22)
        ),
    ),
)


class AbacPolicyEngine:
    """Independent Policy Decision & Enforcement Point using deny-overrides / deny-by-default.

    Note on segregation of duties: `it_admin` intentionally matches no ALLOW policy
    and is therefore always denied access to medical care requests by default.
    """

    def __init__(
        self,
        subject_store: SubjectStore,
        policies: tuple[AccessPolicy, ...] = DEFAULT_POLICIES,
    ):
        self._subject_store = subject_store
        self._policies = policies

    def authorize(
        self,
        actor_id: str,
        action: str,
        resource: Resource,
        env: Environment,
    ) -> AccessDecision:
        subject = self._subject_store.get(actor_id)
        if subject is None or not subject.active:
            return AccessDecision(
                allowed=False,
                effect="DENY",
                matched_policies=(),
                reason="subject missing or inactive",
            )

        matched = [
            policy
            for policy in self._policies
            if action in policy.actions and policy.condition(subject, resource, env)
        ]

        denies = tuple(p.policy_id for p in matched if p.effect == "DENY")
        if denies:
            return AccessDecision(
                allowed=False,
                effect="DENY",
                matched_policies=denies,
                reason=f"explicit deny: {', '.join(denies)}",
            )

        allows = tuple(p.policy_id for p in matched if p.effect == "ALLOW")
        if allows:
            return AccessDecision(
                allowed=True,
                effect="ALLOW",
                matched_policies=allows,
                reason=f"allowed by: {', '.join(allows)}",
            )

        return AccessDecision(
            allowed=False,
            effect="DENY",
            matched_policies=(),
            reason="deny-by-default: no matching allow policy",
        )
