# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Vormerken in der Outbox (in der Buchungstransaktion) und Zustellen."""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models import (
    ErpRueckmeldung,
    JobOrder,
    JobResponse,
    Material,
    MaterialLot,
    OperationsDefinition,
    Stillstand,
    Stillstandsgrund,
)
from app.domain import erp_rueckmeldung as erp
from app.domain.enums import RueckmeldeArt, RueckmeldeStatus
from app.domain.permissions import Principal
from app.integrations.erp import ErpFehler, RueckmeldeZiel
from app.services.common import Sessionmaker, record_event, write
from app.services.errors import ConflictError, NotFoundError

logger = logging.getLogger(__name__)


async def _vormerken(
    session: AsyncSession,
    auftrag: JobOrder,
    art: RueckmeldeArt,
    schluessel: str,
    payload: dict[str, Any],
) -> None:
    session.add(
        ErpRueckmeldung(schluessel=schluessel, job_order_id=auftrag.id, art=art, payload=payload)
    )
    await session.flush()


async def _erzeugnis_einheit(session: AsyncSession, auftrag: JobOrder) -> str:
    einheit = await session.execute(
        select(Material.einheit)
        .join(OperationsDefinition, OperationsDefinition.material_id == Material.id)
        .where(OperationsDefinition.id == auftrag.operations_definition_id)
    )
    return einheit.scalar_one()


async def menge(
    session: AsyncSession,
    auftrag: JobOrder,
    buchung_id: uuid.UUID,
    menge: Decimal,
    ausschuss: Decimal,
) -> None:
    payload = erp.menge_payload(
        auftrag.erp_nr, menge, ausschuss, await _erzeugnis_einheit(session, auftrag)
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.MENGE, erp.schluessel_buchung(buchung_id), payload
    )


async def verbrauch(
    session: AsyncSession,
    auftrag: JobOrder,
    buchung_id: uuid.UUID,
    lot: MaterialLot,
    menge: Decimal,
) -> None:
    material = await session.get_one(Material, lot.material_id)
    payload = erp.verbrauch_payload(
        auftrag.erp_nr, material.nummer, lot.chargennr, menge, material.einheit
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.VERBRAUCH, erp.schluessel_buchung(buchung_id), payload
    )


