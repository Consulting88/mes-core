# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signaturanforderungen ausgeben und genau einmal einlösen (ADR 0002)."""

import time
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import SignaturAnforderung
from app.domain.signatur import (
    Anforderung,
    Anmeldung,
    SignaturUngueltigError,
    anmeldung_fruehestens_nach,
    pruefe_einloesung,
)
from app.services.common import Sessionmaker

AUFBEWAHRUNG = timedelta(days=1)
"""Danach räumt die nächste Ausgabe auf; kein Token ist dann noch frisch genug zum Einlösen."""


async def ausstellen(
    sessionmaker: Sessionmaker,
    *,
    ausfuehrender_sub: str | None,
    sitzung_iat: int | None,
    bedeutung: str,
    anfrage_hash: str,
    uhren_toleranz_s: int,
) -> uuid.UUID:
    """Eigene Transaktion: Die der Anfrage ist mit dem 428 zurückgerollt."""
    anforderung_id = uuid.uuid4()
    async with sessionmaker.begin() as session:
        await session.execute(
            delete(SignaturAnforderung).where(
                SignaturAnforderung.ausgestellt_am < func.now() - AUFBEWAHRUNG
            )
        )
        session.add(
            SignaturAnforderung(
                id=anforderung_id,
                ausfuehrender_sub=ausfuehrender_sub,
                bedeutung=bedeutung,
                anfrage_hash=anfrage_hash,
                anmeldung_nach=anmeldung_fruehestens_nach(
                    int(time.time()), uhren_toleranz_s, sitzung_iat
                ),
            )
        )
    return anforderung_id


async def einloesen(
    sessionmaker: Sessionmaker,
    anforderung_id: uuid.UUID,
    anmeldung: Anmeldung,
    *,
    ausfuehrender_sub: str | None,
    bedeutung: str,
    anfrage_hash: str,
    gueltig_s: int,
) -> bool:
    """Verbraucht die Anforderung; ``False``, wenn es sie nicht (mehr) gibt.

    Läuft vor der signierten Änderung und wird mit ihr nicht zurückgenommen: Von gleichzeitigen
    Versuchen kommt so nur einer bis zur Änderung, auch in Plugin-Routen mit eigener
    Transaktion. Scheitert die Änderung, beginnt ein neuer Versuch mit einer neuen Anforderung.
    """
    gueltig_ab = func.now() - timedelta(seconds=gueltig_s)
    try:
        async with sessionmaker.begin() as session:
            zeile = await session.scalar(
                select(SignaturAnforderung)
                .where(
                    SignaturAnforderung.id == anforderung_id,
                    SignaturAnforderung.ausgestellt_am >= gueltig_ab,
                )
                .with_for_update()
            )
            if zeile is None:
                return False
            pruefe_einloesung(
                Anforderung(
                    id=zeile.id,
                    ausfuehrender_sub=zeile.ausfuehrender_sub,
                    bedeutung=zeile.bedeutung,
                    anfrage_hash=zeile.anfrage_hash,
                    anmeldung_nach=zeile.anmeldung_nach,
                    eingeloest=zeile.eingeloest_am is not None,
                ),
                anmeldung,
                ausfuehrender_sub=ausfuehrender_sub,
                bedeutung=bedeutung,
                anfrage_hash=anfrage_hash,
            )
            zeile.eingeloest_am = func.now()
            zeile.unterzeichner_sub = anmeldung.sub
            zeile.auth_time = anmeldung.auth_time
    except IntegrityError as exc:  # uq_signatur_anforderung_unterzeichner_sub_auth_time
        raise SignaturUngueltigError(
            "Diese Anmeldung wurde schon für eine andere Unterschrift verwendet"
        ) from exc
    return True
