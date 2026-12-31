"""Eligibility & Contracts Bounded Context (NON_HDS zone).

No health data may ever enter this module (R5).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Beneficiary:
    beneficiary_id: str
    payer_client: str               # B2B payer (e.g. "Mutuelle Horizon")
    dependents: frozenset[str]      # e.g. {"mila"}
    benefits: frozenset[str]        # e.g. {"teleconsultation", "specialist_search"}
    active: bool = True
    minors: frozenset[str] = frozenset()


class EligibilityService:
    """Checks contractual entitlements only (R1), never clinical state."""

    def __init__(self, beneficiaries: list[Beneficiary]):
        self._by_id = {b.beneficiary_id: b for b in beneficiaries}

    def verify(self, requester: str, patient: str, benefit: str) -> tuple[bool, str]:
        holder = self._by_id.get(requester)
        if holder is None or not holder.active:
            return False, "unknown requester or inactive contract"
        if patient != requester and patient not in holder.dependents:
            return False, "patient not attached to requester contract"
        if benefit != "logistics_info" and benefit not in holder.benefits:
            return False, f"benefit not covered: {benefit}"
        return True, "eligible"

    def is_minor(self, requester: str, patient: str) -> bool:
        holder = self._by_id.get(requester)
        if holder is None:
            return False
        return patient in holder.minors
