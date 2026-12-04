# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abweichungen melden, bewerten und abschließen; Freigabesperre für Chargen."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Abweichung, Equipment, JobOrder, MaterialLot, SchrittQuittung
from app.domain.abweichung import (
    ensure_abschluss,
    ensure_meldung,
    nummer,
    status_nach_bewertung,
)
from app.domain.enums import AbweichungsKlasse, AbweichungsQuelle, AbweichungsStatus
from app.domain.permissions import Principal
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

_NUMMERN_SPERRE = "mes.abweichung.nummer"


@dataclass(frozen=True, slots=True)
class AbweichungAnsicht:
    abweichung: Abweichung
    erp_nr: str | None
    chargennr: str | None
    equipment: str | None
    """Bezeichnung des Equipments (Linie bzw. Maschine)."""
    schritt: int | None
    """Schritt der Quittung, bei Abweichungen aus einem Sollwert."""

    @property
    def nummer(self) -> str:
        return nummer(self.abweichung.jahr, self.abweichung.lfd)


def _ansicht_query() -> Any:
    return (
        select(
            Abweichung,
            JobOrder.erp_nr,
            MaterialLot.chargennr,
            Equipment.bezeichnung,
            SchrittQuittung.reihenfolge,
        )
        .outerjoin(JobOrder, JobOrder.id == Abweichung.job_order_id)
        .outerjoin(MaterialLot, MaterialLot.id == Abweichung.lot_id)
        .outerjoin(Equipment, Equipment.id == Abweichung.equipment_id)
        .outerjoin(SchrittQuittung, SchrittQuittung.id == Abweichung.schritt_quittung_id)
    )


def _zu_ansicht(row: Any) -> AbweichungAnsicht:
    a, erp_nr, chargennr, equipment, schritt = row
    return AbweichungAnsicht(a, erp_nr, chargennr, equipment, schritt)


async def _ansicht(session: AsyncSession, abweichung_id: uuid.UUID) -> AbweichungAnsicht:
    row = (await session.execute(_ansicht_query().where(Abweichung.id == abweichung_id))).first()
    if row is None:
        raise NotFoundError("Abweichung", abweichung_id)
    return _zu_ansicht(row)


def _offen() -> ColumnElement[bool]:
    return Abweichung.status != AbweichungsStatus.ABGESCHLOSSEN.value


def _betrifft_charge(lot_id: uuid.UUID, auftrag_id: uuid.UUID | None) -> ColumnElement[bool]:
    """Abweichungen zur Charge selbst oder zum Auftrag, der sie erzeugt hat."""
    if auftrag_id is None:
        return Abweichung.lot_id == lot_id
    return or_(Abweichung.lot_id == lot_id, Abweichung.job_order_id == auftrag_id)


def offene_je_charge() -> Any:
    """Korrelierte Unterabfrage: Anzahl offener Abweichungen einer ``MaterialLot``-Zeile."""
    return (
        select(func.count())
        .select_from(Abweichung)
        .where(
            _offen(),
            or_(
                Abweichung.lot_id == MaterialLot.id,
                Abweichung.job_order_id == MaterialLot.auftrag_id,
            ),
        )
        .correlate(MaterialLot)
        .scalar_subquery()
    )


async def offene_nummern(session: AsyncSession, lot: MaterialLot) -> list[str]:
    """Nummern der offenen Abweichungen, die die Freigabe der Charge sperren."""
    rows = await session.execute(
        select(Abweichung.jahr, Abweichung.lfd)
        .where(_offen(), _betrifft_charge(lot.id, lot.auftrag_id))
        .order_by(Abweichung.jahr, Abweichung.lfd)
    )
    return [nummer(jahr, lfd) for jahr, lfd in rows]


