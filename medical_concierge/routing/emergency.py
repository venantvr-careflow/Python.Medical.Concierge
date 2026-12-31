"""Human follow-up after "call 15" (R2, ch. 11). Never a substitute for emergency services."""
from dataclasses import dataclass

EMERGENCY_VERDICT = "emergency_15_immediate"
EMERGENCY_CALL_LINK = "tel:15"


@dataclass(frozen=True)
class HumanAlert:
    """Carries identifiers only: the nurse opens the case to read the message."""

    command_id: str
    request_id: int


class EmergencyDesk:
    def __init__(self, staffed: bool = False) -> None:
        # Unstaffed by default: never promise a callback nobody will make.
        self.staffed = staffed
        self._pending: dict[str, HumanAlert] = {}

    def open_alert(self, command_id: str, request_id: int) -> None:
        self._pending[command_id] = HumanAlert(command_id, request_id)

    def pending(self) -> list[HumanAlert]:
        return list(self._pending.values())

    def acknowledge(self, command_id: str) -> bool:
        return self._pending.pop(command_id, None) is not None

    def guidance(self) -> str:
        if self.staffed:
            return "Appelez immédiatement le 15. Une infirmière de CareFlow est prévenue et va vous rappeler."
        return "Appelez immédiatement le 15. Personne chez CareFlow ne suit ce message en ce moment."
