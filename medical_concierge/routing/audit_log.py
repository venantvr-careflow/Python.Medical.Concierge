"""Append-only SHA-256 hash-chained decision audit log (ch. 22)."""
import hashlib
import json

MASKED_RED_FLAG = "[RED_FLAG_MASKED]"


def _compute_hash(previous_hash: str, payload: dict) -> str:
    canonical = previous_hash + json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class DecisionAuditLog:
    """Records every decision step as it occurs.

    Each entry hashes the previous hash plus its own payload: any later edit
    breaks the chain and becomes immediately detectable.
    """

    def __init__(self) -> None:
        self.entries: list[dict] = []

    def append(self, command_id: str, stage: str, **fields) -> None:
        payload = {
            "command_id": command_id,
            "stage": stage,
            **{k: str(v) for k, v in fields.items()},
        }
        previous = self.entries[-1]["hash"] if self.entries else ""
        self.entries.append({
            "payload": payload,
            "hash": _compute_hash(previous, payload),
        })

    def get_case_record(self, command_id: str) -> list[dict]:
        return [e["payload"] for e in self.entries if e["payload"]["command_id"] == command_id]

    def first_tampered_index(self) -> int | None:
        previous = ""
        for idx, entry in enumerate(self.entries):
            if _compute_hash(previous, entry["payload"]) != entry["hash"]:
                return idx
            previous = entry["hash"]
        return None
