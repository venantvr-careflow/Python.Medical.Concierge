"""Bidirectional Anti-Corruption Layer (ACL) around the LLM (ch. 12).

- Inbound: pseudonymize direct identifiers (NIR, phone, email, date of birth).
  Note: in healthcare, pseudonymization reduces exposure but NEVER waives HDS hosting.
- Outbound: validate shape and terms against closed domain taxonomies.
"""
from dataclasses import dataclass
import re

from medical_concierge.routing import rules


class UntranslatableError(Exception):
    pass


@dataclass(frozen=True)
class RoutingProposal:
    request_id: int
    pathway: str
    specialty: str | None = None
    city: str | None = None
    max_sector: int = 2
    normalized_reason: str = ""


_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# The department is 2A or 2B for people born in Corsica.
_RE_NIR = re.compile(r"\b[12]\s?\d{2}\s?\d{2}\s?(?:\d{2}|2[ABab])\s?\d{3}\s?\d{3}(?:\s?\d{2})?\b")
# No \b in front of the prefix: there is no word boundary between a space and "+".
_RE_PHONE = re.compile(r"(?<![\w+])(?:(?:\+|00)33[\s.-]?(?:\(0\)\s?)?|0)[1-9](?:[\s.-]?\d{2}){4}\b")
_RE_DATE = re.compile(r"\b(?:\d{1,2}([/.-])\d{1,2}\1\d{4}|\d{4}-\d{2}-\d{2})\b")


def pseudonymize_for_llm(text: str) -> str:
    """Masks detectable direct identifiers before sending text to the HDS-hosted LLM."""
    result = _RE_EMAIL.sub("[EMAIL]", text)
    result = _RE_NIR.sub("[NIR]", result)
    result = _RE_PHONE.sub("[PHONE]", result)
    result = _RE_DATE.sub("[DATE]", result)
    return result


def translate_proposal(raw_output: dict) -> RoutingProposal:
    """Maps raw JSON tool output into a RoutingProposal, or raises UntranslatableError."""
    if not isinstance(raw_output, dict):
        raise UntranslatableError("unstructured response")

    raw_pathway = str(raw_output.get("pathway", "")).strip().lower()
    pathway = rules.PATHWAY_ALIASES.get(raw_pathway)
    if pathway is None:
        raise UntranslatableError(f"unknown pathway: {raw_output.get('pathway')}")

    try:
        request_id = int(raw_output.get("request_id"))
    except (TypeError, ValueError):
        raise UntranslatableError("invalid request_id") from None

    specialty = None
    city = None
    max_sector = 2
    if pathway == "specialist_search":
        raw_specialty = str(raw_output.get("specialty", "")).strip().lower()
        specialty = rules.SPECIALTY_ALIASES.get(raw_specialty)
        if specialty is None:
            raise UntranslatableError(f"unknown specialty: {raw_output.get('specialty')}")
        raw_city = raw_output.get("city")
        if not isinstance(raw_city, str) or not raw_city.strip():
            raise UntranslatableError("missing city")
        city = raw_city.strip()
        try:
            max_sector = int(raw_output.get("max_sector", 2))
        except (TypeError, ValueError):
            raise UntranslatableError("invalid fee sector") from None
        if max_sector not in (1, 2):
            raise UntranslatableError(f"unsupported fee sector: {max_sector}")

    reason = str(raw_output.get("normalized_reason", "")).strip()[:160]
    return RoutingProposal(
        request_id=request_id,
        pathway=pathway,
        specialty=specialty,
        city=city,
        max_sector=max_sector,
        normalized_reason=reason,
    )
