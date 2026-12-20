# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Elektronische Signatur zu einer Anfrage (Protokoll in ADR 0002).

Verlangt ein Plugin eine Signatur, antwortet der Server mit HTTP 428 und einer einmaligen
Signaturanforderung. Der Client meldet den Unterzeichner neu an (``prompt=login``, ``nonce`` =
ID der Anforderung) und wiederholt dieselbe Anfrage mit:

* ``X-MES-Signatur`` – Access-Token dieser Anmeldung (Unterzeichner und Rollen)
* ``X-MES-Signatur-Nachweis`` – ID-Token derselben Anmeldung (bestätigt die ``nonce``)
* ``X-MES-Signatur-Anforderung`` – ID der Anforderung
* ``X-MES-Signatur-Bedeutung`` und ``X-MES-Signatur-Kommentar`` (URL-kodiert)

Was die Signatur bedeutet und ob der Unterzeichner darf, entscheidet das Plugin.
"""

import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import unquote

from fastapi import Depends, Request
from starlette.datastructures import UploadFile

from app.api.deps import Sessionmaker
from app.api.security import get_token_verifier, oauth2_scheme, ungueltiges_token
from app.auth.oidc import InvalidTokenError, TokenVerifier, principal_from_claims
from app.config import Settings
from app.domain.signatur import Anmeldung, SignaturUngueltigError
from app.plugins.typen import AKTUELLE_SIGNATUR, Signatur
from app.services import signatur as service
from app.services.errors import SignaturErforderlich

HEADER = "X-MES-Signatur"
FORMULARE = ("multipart/form-data", "application/x-www-form-urlencoded")


async def _inhalt(request: Request) -> Any:
    """Gesendeter Inhalt. Formulare feldweise: Ihr Trenner wechselt bei jedem Senden."""
    if request.headers.get("Content-Type", "").split(";")[0].strip().lower() not in FORMULARE:
        return hashlib.sha256(await request.body()).hexdigest()
    felder: list[list[str | None]] = []
    for name, wert in (await request.form()).multi_items():
        if isinstance(wert, UploadFile):
            datei = hashlib.sha256(await wert.read()).hexdigest()
            await wert.seek(0)
            felder.append([name, wert.filename, wert.content_type, datei])
        else:
            felder.append([name, wert])
    return felder


async def _anfrage_hash(request: Request) -> str:
    """Wofür unterschrieben wird: Ziel, gelesene Version und Inhalt der Anfrage."""
    teile = [
        request.method,
        request.scope["path"],
        request.scope["query_string"].decode("latin-1"),
        request.headers.get("If-Match"),
        await _inhalt(request),
    ]
    return hashlib.sha256(json.dumps(teile).encode()).hexdigest()


async def _sitzung(request: Request, verifier: TokenVerifier) -> dict[str, Any]:
    """Claims des Ausführenden; leer bei Routen ohne Anmeldung."""
    token = await oauth2_scheme(request)
    if not token:
        return {}
    try:
        return await verifier.claims(token)
    except InvalidTokenError as exc:
        raise ungueltiges_token(exc) from exc


async def _anmeldung(
    request: Request, verifier: TokenVerifier, max_alter_s: int
) -> tuple[dict[str, Any], Anmeldung]:
    """Access- und ID-Token des Unterzeichners prüfen; beide müssen zusammengehören."""
    nachweis = request.headers.get(f"{HEADER}-Nachweis")
    if not nachweis:
        raise SignaturUngueltigError(
            f"{HEADER}-Nachweis fehlt – bitte die Oberfläche neu laden und erneut unterschreiben"
        )
    try:
        claims = await verifier.claims(request.headers[HEADER])
        id_claims = await verifier.claims(nachweis, audience=str(claims.get("azp")))
    except InvalidTokenError as exc:
        raise SignaturUngueltigError(str(exc)) from exc
    auth_time = claims.get("auth_time")
    if not isinstance(auth_time, int):
        raise SignaturUngueltigError("Token ohne Anmeldezeit (auth_time)")
    if (id_claims["sub"], id_claims.get("auth_time")) != (claims["sub"], auth_time):
        raise SignaturUngueltigError("Die Tokens der Signatur gehören nicht zusammen")
    if time.time() - auth_time > max_alter_s:
        raise SignaturUngueltigError(
            f"Die Anmeldung für die Signatur ist älter als {max_alter_s} s"
        )
    return claims, Anmeldung(
        sub=str(claims["sub"]),
        auth_time=auth_time,
        nonce=id_claims.get("nonce"),
        acr=id_claims.get("acr"),
    )


async def _einloesen(
    request: Request, verifier: TokenVerifier, sessionmaker: Sessionmaker, anfrage_hash: str
) -> Signatur | None:
    settings: Settings = request.app.state.settings
    claims, anmeldung = await _anmeldung(request, verifier, settings.signatur_max_alter_s)
    bedeutung = unquote(request.headers.get(f"{HEADER}-Bedeutung", "")).strip()
    if not bedeutung:
        raise SignaturUngueltigError(f"{HEADER}-Bedeutung fehlt")
    try:
        anforderung_id = uuid.UUID(request.headers.get(f"{HEADER}-Anforderung", ""))
    except ValueError as exc:
        raise SignaturUngueltigError(f"{HEADER}-Anforderung fehlt oder ist ungültig") from exc
    sitzung = await _sitzung(request, verifier)
    if not await service.einloesen(
        sessionmaker,
        anforderung_id,
        anmeldung,
        ausfuehrender_sub=sitzung.get("sub"),
        bedeutung=bedeutung,
        anfrage_hash=anfrage_hash,
        gueltig_s=settings.signatur_anforderung_gueltig_s,
    ):
        return None
    return Signatur(
        unterzeichner=principal_from_claims(claims),
        bedeutung=bedeutung,
        kommentar=unquote(request.headers.get(f"{HEADER}-Kommentar", "")).strip(),
        angemeldet_um=datetime.fromtimestamp(anmeldung.auth_time, UTC),
        zeitpunkt=datetime.now(UTC),
        anforderung_id=anforderung_id,
    )


async def signaturpflicht(
    request: Request,
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
    sessionmaker: Sessionmaker,
) -> AsyncIterator[None]:
    """Stellt eine mitgeschickte Signatur bereit; gibt beim 428 eine Anforderung aus.

    Ist die Anforderung abgelaufen, läuft die Anfrage ohne Signatur: Das Plugin verlangt sie
    dann erneut, und der Client bekommt eine neue Anforderung.
    """
    if request.method in ("GET", "HEAD", "OPTIONS") and not request.headers.get(HEADER):
        yield  # schreibt nichts
        return
    # Vor der Route: danach sind hochgeladene Dateien geschlossen.
    anfrage_hash = await _anfrage_hash(request)
    marke = None
    if request.headers.get(HEADER):
        signatur = await _einloesen(request, verifier, sessionmaker, anfrage_hash)
        if signatur is not None:
            marke = AKTUELLE_SIGNATUR.set(signatur)
    try:
        yield
    except SignaturErforderlich as exc:
        settings: Settings = request.app.state.settings
        sitzung = await _sitzung(request, verifier)
        exc.anforderung_id = await service.ausstellen(
            sessionmaker,
            ausfuehrender_sub=sitzung.get("sub"),
            sitzung_iat=sitzung.get("iat"),
            bedeutung=exc.bedeutung,
            anfrage_hash=anfrage_hash,
            uhren_toleranz_s=settings.oidc_leeway_s,
        )
        raise
    finally:
        if marke is not None:
            AKTUELLE_SIGNATUR.reset(marke)
