"""Distributed erasure saga, exclusion list, and raw-byte residual scan (ch. 15).

Inspired by `Python.RGPD.Patterns` (`erasure_saga/` and `core/detector.py`).
Prevents backup resurrection of erased patients and verifies serialized storage blobs.
"""
from dataclasses import dataclass
import json

from medical_concierge.routing.memory import LogisticsMemoryRepository


class ExclusionList:
    """Tracks erased patient identifiers so backup restores never resurrect them."""

    def __init__(self) -> None:
        self._excluded: set[str] = set()

    def add(self, patient: str) -> None:
        self._excluded.add(patient)

    def is_excluded(self, patient: str) -> bool:
        return patient in self._excluded

    def filter_records(self, records: list[dict], key: str = "patient") -> list[dict]:
        return [record for record in records if record.get(key) not in self._excluded]


class SummaryStore:
    """Secondary store holding administrative routing summaries per patient."""

    def __init__(self) -> None:
        self._summaries: dict[str, list[str]] = {}

    def save(self, patient: str, summary: str) -> None:
        self._summaries.setdefault(patient, []).append(summary)

    def get(self, patient: str) -> list[str]:
        return list(self._summaries.get(patient, []))

    def count(self, patient: str) -> int:
        return len(self._summaries.get(patient, []))

    def erase(self, patient: str) -> int:
        removed = self._summaries.pop(patient, [])
        return len(removed)

    def restore_from_backup(
        self,
        snapshot: dict[str, list[str]],
        exclusion_list: ExclusionList,
    ) -> int:
        restored = 0
        for patient, items in snapshot.items():
            if exclusion_list.is_excluded(patient):
                continue
            self._summaries[patient] = list(items)
            restored += len(items)
        return restored

    def dump_bytes(self) -> bytes:
        return json.dumps(self._summaries, sort_keys=True, ensure_ascii=False).encode("utf-8")


class SearchIndexStore:
    """Secondary inverted-search projection referencing patient identifiers."""

    def __init__(self) -> None:
        self._terms_by_patient: dict[str, set[str]] = {}

    def index(self, patient: str, terms: set[str]) -> None:
        self._terms_by_patient.setdefault(patient, set()).update(t.lower() for t in terms)

    def search(self, term: str) -> set[str]:
        needle = term.lower()
        return {
            patient
            for patient, terms in self._terms_by_patient.items()
            if needle in terms
        }

    def count(self, patient: str) -> int:
        return len(self._terms_by_patient.get(patient, set()))

    def erase(self, patient: str) -> int:
        removed = self._terms_by_patient.pop(patient, set())
        return len(removed)

    def restore_from_backup(
        self,
        snapshot: dict[str, list[str]],
        exclusion_list: ExclusionList,
    ) -> int:
        restored = 0
        for patient, terms in snapshot.items():
            if exclusion_list.is_excluded(patient):
                continue
            self._terms_by_patient[patient] = {t.lower() for t in terms}
            restored += len(terms)
        return restored

    def dump_bytes(self) -> bytes:
        serializable = {p: sorted(t) for p, t in self._terms_by_patient.items()}
        return json.dumps(serializable, sort_keys=True, ensure_ascii=False).encode("utf-8")


@dataclass(frozen=True)
class ErasureReport:
    patient: str
    erased_counts: dict[str, int]
    excluded: bool


class ErasureSaga:
    """Coordinates right-to-erasure across primary memory and secondary projections."""

    def __init__(
        self,
        memory: LogisticsMemoryRepository,
        summaries: SummaryStore,
        search_index: SearchIndexStore,
        exclusion_list: ExclusionList,
    ) -> None:
        self._memory = memory
        self._summaries = summaries
        self._search_index = search_index
        self._exclusion_list = exclusion_list

    def preview(self, patient: str) -> dict[str, int]:
        """Counts what execute() would erase, without erasing anything."""
        return {
            "memory": self._memory.count(patient),
            "summaries": self._summaries.count(patient),
            "search_index": self._search_index.count(patient),
        }

    def execute(self, patient: str) -> ErasureReport:
        # First: if a store fails below, a restored backup still cannot bring the patient back.
        self._exclusion_list.add(patient)
        erased_counts = {
            "memory": self._memory.forget(patient),
            "summaries": self._summaries.erase(patient),
            "search_index": self._search_index.erase(patient),
        }
        return ErasureReport(
            patient=patient,
            erased_counts=erased_counts,
            excluded=self._exclusion_list.is_excluded(patient),
        )


def scan_bytes_for_tokens(blobs: dict[str, bytes], tokens: list[str]) -> dict[str, list[str]]:
    """Scans raw serialized bytes (case-insensitive) for residual patient tokens."""
    normalized = [(token, token.encode("utf-8").lower()) for token in tokens if token]
    findings: dict[str, list[str]] = {}
    for blob_name, raw in blobs.items():
        haystack = raw.lower()
        hits = [token for token, needle in normalized if needle in haystack]
        if hits:
            findings[blob_name] = hits
    return findings