async def abschluss(session: AsyncSession, auftrag: JobOrder, rueckmeldung: JobResponse) -> None:
    """Endrückmeldung; ``rueckmeldung.ende`` muss gesetzt sein."""
    if rueckmeldung.ende is None:
        raise ValueError("Endrückmeldung ohne Ende")
    zeilen = await session.execute(
        select(Stillstand.beginn, Stillstand.ende, Stillstandsgrund.geplant)
        .join(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
        .where(Stillstand.job_order_id == auftrag.id)
    )
    payload = erp.abschluss_payload(
        auftrag.erp_nr,
        istmenge=rueckmeldung.istmenge,
        ausschuss=rueckmeldung.ausschuss,
        einheit=await _erzeugnis_einheit(session, auftrag),
        start=rueckmeldung.start,
        ende=rueckmeldung.ende,
        unterbrechungen=[erp.Unterbrechung(b, e, g) for b, e, g in zeilen.all()],
    )
    await _vormerken(
        session, auftrag, RueckmeldeArt.ABSCHLUSS, erp.schluessel_abschluss(auftrag.id), payload
    )


# ---------- Zustellung ----------

ZUSTELLBAR = (
    RueckmeldeStatus.OFFEN.value,
    RueckmeldeStatus.FEHLER.value,
    RueckmeldeStatus.UNKLAR.value,
)

GLEICHER_ANFANG = 20
"""So viele Zeichen des Schlüssels trägt jeder ERP-Belegtext mindestens (SAP: 25 bzw. 40)."""


def _faellig() -> Any:
    """Fällige Einträge; je Auftrag nur der älteste noch nicht gesendete (Reihenfolge)."""
    return select(ErpRueckmeldung).where(
        ErpRueckmeldung.status.in_(ZUSTELLBAR),
        ErpRueckmeldung.naechster_versuch <= func.now(),
        ~_vorgaenger_offen(),
    )


async def zustellen(
    sessionmaker: Sessionmaker,
    ziel: RueckmeldeZiel,
    principal: Principal,
    *,
    max_versuche: int,
    batch: int = 20,
) -> int:
    """Ein Durchgang: fällige Rückmeldungen senden bzw. im ERP suchen. Liefert deren Zahl."""
    async with sessionmaker() as session:
        faellig = list(
            await session.scalars(
                _faellig()
                .with_only_columns(ErpRueckmeldung.id)
                .order_by(ErpRueckmeldung.nr)
                .limit(batch)
            )
        )
    bearbeitet = 0
    for rueckmeldung_id in faellig:
        async with _sperre(sessionmaker, rueckmeldung_id) as frei:
            if frei and await _eine_zustellen(
                sessionmaker, ziel, principal, rueckmeldung_id, max_versuche
            ):
                bearbeitet += 1
    return bearbeitet


@asynccontextmanager
async def _sperre(sessionmaker: Sessionmaker, rueckmeldung_id: uuid.UUID) -> AsyncIterator[bool]:
    """Hält andere Worker von dem Eintrag fern, bis sein Versuch abgeschlossen ist.

    Eine Zeilensperre reicht nicht: Sie endet mit dem Commit, der die begonnene Buchung schon vor
    dem Senden festhält. Die Sperre liegt deshalb in einer eigenen Transaktion; stirbt der
    Prozess, gibt PostgreSQL sie frei. Geht sie vorzeitig verloren, sucht der nächste Worker nur:
    Gegen Doppelbuchungen schützt ``buchung_begonnen_am``.
    """
    async with sessionmaker() as session, session.begin():
        name = func.hashtextextended(f"erp_rueckmeldung:{rueckmeldung_id}", 0)
        yield bool(await session.scalar(select(func.pg_try_advisory_xact_lock(name))))


async def _eine_zustellen(
    sessionmaker: Sessionmaker,
    ziel: RueckmeldeZiel,
    principal: Principal,
    rueckmeldung_id: uuid.UUID,
    max_versuche: int,
) -> bool:
    """Erst suchen, dann buchen. Jeder Schritt ist committet, bevor der nächste beginnt."""
    async with sessionmaker() as session, session.begin():
        # Neu lesen: Vor der Sperre kann ein anderer Worker fertig geworden sein.
        e: ErpRueckmeldung | None = await session.scalar(
            _faellig().where(ErpRueckmeldung.id == rueckmeldung_id).with_for_update()
        )
        if e is None:
            return False
        begonnen = e.buchung_begonnen_am
        if begonnen is None:
            e.versuche += 1
    zustellung = erp.Zustellung(e.schluessel, e.art, e.payload, e.angelegt_am)
    ergebnis = _Ergebnis(sessionmaker, principal, rueckmeldung_id, max_versuche)

    try:
        beleg = await ziel.suchen(zustellung)
    except Exception as exc:
        if begonnen is None:
            await ergebnis.gescheitert(begonnen, exc)
        else:
            await ergebnis.unklar(begonnen, f"Suche im ERP gescheitert: {erp.fehlertext(exc)}")
        return True
    if beleg is not None:
        await ergebnis.gefunden(begonnen, beleg)
        return True
    if begonnen is not None:
        await ergebnis.unklar(begonnen, "Im ERP bisher kein Beleg mit diesem Schlüssel gefunden")
        return True

    begonnen = await ergebnis.buchung_beginnen()
    if begonnen is None:
        return True
    try:
        beleg = await ziel.buchen(zustellung)
    except ErpFehler as exc:
        await ergebnis.gescheitert(begonnen, exc)
    except Exception as exc:
        await ergebnis.unklar(begonnen, erp.fehlertext(exc))
    else:
        await ergebnis.gesendet(begonnen, beleg)
    return True


@dataclass(frozen=True)
class _Ergebnis:
    """Schreibt den Stand eines Versuchs, jeweils in einer eigenen Transaktion.

    ``begonnen`` ist der beim Versuch bekannte Wert von ``buchung_begonnen_am``. Weicht er ab,
    wurde inzwischen von Hand entschieden (oder die Sperre ging verloren): nichts überschreiben.
    """

    sessionmaker: Sessionmaker
    principal: Principal
    rueckmeldung_id: uuid.UUID
    max_versuche: int

    @asynccontextmanager
    async def _eintrag(
        self, begonnen: datetime | None
    ) -> AsyncIterator[tuple[AsyncSession, ErpRueckmeldung | None]]:
        async with self.sessionmaker() as session, session.begin():
            r = await session.get_one(ErpRueckmeldung, self.rueckmeldung_id, with_for_update=True)
            if r.buchung_begonnen_am == begonnen and r.status in ZUSTELLBAR:
                yield session, r
            else:
                logger.warning("ERP-Rückmeldung %s: inzwischen anders entschieden", r.schluessel)
                yield session, None

    async def buchung_beginnen(self) -> datetime | None:
        """Vor dem Senden: Ab dem Commit gilt der Ausgang als unklar, bis er feststeht."""
        async with self._eintrag(None) as (_, r):
            if r is None:
                return None
            r.buchung_begonnen_am = begonnen = datetime.now(UTC)
        return begonnen

    async def gesendet(self, begonnen: datetime | None, beleg: str) -> None:
        async with self._eintrag(begonnen) as (_, r):
            if r is None:
                logger.error("ERP-Beleg %s zu %s nicht vermerkt", beleg, self.rueckmeldung_id)
                return
            r.status = RueckmeldeStatus.GESENDET
            r.erp_beleg = beleg
            r.gesendet_am = func.now()
            r.letzter_fehler = None
            r.buchung_begonnen_am = None

    async def gefunden(self, begonnen: datetime | None, beleg: str) -> None:
        """Treffer der Suche. Im Materialbeleg ist der Schlüssel auf 25 Zeichen gekürzt: Beginnt
        eine andere Verbrauchsbuchung gleich, kann der Beleg auch ihr gehören, egal wie weit sie
        ist. Dann entscheidet ein Mensch."""
        async with self.sessionmaker() as session:
            fremd = await session.scalar(
                select(ErpRueckmeldung.schluessel)
                .join(aktuell := aliased(ErpRueckmeldung), aktuell.id == self.rueckmeldung_id)
                .where(
                    ErpRueckmeldung.id != aktuell.id,
                    ErpRueckmeldung.art == aktuell.art,
                    or_(
                        ErpRueckmeldung.art == RueckmeldeArt.VERBRAUCH.value,
                        ErpRueckmeldung.erp_beleg == beleg,
                    ),
                    # Die Nummer allein genügt nicht: Zum Materialbeleg gehört in SAP das Jahr.
                    func.left(ErpRueckmeldung.schluessel, GLEICHER_ANFANG)
                    == func.left(aktuell.schluessel, GLEICHER_ANFANG),
                )
                .limit(1)
            )
        if fremd is None:
            await self.gesendet(begonnen, beleg)
            return
        await self.unklar(
            begonnen,
            f"Der im ERP gefundene Beleg {beleg} kann auch zur Rückmeldung {fremd} gehören, der "
            "Belegtext ist gleich. Bitte Auftrag, Material und Menge im ERP vergleichen, eine "
            "fehlende Buchung dort von Hand nachholen und hier die Belegnummer eintragen",
        )

    async def gescheitert(self, begonnen: datetime | None, exc: Exception) -> None:
        """Sicher nicht gebucht: später erneut versuchen oder nach ``max_versuche`` aufgeben."""
        async with self._eintrag(begonnen) as (session, r):
            if r is None:
                return
            r.buchung_begonnen_am = None
            r.letzter_fehler = erp.fehlertext(exc)
            r.naechster_versuch = func.now() + erp.naechster_versuch_in(r.versuche)
            if r.versuche >= self.max_versuche:
                r.status = RueckmeldeStatus.AUFGEGEBEN
                await self._event(session, r, "erp_rueckmeldung.aufgegeben")
                logger.error("ERP-Rückmeldung %s aufgegeben: %s", r.schluessel, exc)
            else:
                r.status = RueckmeldeStatus.FEHLER
                logger.warning("ERP-Rückmeldung %s fehlgeschlagen: %s", r.schluessel, exc)

    async def unklar(self, begonnen: datetime | None, fehler: str) -> None:
        """Nicht erneut buchen, nur weiter suchen, bis ein Mensch entscheidet."""
        jetzt = datetime.now(UTC)
        async with self._eintrag(begonnen) as (session, r):
            if r is None:
                return
            r.buchung_begonnen_am = begonnen or jetzt
            r.letzter_fehler = fehler[: erp.FEHLERTEXT_MAX]
            r.naechster_versuch = func.now() + erp.naechste_suche_in(jetzt - r.buchung_begonnen_am)
            if r.status != RueckmeldeStatus.UNKLAR:
                r.status = RueckmeldeStatus.UNKLAR
                await self._event(session, r, "erp_rueckmeldung.unklar")
                logger.error("ERP-Rückmeldung %s: Ausgang unklar: %s", r.schluessel, fehler)

    async def _event(self, session: AsyncSession, r: ErpRueckmeldung, typ: str) -> None:
        await record_event(
            session,
            self.principal,
            typ,
            {"schluessel": r.schluessel, "art": r.art, "fehler": r.letzter_fehler},
            job_order_id=r.job_order_id,
        )


# ---------- Einsicht, erneut senden und Entscheidung von Hand ----------


@dataclass(frozen=True)
class Eintrag:
    rueckmeldung: ErpRueckmeldung
    erp_nr: str
    wartet: bool
    """Ein älterer Eintrag desselben Auftrags ist noch nicht gesendet."""


def _vorgaenger_offen() -> Any:
    frueher = aliased(ErpRueckmeldung)
    return (
        select(frueher.id)
        .where(
            frueher.job_order_id == ErpRueckmeldung.job_order_id,
            frueher.nr < ErpRueckmeldung.nr,
            frueher.status != RueckmeldeStatus.GESENDET.value,
        )
        .exists()
    )


def _eintrag_query() -> Any:
    return select(ErpRueckmeldung, JobOrder.erp_nr, _vorgaenger_offen()).join(
        JobOrder, JobOrder.id == ErpRueckmeldung.job_order_id
    )


async def liste(
    sessionmaker: Sessionmaker,
    *,
    status: RueckmeldeStatus | None,
    art: RueckmeldeArt | None,
    suche: str | None,
    limit: int,
    offset: int,
) -> tuple[list[Eintrag], int]:
    bedingungen = []
    if status:
        bedingungen.append(ErpRueckmeldung.status == status.value)
    if art:
        bedingungen.append(ErpRueckmeldung.art == art.value)
    if suche:
        bedingungen.append(JobOrder.erp_nr.ilike(f"%{suche.strip()}%"))
    async with sessionmaker() as session:
        total = await session.scalar(
            select(func.count())
            .select_from(ErpRueckmeldung)
            .join(JobOrder, JobOrder.id == ErpRueckmeldung.job_order_id)
            .where(*bedingungen)
        )
        rows = await session.execute(
            _eintrag_query()
            .where(*bedingungen)
            .order_by(ErpRueckmeldung.nr.desc())
            .limit(limit)
            .offset(offset)
        )
        return [Eintrag(r, nr, w) for r, nr, w in rows.all()], total or 0


async def zusammenfassung(sessionmaker: Sessionmaker) -> dict[str, int]:
    async with sessionmaker() as session:
        rows = await session.execute(
            select(ErpRueckmeldung.status, func.count()).group_by(ErpRueckmeldung.status)
        )
        zaehler = {s.value: 0 for s in RueckmeldeStatus}
        zaehler.update({status: anzahl for status, anzahl in rows.all()})
        return zaehler


async def _eintrag(session: AsyncSession, rueckmeldung_id: uuid.UUID) -> Eintrag:
    row = (
        await session.execute(_eintrag_query().where(ErpRueckmeldung.id == rueckmeldung_id))
    ).one_or_none()
    if row is None:
        raise NotFoundError("ERP-Rückmeldung", rueckmeldung_id)
    return Eintrag(*row)


async def erneut_senden(
    sessionmaker: Sessionmaker, principal: Principal, rueckmeldung_id: uuid.UUID
) -> Eintrag:
    """Setzt eine gescheiterte Rückmeldung zurück; der Worker sendet sie beim nächsten Lauf."""
    async with write(sessionmaker, principal) as session:
        r = await session.get(ErpRueckmeldung, rueckmeldung_id, with_for_update=True)
        if r is None:
            raise NotFoundError("ERP-Rückmeldung", rueckmeldung_id)
        if r.status not in (RueckmeldeStatus.FEHLER, RueckmeldeStatus.AUFGEGEBEN):
            raise ConflictError("Nur fehlgeschlagene Rückmeldungen können erneut gesendet werden")
        if r.buchung_begonnen_am is not None:
            raise ConflictError("Diese Rückmeldung wird gerade gesendet")
        await record_event(
            session,
            principal,
            "erp_rueckmeldung.erneut_gesendet",
            {"schluessel": r.schluessel, "art": r.art, "versuche": r.versuche},
            job_order_id=r.job_order_id,
        )
        r.status = RueckmeldeStatus.OFFEN
        r.versuche = 0
        r.naechster_versuch = func.now()
        await session.flush()
        session.expire(r)
        return await _eintrag(session, rueckmeldung_id)


async def _unklare(session: AsyncSession, rueckmeldung_id: uuid.UUID) -> ErpRueckmeldung:
    r = await session.get(ErpRueckmeldung, rueckmeldung_id, with_for_update=True)
    if r is None:
        raise NotFoundError("ERP-Rückmeldung", rueckmeldung_id)
    if r.status != RueckmeldeStatus.UNKLAR:
        raise ConflictError("Der Ausgang dieser Rückmeldung ist nicht (mehr) unklar")
    return r


async def als_gebucht_melden(
    sessionmaker: Sessionmaker, principal: Principal, rueckmeldung_id: uuid.UUID, beleg: str
) -> Eintrag:
    """Unklarer Ausgang, im ERP geprüft: Der Beleg ist da. Nachfolger werden wieder gesendet."""
    async with write(sessionmaker, principal) as session:
        r = await _unklare(session, rueckmeldung_id)
        vergeben = await session.scalar(
            select(ErpRueckmeldung.schluessel)
            .where(
                ErpRueckmeldung.id != r.id,
                ErpRueckmeldung.art == r.art,
                ErpRueckmeldung.erp_beleg == beleg,
            )
            .limit(1)
        )
        if vergeben is not None:
            raise ConflictError(
                f"Beleg {beleg} ist schon bei der Rückmeldung {vergeben} eingetragen. Ist es ein "
                "anderer Beleg oder eine andere Position, bitte Jahr oder Position anhängen"
            )
        await record_event(
            session,
            principal,
            "erp_rueckmeldung.als_gebucht_gemeldet",
            {
                "schluessel": r.schluessel,
                "art": r.art,
                "beleg": beleg,
                "buchung_begonnen_am": r.buchung_begonnen_am,
            },
            job_order_id=r.job_order_id,
        )
        r.status = RueckmeldeStatus.GESENDET
        r.erp_beleg = beleg
        r.gesendet_am = func.now()
        r.letzter_fehler = None
        r.buchung_begonnen_am = None
        await session.flush()
        session.expire(r)
        return await _eintrag(session, rueckmeldung_id)


async def als_nicht_gebucht_melden(
    sessionmaker: Sessionmaker,
    principal: Principal,
    rueckmeldung_id: uuid.UUID,
    *,
    wartezeit: timedelta,
) -> Eintrag:
    """Unklarer Ausgang, im ERP geprüft: kein Beleg. Der Worker sucht noch einmal und bucht dann.

    Erst ``wartezeit`` nach Beginn der Buchung, weil das ERP sie so lange noch ausführen könnte.
    """
    async with write(sessionmaker, principal) as session:
        r = await _unklare(session, rueckmeldung_id)
        if r.buchung_begonnen_am and datetime.now(UTC) < r.buchung_begonnen_am + wartezeit:
            raise ConflictError(
                "Das ERP könnte die Buchung noch ausführen. „Nicht gebucht“ geht erst "
                f"{wartezeit.total_seconds() / 60:.0f} Minuten nach ihrem Beginn"
            )
        await record_event(
            session,
            principal,
            "erp_rueckmeldung.als_nicht_gebucht_gemeldet",
            {
                "schluessel": r.schluessel,
                "art": r.art,
                "versuche": r.versuche,
                "buchung_begonnen_am": r.buchung_begonnen_am,
            },
            job_order_id=r.job_order_id,
        )
        r.status = RueckmeldeStatus.OFFEN
        r.versuche = 0
        r.naechster_versuch = func.now()
        r.buchung_begonnen_am = None
        await session.flush()
        session.expire(r)
        return await _eintrag(session, rueckmeldung_id)
