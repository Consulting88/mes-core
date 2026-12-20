# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Auftragsimport (CSV, REST, ERP), Auftragsliste, Freigabe."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Equipment,
    Event,
    ImportLauf,
    JobOrder,
    JobResponse,
    Material,
    OperationsDefinition,
    Stillstand,
)
from app.domain.auftrag import AuftragsZeile, ZeilenErgebnis, zaehle
from app.domain.enums import (
    EquipmentType,
    ImportErgebnis,
    ImportQuelle,
    JobOrderStatus,
    OperationsDefinitionStatus,
)
from app.domain.permissions import Principal
from app.domain.rules import ensure_job_order_transition
from app.integrations.erp import AuftragsQuelle
from app.services.common import (
    Sessionmaker,
    check_version,
    make_event,
    record_event,
    resolve_user_id,
    write,
)
from app.services.errors import NotFoundError

ZUORDENBAR = frozenset({EquipmentType.LINIE.value, EquipmentType.MASCHINE.value})
PROTOKOLLIERT = frozenset(
    {ImportErgebnis.AKTUALISIERT, ImportErgebnis.UEBERSPRUNGEN, ImportErgebnis.FEHLER}
)


@dataclass(frozen=True)
class ImportBericht:
    lauf_id: uuid.UUID | None
    probelauf: bool
    zaehler: dict[str, int]
    zeilen: list[ZeilenErgebnis]


@dataclass(frozen=True)
class AuftragUebersicht:
    auftrag: JobOrder
    material: Material
    rezeptur: OperationsDefinition
    equipment: Equipment | None


@dataclass
class _Kontext:
    """Alle Nachschlagedaten eines Imports – je Tabelle eine Abfrage statt einer pro Zeile."""

    materialien: dict[str, Material]
    freigegeben: dict[uuid.UUID, OperationsDefinition]
    equipment: dict[str, Equipment]
    vorhanden: dict[str, tuple[JobOrder, uuid.UUID]]
    """erp_nr → (Auftrag, material_id der gebundenen Rezeptur)."""


async def _lade_kontext(
    session: AsyncSession, zeilen: Sequence[AuftragsZeile], *, sperren: bool
) -> _Kontext:
    nummern = {z.material_nummer for z in zeilen}
    materialien = {
        m.nummer: m
        for m in await session.scalars(select(Material).where(Material.nummer.in_(nummern)))
    }
    freigegeben = {
        od.material_id: od
        for od in await session.scalars(
            select(OperationsDefinition).where(
                OperationsDefinition.material_id.in_([m.id for m in materialien.values()]),
                OperationsDefinition.status == OperationsDefinitionStatus.FREIGEGEBEN.value,
            )
        )
    }
    pfade = {z.linie for z in zeilen if z.linie}
    equipment = {
        e.uns_pfad: e
        for e in await session.scalars(select(Equipment).where(Equipment.uns_pfad.in_(pfade)))
    }
    query = (
        select(JobOrder, OperationsDefinition.material_id)
        .join(OperationsDefinition, OperationsDefinition.id == JobOrder.operations_definition_id)
        .where(JobOrder.erp_nr.in_({z.erp_nr for z in zeilen}))
    )
    if sperren:
        query = query.with_for_update(of=JobOrder)
    vorhanden = {jo.erp_nr: (jo, mid) for jo, mid in await session.execute(query)}
    return _Kontext(materialien, freigegeben, equipment, vorhanden)


def _pruefe(z: AuftragsZeile, ctx: _Kontext) -> tuple[Material, uuid.UUID | None] | str:
    """Prüft eine Zeile gegen die Stammdaten: (Material, equipment_id) oder Fehlertext."""
    if z.sollmenge <= 0:
        return "Menge muss größer als 0 sein"
    material = ctx.materialien.get(z.material_nummer)
    if material is None:
        return f"Material {z.material_nummer} ist unbekannt"
    if not material.aktiv:
        return f"Material {z.material_nummer} ist deaktiviert"
    if z.einheit.strip().lower() != material.einheit.lower():
        return f"Einheit {z.einheit or '(leer)'} passt nicht zum Material ({material.einheit})"
    if not z.linie:
        return material, None
    equipment = ctx.equipment.get(z.linie)
    if equipment is None:
        return f"Linie {z.linie} ist unbekannt"
    if not equipment.aktiv:
        return f"Linie {z.linie} ist deaktiviert"
    if equipment.typ not in ZUORDENBAR:
        return f"{z.linie} ist keine Linie oder Maschine"
    return material, equipment.id


