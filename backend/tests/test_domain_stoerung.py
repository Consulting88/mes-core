# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Störmeldungen: Meldung, Annahme, Behebung."""

import pytest

from app.domain.enums import StoerungStatus
from app.domain.stoerung import (
    MAX_TITEL,
    StoerungStatusError,
    UngueltigeStoermeldungError,
    ensure_behebung,
    ensure_meldung,
    ensure_uebergang,
    nummer,
)

OFFEN, IN_ARBEIT, BEHOBEN = StoerungStatus


def test_number() -> None:
    assert nummer(2026, 12) == "STM-2026-0012"


@pytest.mark.parametrize("titel", ["  ", "x" * (MAX_TITEL + 1)])
def test_report_needs_short_title(titel: str) -> None:
    with pytest.raises(UngueltigeStoermeldungError):
        ensure_meldung(titel)


def test_report_ok() -> None:
    ensure_meldung("Förderband steht")


def test_accept_only_open() -> None:
    ensure_uebergang(OFFEN, IN_ARBEIT)
    with pytest.raises(StoerungStatusError, match="bereits in arbeit"):
        ensure_uebergang(IN_ARBEIT, IN_ARBEIT)
    with pytest.raises(StoerungStatusError, match="bereits behoben"):
        ensure_uebergang(BEHOBEN, IN_ARBEIT)


def test_fix_from_open_or_in_progress_with_action() -> None:
    ensure_behebung(OFFEN, "Sicherung getauscht")
    ensure_behebung(IN_ARBEIT, "Sicherung getauscht")
    with pytest.raises(UngueltigeStoermeldungError, match="was behoben wurde"):
        ensure_behebung(IN_ARBEIT, " ")
    with pytest.raises(StoerungStatusError, match="bereits behoben"):
        ensure_behebung(BEHOBEN, "x")
