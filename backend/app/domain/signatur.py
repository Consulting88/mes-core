# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regeln der elektronischen Signatur: eine Passworteingabe, eine Unterschrift (ADR 0002).

Der Server gibt je verlangter Unterschrift eine Anforderung aus. Ihre zufällige ID ist die
``nonce`` der Anmeldung; der Identity Provider bestätigt sie im ID-Token. Damit steht ohne
Uhrenvergleich fest, dass die Anmeldung nach der Anforderung und für sie begonnen hat.
"""

import uuid
from dataclasses import dataclass

from app.domain.rules import DomainError

ACR_MIT_PASSWORT = "1"
"""OpenID Connect Core, ``acr``: nur über die laufende Sitzung, ohne Eingabe des Benutzers."""


class SignaturUngueltigError(DomainError):
    """Die Signatur gilt nicht für diese Anfrage (403)."""


@dataclass(frozen=True, slots=True)
class Anforderung:
    id: uuid.UUID
    ausfuehrender_sub: str | None
    bedeutung: str
    anfrage_hash: str
    anmeldung_nach: int
    """Unix-Zeit, nach der die Anmeldung liegen muss."""
    eingeloest: bool


@dataclass(frozen=True, slots=True)
class Anmeldung:
    """Anmeldung des Unterzeichners aus den geprüften Tokens."""

    sub: str
    auth_time: int
    nonce: str | None
    acr: str | None


def anmeldung_fruehestens_nach(jetzt: int, uhren_toleranz_s: int, sitzung_iat: int | None) -> int:
    """Untergrenze für ``auth_time``: spätester Zeitpunkt, der sicher vor der Anforderung liegt.

    Das Sitzungstoken kommt von derselben Uhr wie ``auth_time`` und braucht keine Toleranz: Die
    Anmeldung der laufenden Sitzung liegt nie nach dessen Ausstellung.
    """
    nach_serveruhr = jetzt - uhren_toleranz_s
    return nach_serveruhr if sitzung_iat is None else max(nach_serveruhr, sitzung_iat)


def pruefe_einloesung(
    anforderung: Anforderung,
    anmeldung: Anmeldung,
    *,
    ausfuehrender_sub: str | None,
    bedeutung: str,
    anfrage_hash: str,
) -> None:
    if anforderung.eingeloest:
        raise SignaturUngueltigError("Die Signaturanforderung ist bereits verbraucht")
    if anforderung.ausfuehrender_sub != ausfuehrender_sub:
        raise SignaturUngueltigError("Die Signaturanforderung gehört zu einem anderen Benutzer")
    if anforderung.bedeutung != bedeutung:
        raise SignaturUngueltigError(
            f"Die Signaturanforderung gilt für die Bedeutung „{anforderung.bedeutung}“"
        )
    if anforderung.anfrage_hash != anfrage_hash:
        raise SignaturUngueltigError("Die Signaturanforderung gilt für eine andere Anfrage")
    if anmeldung.nonce != str(anforderung.id):
        raise SignaturUngueltigError("Die Anmeldung gehört nicht zu dieser Signaturanforderung")
    if anmeldung.acr != ACR_MIT_PASSWORT:
        raise SignaturUngueltigError(
            "Für die Signatur wurde kein Passwort eingegeben (laufende Sitzung verwendet)"
            if anmeldung.acr == "0"
            else "Die Anmeldung bestätigt keine Passworteingabe (acr fehlt oder ist unbekannt)"
        )
    if anmeldung.auth_time <= anforderung.anmeldung_nach:
        raise SignaturUngueltigError(
            "Die Anmeldung für die Signatur liegt vor der Signaturanforderung"
        )