async def import_zeilen(
    sessionmaker: Sessionmaker,
    principal: Principal,
    *,
    quelle: ImportQuelle,
    zeilen: Sequence[AuftragsZeile],
    vorab: Sequence[ZeilenErgebnis] = (),
    probelauf: bool = False,
    dateiname: str | None = None,
) -> ImportBericht:
    """Legt Aufträge an bzw. aktualisiert sie; mehrfacher Import erzeugt keine Dubletten.

    ``vorab`` sind Fehler, die schon beim Einlesen (z. B. CSV) erkannt wurden.
    Im Probelauf wird geprüft und klassifiziert, aber nichts gespeichert.
    """
    ergebnisse = list(vorab)
    async with write(sessionmaker, principal) as session:
        ctx = await _lade_kontext(session, zeilen, sperren=not probelauf)
        user_id = None if probelauf else await resolve_user_id(session, principal)
        gesehen: set[str] = set()
        events: list[Event] = []

        for z in zeilen:

            def ergebnis(art: ImportErgebnis, meldung: str = "", z: AuftragsZeile = z) -> None:
                ergebnisse.append(ZeilenErgebnis(z.zeile, z.erp_nr, art, meldung))

            if z.erp_nr in gesehen:
                ergebnis(ImportErgebnis.FEHLER, "Auftragsnummer mehrfach in dieser Lieferung")
                continue
            gesehen.add(z.erp_nr)

            geprueft = _pruefe(z, ctx)
            if isinstance(geprueft, str):
                ergebnis(ImportErgebnis.FEHLER, geprueft)
                continue
            material, equipment_id = geprueft

            if z.erp_nr in ctx.vorhanden:
                auftrag, material_id = ctx.vorhanden[z.erp_nr]
                if material_id != material.id:
                    ergebnis(
                        ImportErgebnis.FEHLER,
                        "Material weicht vom vorhandenen Auftrag ab – im ERP prüfen",
                    )
                    continue
                if auftrag.status != JobOrderStatus.ANGELEGT.value:
                    ergebnis(
                        ImportErgebnis.UEBERSPRUNGEN,
                        f"Auftrag ist bereits {auftrag.status} – Änderungen aus dem ERP "
                        "werden nicht übernommen",
                    )
                    continue
                aenderungen = {
                    k: v
                    for k, v in {
                        "sollmenge": z.sollmenge,
                        "termin": z.termin,
                        "equipment_id": equipment_id,
                    }.items()
                    if getattr(auftrag, k) != v
                    # Im Leitstand eingeplant: die Linie bestimmt die Planung, nicht das ERP.
                    and not (k == "equipment_id" and auftrag.reihenfolge is not None)
                }
                if not aenderungen:
                    ergebnis(ImportErgebnis.UNVERAENDERT)
                    continue
                ergebnis(ImportErgebnis.AKTUALISIERT, "geändert: " + ", ".join(sorted(aenderungen)))
                if not probelauf:
                    for key, value in aenderungen.items():
                        setattr(auftrag, key, value)
                    events.append(
                        make_event(
                            principal,
                            "auftrag.aktualisiert",
                            {"erp_nr": z.erp_nr, "quelle": quelle, "felder": sorted(aenderungen)},
                            user_id=user_id,
                            job_order_id=auftrag.id,
                            equipment_id=equipment_id,
                        )
                    )
                continue

            rezeptur = ctx.freigegeben.get(material.id)
            if rezeptur is None:
                ergebnis(
                    ImportErgebnis.FEHLER,
                    f"Keine freigegebene Rezeptur für Material {material.nummer}",
                )
                continue
            ergebnis(ImportErgebnis.ANGELEGT, f"Rezeptur Version {rezeptur.version_nr}")
            if not probelauf:
                auftrag = JobOrder(
                    id=uuid.uuid4(),
                    erp_nr=z.erp_nr,
                    sollmenge=z.sollmenge,
                    termin=z.termin,
                    status=JobOrderStatus.ANGELEGT.value,
                    # Die beim Import freigegebene Version wird fest gebunden.
                    operations_definition_id=rezeptur.id,
                    equipment_id=equipment_id,
                )
                session.add(auftrag)
                events.append(
                    make_event(
                        principal,
                        "auftrag.importiert",
                        {"erp_nr": z.erp_nr, "quelle": quelle, "rezeptur_id": rezeptur.id},
                        user_id=user_id,
                        job_order_id=auftrag.id,
                        equipment_id=equipment_id,
                    )
                )

        ergebnisse.sort(key=lambda e: e.zeile)
        zaehler = zaehle(e.ergebnis for e in ergebnisse)
        lauf_id = None
        if not probelauf:
            # Ohne ORM-Beziehung kennt SQLAlchemy die Abhängigkeit Event → Auftrag nicht:
            # erst die Aufträge schreiben, dann die Events (sonst verletzt der Fremdschlüssel).
            await session.flush()
            session.add_all(events)
            lauf = ImportLauf(
                id=uuid.uuid4(),
                quelle=quelle.value,
                benutzer=principal.username,
                dateiname=dateiname,
                zaehler=zaehler,
                meldungen=[
                    {
                        "zeile": e.zeile,
                        "erp_nr": e.erp_nr,
                        "ergebnis": e.ergebnis.value,
                        "meldung": e.meldung,
                    }
                    for e in ergebnisse
                    if e.ergebnis in PROTOKOLLIERT
                ],
            )
            session.add(lauf)
            lauf_id = lauf.id
    return ImportBericht(lauf_id, probelauf, zaehler, ergebnisse)


