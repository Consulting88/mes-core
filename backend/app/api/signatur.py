# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Elektronische Signatur zu einer Anfrage (Protokoll in ADR 0002).

Verlangt ein Plugin eine Signatur (HTTP 428), wiederholt der Client die Anfrage mit
``X-MES-Signatur`` (Access-Token einer frischen Anmeldung), ``X-MES-Signatur-Bedeutung`` und
``X-MES-Signatur-Kommentar`` (beide URL-kodiert). Diese Abhängigkeit prüft das Token und legt
die Signatur für die Schreib-Hooks bereit; was sie bedeutet, entscheidet das Plugin.
"""

import time
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Request, status

from app.api.errors import ProblemError
from app.api.security import get_token_verifier
from app.auth.oidc import InvalidTokenError, TokenVerifier, principal_from_claims
from app.plugins.typen import AKTUELLE_SIGNATUR, Signatur

HEADER = "X-MES-Signatur"


def _ungueltig(detail: str) -> ProblemError:
    return ProblemError(status.HTTP_403_FORBIDDEN, "Signatur ungültig", detail)


async def signatur_lesen(
    request: Request, verifier: Annotated[TokenVerifier, Depends(get_token_verifier)]
) -> None:
    token = request.headers.get(HEADER)
    if not token:
        return
    try:
        claims = await verifier.claims(token)
    except InvalidTokenError as exc:
        raise _ungueltig(str(exc)) from exc
    auth_time = claims.get("auth_time")
    if not isinstance(auth_time, int):
        raise _ungueltig("Token ohne Anmeldezeit (auth_time)")
    max_alter: int = request.app.state.settings.signatur_max_alter_s
    if time.time() - auth_time > max_alter:
        raise _ungueltig(f"Die Anmeldung für die Signatur ist älter als {max_alter} s")
    bedeutung = unquote(request.headers.get(f"{HEADER}-Bedeutung", "")).strip()
    if not bedeutung:
        raise _ungueltig(f"{HEADER}-Bedeutung fehlt")
    AKTUELLE_SIGNATUR.set(
        Signatur(
            unterzeichner=principal_from_claims(claims),
            bedeutung=bedeutung,
            kommentar=unquote(request.headers.get(f"{HEADER}-Kommentar", "")).strip(),
            angemeldet_um=datetime.fromtimestamp(auth_time, UTC),
            zeitpunkt=datetime.now(UTC),
        )
    )