async def _naechste_nummer(session: AsyncSession) -> tuple[int, int]:
    """Laufende Nummer im Jahr; die Transaktionssperre verhindert doppelte Vergabe."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:name))"), {"name": _NUMMERN_SPERRE}
    )
    jahr = int(await session.scalar(select(func.extract("year", func.now()))) or 0)
    lfd = await session.scalar(
        select(func.coalesce(func.max(Abweichung.lfd), 0)).where(Abweichung.jahr == jahr)
    )
    return jahr, int(lfd or 0) + 1


async def anlegen(
    session: AsyncSession,
    principal: Principal,
    *,
    quelle: AbweichungsQuelle,
    titel: str,
    beschreibung: str,
    abweichung_id: uuid.UUID | None = None,
    auftrag: JobOrder | None = None,
    lot: MaterialLot | None = None,
    equipment_id: uuid.UUID | None = None,
    pruefung_id: uuid.UUID | None = None,
    schritt_quittung_id: uuid.UUID | None = None,
) -> Abweichung:
    """Abweichung in der laufenden Transaktion anlegen (auch für automatische Meldungen)."""
    ensure_meldung(titel, beschreibung)
    jahr, lfd = await _naechste_nummer(session)
    if equipment_id is None and auftrag is not None:
        equipment_id = auftrag.equipment_id
    abweichung = Abweichung(
        id=abweichung_id or uuid.uuid4(),
        jahr=jahr,
        lfd=lfd,
        titel=titel.strip(),
        beschreibung=beschreibung.strip(),
        quelle=quelle.value,
        status=AbweichungsStatus.OFFEN.value,
        job_order_id=auftrag.id if auftrag else None,
        lot_id=lot.id if lot else None,
        equipment_id=equipment_id,
        pruefung_id=pruefung_id,
        schritt_quittung_id=schritt_quittung_id,
        gemeldet_von=principal.username,
    )
    session.add(abweichung)
    await session.flush()
    await record_event(
        session,
        principal,
        "abweichung.gemeldet",
        {
            "id": abweichung.id,
            "nummer": nummer(jahr, lfd),
            "titel": abweichung.titel,
            "quelle": quelle.value,
            "erp_nr": auftrag.erp_nr if auftrag else None,
            "chargennr": lot.chargennr if lot else None,
            "pruefung": pruefung_id,
        },
        job_order_id=auftrag.id if auftrag else None,
        equipment_id=equipment_id,
    )
    return abweichung


async def melden(
    sm: Sessionmaker,
    principal: Principal,
    *,
    abweichung_id: uuid.UUID,
    titel: str,
    beschreibung: str,
    job_order_id: uuid.UUID | None,
    lot_id: uuid.UUID | None,
    equipment_id: uuid.UUID | None,
) -> AbweichungAnsicht:
    """Abweichung manuell melden (idempotent über ``abweichung_id``)."""
    async with write(sm, principal) as session:
        vorhanden = await session.get(Abweichung, abweichung_id)
        if vorhanden is not None:
            gleich = (
                vorhanden.quelle == AbweichungsQuelle.MANUELL.value
                and vorhanden.titel == titel.strip()
                and vorhanden.job_order_id == job_order_id
                and vorhanden.lot_id == lot_id
            )
            if not gleich:
                raise ConflictError(
                    "Diese Abweichungs-ID wurde bereits für eine andere Meldung verwendet"
                )
            return await _ansicht(session, abweichung_id)
        auftrag = await session.get(JobOrder, job_order_id) if job_order_id else None
        if job_order_id and auftrag is None:
            raise InvalidReferenceError(f"Auftrag {job_order_id} existiert nicht")
        lot = await session.get(MaterialLot, lot_id) if lot_id else None
        if lot_id and lot is None:
            raise InvalidReferenceError(f"Charge {lot_id} existiert nicht")
        if equipment_id and await session.get(Equipment, equipment_id) is None:
            raise InvalidReferenceError(f"Equipment {equipment_id} existiert nicht")
        await anlegen(
            session,
            principal,
            quelle=AbweichungsQuelle.MANUELL,
            titel=titel,
            beschreibung=beschreibung,
            abweichung_id=abweichung_id,
            auftrag=auftrag,
            lot=lot,
            equipment_id=equipment_id,
        )
        return await _ansicht(session, abweichung_id)


async def _gesperrt(
    session: AsyncSession, abweichung_id: uuid.UUID, expected_version: int
) -> Abweichung:
    abweichung = await session.get(Abweichung, abweichung_id, with_for_update=True)
    if abweichung is None:
        raise NotFoundError("Abweichung", abweichung_id)
    check_version(abweichung, expected_version)
    return abweichung


def _ort(a: Abweichung) -> dict[str, uuid.UUID | None]:
    return {"job_order_id": a.job_order_id, "equipment_id": a.equipment_id}


async def bewerten(
    sm: Sessionmaker,
    principal: Principal,
    abweichung_id: uuid.UUID,
    expected_version: int,
    *,
    klasse: AbweichungsKlasse | None = None,
    ursache: str | None = None,
    massnahme: str | None = None,
) -> AbweichungAnsicht:
    """Klassifizieren und Untersuchung festhalten; nimmt eine offene Abweichung auf."""
    async with write(sm, principal) as session:
        a = await _gesperrt(session, abweichung_id, expected_version)
        status = status_nach_bewertung(AbweichungsStatus(a.status))
        geaendert: dict[str, Any] = {}
        neu: dict[str, Any] = {"klasse": klasse, "ursache": ursache, "massnahme": massnahme}
        for feld, wert in neu.items():
            if wert is None:
                continue
            wert = wert.value if isinstance(wert, AbweichungsKlasse) else wert.strip()
            if getattr(a, feld) != wert:
                setattr(a, feld, wert)
                geaendert[feld] = wert
        if a.status != status.value:
            geaendert["status"] = status.value
            a.status = status.value
        if geaendert:
            await session.flush()
            await record_event(
                session,
                principal,
                "abweichung.bewertet",
                {"id": a.id, "nummer": nummer(a.jahr, a.lfd), **geaendert},
                **_ort(a),
            )
        return await _ansicht(session, abweichung_id)


async def abschliessen(
    sm: Sessionmaker,
    principal: Principal,
    abweichung_id: uuid.UUID,
    expected_version: int,
    *,
    klasse: AbweichungsKlasse,
    ursache: str,
    massnahme: str,
) -> AbweichungAnsicht:
    """Mit Klasse, Ursache und Maßnahme abschließen; danach unveränderlich."""
    async with write(sm, principal) as session:
        a = await _gesperrt(session, abweichung_id, expected_version)
        ensure_abschluss(AbweichungsStatus(a.status), klasse, ursache, massnahme)
        a.klasse = klasse.value
        a.ursache = ursache.strip()
        a.massnahme = massnahme.strip()
        a.status = AbweichungsStatus.ABGESCHLOSSEN.value
        a.abgeschlossen_von = principal.username
        a.abgeschlossen_am = func.now()
        await session.flush()
        await session.refresh(a)
        await record_event(
            session,
            principal,
            "abweichung.abgeschlossen",
            {
                "id": a.id,
                "nummer": nummer(a.jahr, a.lfd),
                "klasse": a.klasse,
                "ursache": a.ursache,
                "massnahme": a.massnahme,
                "lot_id": a.lot_id,
            },
            **_ort(a),
        )
        return await _ansicht(session, abweichung_id)


async def get_abweichung(sm: Sessionmaker, abweichung_id: uuid.UUID) -> AbweichungAnsicht:
    async with sm() as session:
        return await _ansicht(session, abweichung_id)


async def list_abweichungen(
    sm: Sessionmaker,
    *,
    status: Sequence[AbweichungsStatus] = (),
    klasse: AbweichungsKlasse | None = None,
    job_order_id: uuid.UUID | None = None,
    lot_id: uuid.UUID | None = None,
    limit: int,
    offset: int,
) -> tuple[list[AbweichungAnsicht], int]:
    """Neueste zuerst. ``lot_id`` liefert auch Abweichungen zum Auftrag einer Erzeugnis-Charge."""
    async with sm() as session:
        bedingungen: list[ColumnElement[bool]] = []
        if status:
            bedingungen.append(Abweichung.status.in_([s.value for s in status]))
        if klasse:
            bedingungen.append(Abweichung.klasse == klasse.value)
        if job_order_id:
            bedingungen.append(Abweichung.job_order_id == job_order_id)
        if lot_id:
            lot = await session.get(MaterialLot, lot_id)
            if lot is None:
                raise NotFoundError("Charge", lot_id)
            bedingungen.append(_betrifft_charge(lot.id, lot.auftrag_id))
        total = await session.scalar(
            select(func.count()).select_from(Abweichung).where(*bedingungen)
        )
        rows = await session.execute(
            _ansicht_query()
            .where(*bedingungen)
            .order_by(Abweichung.erstellt_am.desc(), Abweichung.jahr.desc(), Abweichung.lfd.desc())
            .limit(limit)
            .offset(offset)
        )
        return [_zu_ansicht(r) for r in rows], int(total or 0)