async def abrufen(
    sessionmaker: Sessionmaker,
    principal: Principal,
    quelle: AuftragsQuelle,
    *,
    probelauf: bool = False,
) -> ImportBericht:
    zeilen = await quelle.offene_auftraege()
    return await import_zeilen(
        sessionmaker,
        principal,
        quelle=ImportQuelle.ERP,
        zeilen=zeilen,
        probelauf=probelauf,
        dateiname=quelle.name,
    )


# ---------- Auftragsliste und Status ----------


def _uebersicht_query() -> Select[JobOrder, Material, OperationsDefinition, Equipment]:
    return (
        select(JobOrder, Material, OperationsDefinition, Equipment)
        .join(OperationsDefinition, OperationsDefinition.id == JobOrder.operations_definition_id)
        .join(Material, Material.id == OperationsDefinition.material_id)
        .outerjoin(Equipment, Equipment.id == JobOrder.equipment_id)
    )


async def list_auftraege(
    sessionmaker: Sessionmaker,
    *,
    status: JobOrderStatus | None,
    equipment_id: uuid.UUID | None,
    suche: str | None,
    limit: int,
    offset: int,
) -> tuple[list[AuftragUebersicht], int]:
    query = _uebersicht_query()
    if status is not None:
        query = query.where(JobOrder.status == status.value)
    if equipment_id is not None:
        query = query.where(JobOrder.equipment_id == equipment_id)
    if suche:
        pattern = f"%{suche}%"
        query = query.where(or_(JobOrder.erp_nr.ilike(pattern), Material.nummer.ilike(pattern)))
    async with sessionmaker() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await session.execute(
            query.order_by(JobOrder.termin.asc().nulls_last(), JobOrder.erp_nr)
            .limit(limit)
            .offset(offset)
        )
        return [AuftragUebersicht(*row) for row in rows], total


async def _uebersicht(session: AsyncSession, auftrag_id: uuid.UUID) -> AuftragUebersicht:
    row = (await session.execute(_uebersicht_query().where(JobOrder.id == auftrag_id))).first()
    if row is None:
        raise NotFoundError("Auftrag", auftrag_id)
    return AuftragUebersicht(*row)


async def get_auftrag(sessionmaker: Sessionmaker, auftrag_id: uuid.UUID) -> AuftragUebersicht:
    async with sessionmaker() as session:
        return await _uebersicht(session, auftrag_id)


async def _ausfuehrung_schliessen(session: AsyncSession, auftrag_id: uuid.UUID) -> None:
    """Abbruch nach dem Start: offenen Stillstand und Laufzeit beenden, damit die Linie frei ist.

    Ohne Endrückmeldung ans ERP: die gebuchten Mengen sind gemeldet, ob der Auftrag dort
    abgeschlossen wird, entscheidet die Planung.
    """
    for eintrag in (
        *await session.scalars(
            select(Stillstand).where(
                Stillstand.job_order_id == auftrag_id, Stillstand.ende.is_(None)
            )
        ),
        *await session.scalars(
            select(JobResponse).where(
                JobResponse.job_order_id == auftrag_id, JobResponse.ende.is_(None)
            )
        ),
    ):
        eintrag.ende = func.now()
    await session.flush()


async def statuswechsel(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    expected_version: int,
    ziel: JobOrderStatus,
) -> AuftragUebersicht:
    async with write(sessionmaker, principal) as session:
        auftrag = await session.get(JobOrder, auftrag_id, with_for_update=True)
        if auftrag is None:
            raise NotFoundError("Auftrag", auftrag_id)
        check_version(auftrag, expected_version)
        ensure_job_order_transition(JobOrderStatus(auftrag.status), ziel)
        if ziel is JobOrderStatus.ABGEBROCHEN:
            await _ausfuehrung_schliessen(session, auftrag.id)
        auftrag.status = ziel.value
        await session.flush()
        await session.refresh(auftrag)
        await record_event(
            session,
            principal,
            f"auftrag.{ziel.value}",
            {"erp_nr": auftrag.erp_nr},
            job_order_id=auftrag.id,
            equipment_id=auftrag.equipment_id,
        )
        return await _uebersicht(session, auftrag_id)


async def list_importe(sessionmaker: Sessionmaker, *, limit: int) -> list[ImportLauf]:
    async with sessionmaker() as session:
        return list(
            await session.scalars(
                select(ImportLauf).order_by(ImportLauf.zeitpunkt.desc()).limit(limit)
            )
        )
