# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Störmeldungen von der Meldung bis zur Behebung.

Werker, Planung oder Instandhaltung melden eine Störung an einer Linie oder Maschine; ist an der
Linie gerade ein Stillstand offen, gehört die Meldung zu ihm. Die Instandhaltung nimmt sie an
(in Arbeit) und meldet sie mit der Maßnahme als behoben; danach ist sie unveränderlich.
"""

from collections.abc import Mapping

from app.domain.enums import StoerungStatus
from app.domain.rules import DomainError

MAX_TITEL = 200

TRANSITIONS: Mapping[StoerungStatus, frozenset[StoerungStatus]] = {
    StoerungStatus.OFFEN: frozenset({StoerungStatus.IN_ARBEIT, StoerungStatus.BEHOBEN}),
    StoerungStatus.IN_ARBEIT: frozenset({StoerungStatus.BEHOBEN}),
    StoerungStatus.BEHOBEN: frozenset(),
}


class UngueltigeStoermeldungError(DomainError):
    """Meldung oder Behebung unvollständig (422)."""


class StoerungStatusError(DomainError):
    """Übergang im aktuellen Status nicht möglich (409)."""


def nummer(jahr: int, lfd: int) -> str:
    """Lesbare Nummer, fortlaufend je Jahr, z. B. ``STM-2026-0012``."""
    return f"STM-{jahr}-{lfd:04d}"


def ensure_meldung(titel: str) -> None:
    if not titel.strip():
        raise UngueltigeStoermeldungError("Beschreiben Sie die Störung in einem Satz")
    if len(titel.strip()) > MAX_TITEL:
        raise UngueltigeStoermeldungError(f"Höchstens {MAX_TITEL} Zeichen")


def ensure_uebergang(alt: StoerungStatus, neu: StoerungStatus) -> None:
    if neu not in TRANSITIONS[alt]:
        if alt == StoerungStatus.BEHOBEN:
            raise StoerungStatusError("Die Störung ist bereits behoben")
        raise StoerungStatusError(f"Die Störung ist bereits {alt.value.replace('_', ' ')}")


def ensure_behebung(status: StoerungStatus, massnahme: str) -> None:
    ensure_uebergang(status, StoerungStatus.BEHOBEN)
    if not massnahme.strip():
        raise UngueltigeStoermeldungError("Halten Sie fest, was behoben wurde")
