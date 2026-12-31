"""Governed logistics memory repository with allowlist, TTL, and erasure (ch. 15)."""
from dataclasses import dataclass
from datetime import date, timedelta

from medical_concierge.routing.rules import MEMORY_RETENTION_DAYS


@dataclass(frozen=True)
class MemoryEntry:
    patient: str
    kind: str
    value: str
    source: str
    expires_on: date


class LogisticsMemoryRepository:
    """NEVER stores diagnoses, symptoms, or clinical facts.

    Clinical data lives in the regulated HDS patient record, not in agent memory.
    """

    def __init__(self) -> None:
        self._entries: list[MemoryEntry] = []

    def remember(
        self,
        patient: str,
        kind: str,
        value: str,
        source: str,
        today: date,
    ) -> MemoryEntry:
        if kind not in MEMORY_RETENTION_DAYS:
            raise ValueError(f"forbidden memory kind: {kind}")
        expires = today + timedelta(days=MEMORY_RETENTION_DAYS[kind])
        entry = MemoryEntry(
            patient=patient,
            kind=kind,
            value=value.strip(),
            source=source.strip(),
            expires_on=expires,
        )
        self._entries.append(entry)
        return entry

    def recall(self, patient: str, today: date) -> list[MemoryEntry]:
        return [
            e for e in self._entries
            if e.patient == patient and e.expires_on > today
        ]

    def count(self, patient: str) -> int:
        return sum(e.patient == patient for e in self._entries)

    def forget(self, patient: str) -> int:
        """Deletes all logistics memories for a patient and returns the erased count."""
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.patient != patient]
        return before - len(self._entries)
