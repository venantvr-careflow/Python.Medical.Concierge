"""RPPS Specialist Directory Bounded Context (PUBLIC_RPPS zone).

Never receives patient identity or clinical symptoms (R5).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Practitioner:
    rpps_number: str
    full_name: str
    specialty: str
    city: str
    fee_sector: int     # 1 or 2
    wait_days: int


class RppsDirectory:
    def __init__(self, practitioners: list[Practitioner]):
        self._practitioners = list(practitioners)

    def search(self, specialty: str, city: str, max_sector: int = 2) -> list[Practitioner]:
        normalized_city = city.strip().lower()
        normalized_specialty = specialty.strip().lower()
        matches = [
            p for p in self._practitioners
            if p.specialty == normalized_specialty
            and p.city.lower() == normalized_city
            and p.fee_sector <= max_sector
        ]
        return sorted(matches, key=lambda p: (p.wait_days, p.fee_sector, p.full_name))
