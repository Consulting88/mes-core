# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inhalt einer Rezeptur: Arbeitsschritte mit Sollparametern und Stückliste."""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from app.domain.enums import MaterialRole
from app.domain.rules import DomainError, ensure_non_negative


class InvalidRecipeError(DomainError):
    """Eingaben sind in sich widersprüchlich (z. B. Toleranz, Schrittverweis)."""


class ReleaseNotPossibleError(DomainError):
    """Rezeptur ist (noch) nicht freigabefähig; ``issues`` nennt alle Mängel."""

    def __init__(self, issues: list[str]) -> None:
        super().__init__("Rezeptur ist nicht freigabefähig")
        self.issues = issues


QUELLE = re.compile(r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)+$")


@dataclass(frozen=True, slots=True)
class Sollparameter:
    name: str
    sollwert: Decimal
    einheit: str
    toleranz_min: Decimal | None = None
    toleranz_max: Decimal | None = None
    quelle: str | None = None
    """Messwert, aus dem der Istwert übernommen werden kann (``<uns_pfad>/<tag>``)."""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise InvalidRecipeError("Sollparameter braucht einen Namen")
        if self.quelle is not None and not QUELLE.fullmatch(self.quelle):
            raise InvalidRecipeError(
                f"{self.name}: Quelle {self.quelle!r} ist kein Tag-Pfad (anlage/…/tag)"
            )
        low, high = self.toleranz_min, self.toleranz_max
        if low is not None and low > self.sollwert:
            raise InvalidRecipeError(f"{self.name}: Toleranz min liegt über dem Sollwert")
        if high is not None and high < self.sollwert:
            raise InvalidRecipeError(f"{self.name}: Toleranz max liegt unter dem Sollwert")


@dataclass(frozen=True, slots=True)
class Arbeitsschritt:
    bezeichnung: str
    anweisung: str = ""
    quittierpflicht: bool = False
    sollparameter: tuple[Sollparameter, ...] = ()

    def __post_init__(self) -> None:
        names = [p.name for p in self.sollparameter]
        if len(names) != len(set(names)):
            raise InvalidRecipeError(f"{self.bezeichnung}: Sollparameter-Namen doppelt")


@dataclass(frozen=True, slots=True)
class Stuecklistenposition:
    material_id: UUID
    rolle: MaterialRole
    menge: Decimal
    schritt: int | None = None
    """1-basierte Nummer des Arbeitsschritts oder ``None`` für die ganze Rezeptur."""

    def __post_init__(self) -> None:
        ensure_non_negative(self.menge)


@dataclass(frozen=True, slots=True)
class RezepturInhalt:
    schritte: tuple[Arbeitsschritt, ...] = ()
    stueckliste: tuple[Stuecklistenposition, ...] = field(default=())

    def __post_init__(self) -> None:
        for position in self.stueckliste:
            if position.schritt is not None and not 1 <= position.schritt <= len(self.schritte):
                raise InvalidRecipeError(
                    f"Stückliste verweist auf Schritt {position.schritt}, "
                    f"es gibt aber nur {len(self.schritte)}"
                )

    def release_issues(self, material_id: UUID) -> list[str]:
        """Alle Gründe, warum die Rezeptur für ``material_id`` nicht freigegeben werden kann."""
        issues: list[str] = []
        if not self.schritte:
            issues.append("Mindestens ein Arbeitsschritt ist erforderlich")
        products = [p for p in self.stueckliste if p.rolle is MaterialRole.ERZEUGNIS]
        if not any(p.material_id == material_id for p in products):
            issues.append("Das Material der Rezeptur muss als Erzeugnis in der Stückliste stehen")
        if any(p.menge == 0 for p in products):
            issues.append("Erzeugnismengen müssen größer als 0 sein")
        return issues

    def ensure_releasable(self, material_id: UUID) -> None:
        issues = self.release_issues(material_id)
        if issues:
            raise ReleaseNotPossibleError(issues)
