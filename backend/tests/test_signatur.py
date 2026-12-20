# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regeln der elektronischen Signatur ohne Datenbank."""

import uuid
from dataclasses import replace

import pytest

from app.domain.signatur import (
    Anforderung,
    Anmeldung,
    SignaturUngueltigError,
    anmeldung_fruehestens_nach,
    pruefe_einloesung,
)

ANFORDERUNG = Anforderung(
    id=uuid.uuid4(),
    ausfuehrender_sub="sub-paula",
    bedeutung="Freigabe",
    anfrage_hash="abc",
    anmeldung_nach=1000,
    eingeloest=False,
)
ANMELDUNG = Anmeldung(sub="sub-quinn", auth_time=1001, nonce=str(ANFORDERUNG.id), acr="1")


def _pruefe(anforderung: Anforderung = ANFORDERUNG, anmeldung: Anmeldung = ANMELDUNG) -> None:
    pruefe_einloesung(
        anforderung,
        anmeldung,
        ausfuehrender_sub="sub-paula",
        bedeutung="Freigabe",
        anfrage_hash="abc",
    )


def test_fresh_login_for_this_request_is_accepted() -> None:
    _pruefe()


@pytest.mark.parametrize(
    ("anforderung", "anmeldung", "grund"),
    [
        (replace(ANFORDERUNG, eingeloest=True), ANMELDUNG, "verbraucht"),
        (replace(ANFORDERUNG, ausfuehrender_sub=None), ANMELDUNG, "anderen Benutzer"),
        (replace(ANFORDERUNG, bedeutung="Sperre"), ANMELDUNG, "Bedeutung „Sperre“"),
        (replace(ANFORDERUNG, anfrage_hash="xyz"), ANMELDUNG, "andere Anfrage"),
        (ANFORDERUNG, replace(ANMELDUNG, nonce=None), "gehört nicht"),
        (ANFORDERUNG, replace(ANMELDUNG, nonce=str(uuid.uuid4())), "gehört nicht"),
        (ANFORDERUNG, replace(ANMELDUNG, acr="0"), "kein Passwort"),
        (ANFORDERUNG, replace(ANMELDUNG, acr=None), "bestätigt keine"),
        (ANFORDERUNG, replace(ANMELDUNG, acr="2"), "bestätigt keine"),
        (ANFORDERUNG, replace(ANMELDUNG, auth_time=1000), "liegt vor"),
    ],
)
def test_everything_else_is_rejected(
    anforderung: Anforderung, anmeldung: Anmeldung, grund: str
) -> None:
    with pytest.raises(SignaturUngueltigError, match=grund):
        _pruefe(anforderung, anmeldung)


def test_session_login_one_second_ago_is_never_fresh() -> None:
    # Angemeldet um 999, Sitzungstoken von 999, Anforderung um 1000: Trotz 30 s Toleranz
    # zwischen den Uhren zählt die Anmeldung der laufenden Sitzung nicht.
    assert anmeldung_fruehestens_nach(1000, 30, sitzung_iat=999) == 999
    # Älteres Sitzungstoken oder Route ohne Anmeldung: Serveruhr mit Toleranz.
    assert anmeldung_fruehestens_nach(1000, 30, sitzung_iat=800) == 970
    assert anmeldung_fruehestens_nach(1000, 30, sitzung_iat=None) == 970
