# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Qualitätsmanagement (Prüfpläne, Prüfungen, Regelkarte)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    JobOrder,
    JobResponse,
    Material,
    MaterialLot,
    OperationsDefinition,
    Pruefmerkmal,
    Pruefplan,
    Pruefung,
    PruefungMerkmal,
)
from app.domain.abweichung import (
    beschreibung,
    titel_pruefung,
    zeile_attributiv,
    zeile_messwerte,
)
from app.domain.enums import (
    AbweichungsQuelle,
    JobOrderStatus,
    LotStatus,
    MerkmalArt,
    PruefAnlass,
)
from app.domain.permissions import Principal
from app.domain.qm import (
    Eingabe,
    Merkmal,
    Regelkarte,
    ensure_pruefplan,
    faellige_pruefungen,
    pruefung_bewerten,
    regelkarte,
)
from app.services import abweichungen
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError


@dataclass(frozen=True, slots=True)
class PlanMitMerkmalen:
    plan: Pruefplan
    material: Material
    merkmale: list[Pruefmerkmal]


def merkmal_von(m: Pruefmerkmal) -> Merkmal:
    return Merkmal(
        name=m.name,
        art=MerkmalArt(m.art),
        einheit=m.einheit,
        sollwert=m.sollwert,
        toleranz_min=m.toleranz_min,
        toleranz_max=m.toleranz_max,
        stichprobe=m.stichprobe,
    )


async def _laden(
    session: AsyncSession, plaene: Sequence[tuple[Pruefplan, Material]]
) -> list[PlanMitMerkmalen]:
    ids = [p.id for p, _ in plaene]
    merkmale: dict[uuid.UUID, list[Pruefmerkmal]] = {i: [] for i in ids}
    if ids:
        for m in await session.scalars(
            select(Pruefmerkmal)
            .where(Pruefmerkmal.pruefplan_id.in_(ids))
            .order_by(Pruefmerkmal.reihenfolge)
        ):
            merkmale[m.pruefplan_id].append(m)
    return [PlanMitMerkmalen(p, mat, merkmale[p.id]) for p, mat in plaene]


async def list_pruefplaene(
    sm: Sessionmaker,
    *,
    material_id: uuid.UUID | None = None,
    anlass: PruefAnlass | None = None,
    aktiv: bool | None = None,
) -> list[PlanMitMerkmalen]:
    query = select(Pruefplan, Material).join(Material, Material.id == Pruefplan.material_id)
    if material_id:
        query = query.where(Pruefplan.material_id == material_id)
    if anlass:
        query = query.where(Pruefplan.anlass == anlass.value)
    if aktiv is not None:
        query = query.where(Pruefplan.aktiv == aktiv)
    async with sm() as session:
        rows = (await session.execute(query.order_by(Material.nummer, Pruefplan.anlass))).all()
        return await _laden(session, [(p, m) for p, m in rows])


async def _plan(session: AsyncSession, plan_id: uuid.UUID) -> PlanMitMerkmalen:
    row = (
        await session.execute(
            select(Pruefplan, Material)
            .join(Material, Material.id == Pruefplan.material_id)
            .where(Pruefplan.id == plan_id)
        )
    ).first()
    if row is None:
        raise NotFoundError("Prüfplan", plan_id)
    [plan] = await _laden(session, [(row[0], row[1])])
    return plan


async def get_pruefplan(sm: Sessionmaker, plan_id: uuid.UUID) -> PlanMitMerkmalen:
    async with sm() as session:
        return await _plan(session, plan_id)


async def aktiver_plan(
    session: AsyncSession, material_id: uuid.UUID, anlass: PruefAnlass
) -> PlanMitMerkmalen | None:
    plan_id = await session.scalar(
        select(Pruefplan.id).where(
            Pruefplan.material_id == material_id,
            Pruefplan.anlass == anlass.value,
            Pruefplan.aktiv,
        )
    )
    return await _plan(session, plan_id) if plan_id else None


async def _ensure_einziger_aktiver(
    session: AsyncSession, material: Material, anlass: str, ausser: uuid.UUID | None = None
) -> None:
    query = select(func.count()).where(
        Pruefplan.material_id == material.id, Pruefplan.anlass == anlass, Pruefplan.aktiv
    )
    if ausser:
        query = query.where(Pruefplan.id != ausser)
    if await session.scalar(query):
        raise ConflictError(
            f"Für {material.nummer} gibt es schon einen aktiven Prüfplan ({anlass})"
        )


def _merkmale_setzen(
    session: AsyncSession, plan_id: uuid.UUID, merkmale: Sequence[Merkmal]
) -> None:
    for nr, m in enumerate(merkmale, 1):
        session.add(
            Pruefmerkmal(
                pruefplan_id=plan_id,
                reihenfolge=nr,
                name=m.name.strip(),
                art=m.art.value,
                einheit=m.einheit,
                sollwert=m.sollwert,
                toleranz_min=m.toleranz_min,
                toleranz_max=m.toleranz_max,
                stichprobe=m.stichprobe,
            )
        )


async def create_pruefplan(
    sm: Sessionmaker,
    principal: Principal,
    *,
    material_id: uuid.UUID,
    anlass: PruefAnlass,
    bezeichnung: str,
    intervall_menge: Decimal | None,
    merkmale: Sequence[Merkmal],
) -> PlanMitMerkmalen:
    ensure_pruefplan(anlass, intervall_menge, merkmale)
    async with write(sm, principal) as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise InvalidReferenceError("Material existiert nicht")
        await _ensure_einziger_aktiver(session, material, anlass.value)
        plan = Pruefplan(
            material_id=material.id,
            anlass=anlass.value,
            bezeichnung=bezeichnung,
            intervall_menge=intervall_menge,
        )
        session.add(plan)
        await session.flush()
        _merkmale_setzen(session, plan.id, merkmale)
        await session.flush()
        await record_event(
            session,
            principal,
            "pruefplan.angelegt",
            {"id": plan.id, "material": material.nummer, "anlass": anlass.value},
        )
        return await _plan(session, plan.id)


EDITABLE = frozenset({"bezeichnung", "intervall_menge", "aktiv"})


async def update_pruefplan(
    sm: Sessionmaker,
    principal: Principal,
    plan_id: uuid.UUID,
    expected_version: int,
    changes: Mapping[str, Any],
    merkmale: Sequence[Merkmal] | None,
) -> PlanMitMerkmalen:
    """Ändert Kopf und, falls angegeben, ersetzt die Merkmale (für künftige Prüflose)."""
    async with write(sm, principal) as session:
        plan = await session.get(Pruefplan, plan_id, with_for_update=True)
        if plan is None:
            raise NotFoundError("Prüfplan", plan_id)
        check_version(plan, expected_version)
        applied = {k: v for k, v in changes.items() if k in EDITABLE}
        alt = await _plan(session, plan_id)
        neue_merkmale = merkmale if merkmale is not None else [merkmal_von(m) for m in alt.merkmale]
        ensure_pruefplan(
            PruefAnlass(plan.anlass),
            applied.get("intervall_menge", plan.intervall_menge),
            neue_merkmale,
        )
        if applied.get("aktiv") and not plan.aktiv:
            await _ensure_einziger_aktiver(session, alt.material, plan.anlass, ausser=plan.id)
        for key, value in applied.items():
            setattr(plan, key, value)
        if merkmale is not None:
            await session.execute(delete(Pruefmerkmal).where(Pruefmerkmal.pruefplan_id == plan.id))
            await session.flush()
            _merkmale_setzen(session, plan.id, merkmale)
        # Merkmale gehören zum Plan: auch eine reine Merkmaländerung erhöht seine Version.
        # Danach ist ``plan`` abgelaufen (SQL-Ausdruck); nur noch über plan_id zugreifen.
        plan.geaendert_am = func.now()
        await session.flush()
        await record_event(
            session,
            principal,
            "pruefplan.geaendert",
            {
                "id": plan_id,
                "felder": sorted(applied) + (["merkmale"] if merkmale is not None else []),
            },
        )
        session.expire(plan)
        return await _plan(session, plan_id)


# ---------- Prüfungen ----------

GESTARTET = frozenset(
    {
        JobOrderStatus.LAUFEND.value,
        JobOrderStatus.UNTERBROCHEN.value,
        JobOrderStatus.BEENDET.value,
        JobOrderStatus.ABGEBROCHEN.value,
    }
)
"""Aufträge, für die Fertigungsprüfungen fällig werden können."""
ERFASSBAR_FERTIGUNG = frozenset(
    {JobOrderStatus.LAUFEND.value, JobOrderStatus.UNTERBROCHEN.value, JobOrderStatus.BEENDET.value}
)


@dataclass(frozen=True, slots=True)
class PruefungMitMerkmalen:
    pruefung: Pruefung
    merkmale: list[PruefungMerkmal]
    chargennr: str | None
    erp_nr: str | None
    material: Material


@dataclass(frozen=True, slots=True)
class Pruefstand:
    """Prüfsicht auf eine Charge oder einen Auftrag: Plan, Prüfungen, Fälligkeit, Ergebnis."""

    anlass: PruefAnlass
    plan: PlanMitMerkmalen | None
    pruefungen: list[PruefungMitMerkmalen]
    faellig: int
    """Wie viele Prüfungen noch fehlen."""
    nio: bool
    """Maßgebliches Ergebnis n. i. O.: Wareneingang die letzte Prüfung, Fertigung irgendeine."""
    auftrag_id: uuid.UUID | None = None
    lot_id: uuid.UUID | None = None


def _pruefung_query() -> Any:
    return (
        select(Pruefung, MaterialLot.chargennr, JobOrder.erp_nr, Material)
        .join(Material, Material.id == Pruefung.material_id)
        .outerjoin(MaterialLot, MaterialLot.id == Pruefung.lot_id)
        .outerjoin(JobOrder, JobOrder.id == Pruefung.job_order_id)
    )


async def _mit_merkmalen(
    session: AsyncSession, rows: Sequence[tuple[Pruefung, str | None, str | None, Material]]
) -> list[PruefungMitMerkmalen]:
    ids = [p.id for p, _, _, _ in rows]
    merkmale: dict[uuid.UUID, list[PruefungMerkmal]] = {i: [] for i in ids}
    if ids:
        for m in await session.scalars(
            select(PruefungMerkmal)
            .where(PruefungMerkmal.pruefung_id.in_(ids))
            .order_by(PruefungMerkmal.reihenfolge)
        ):
            merkmale[m.pruefung_id].append(m)
    return [PruefungMitMerkmalen(p, merkmale[p.id], nr, erp, m) for p, nr, erp, m in rows]


async def _pruefungen(session: AsyncSession, *where: Any) -> list[PruefungMitMerkmalen]:
    rows = (
        await session.execute(
            _pruefung_query().where(*where).order_by(Pruefung.zeitpunkt, Pruefung.id)
        )
    ).all()
    return await _mit_merkmalen(session, [(p, nr, erp, m) for p, nr, erp, m in rows])


async def _erzeugnis_material_id(session: AsyncSession, auftrag: JobOrder) -> uuid.UUID:
    material_id = await session.scalar(
        select(OperationsDefinition.material_id).where(
            OperationsDefinition.id == auftrag.operations_definition_id
        )
    )
    if material_id is None:  # pragma: no cover – Fremdschlüssel
        raise NotFoundError("Rezeptur", auftrag.operations_definition_id)
    return material_id


async def pruefstand_auftrag(session: AsyncSession, auftrag: JobOrder) -> Pruefstand:
    """Fertigungsprüfungen eines Auftrags (zugleich die seiner Erzeugnis-Charge)."""
    material_id = await _erzeugnis_material_id(session, auftrag)
    plan = await aktiver_plan(session, material_id, PruefAnlass.FERTIGUNG)
    pruefungen = await _pruefungen(
        session,
        Pruefung.job_order_id == auftrag.id,
        Pruefung.anlass == PruefAnlass.FERTIGUNG.value,
    )
    faellig = 0
    if plan is not None and auftrag.status in GESTARTET:
        gutmenge = await session.scalar(
            select(JobResponse.istmenge).where(JobResponse.job_order_id == auftrag.id)
        )
        faellig = faellige_pruefungen(
            plan.plan.intervall_menge,
            gutmenge or Decimal(0),
            len(pruefungen),
            am_ende=auftrag.status
            in (JobOrderStatus.BEENDET.value, JobOrderStatus.ABGEBROCHEN.value),
        )
    erzeugnis = await session.scalar(
        select(MaterialLot.id).where(MaterialLot.auftrag_id == auftrag.id)
    )
    return Pruefstand(
        anlass=PruefAnlass.FERTIGUNG,
        plan=plan,
        pruefungen=pruefungen,
        faellig=faellig,
        nio=any(not p.pruefung.io for p in pruefungen),
        auftrag_id=auftrag.id,
        lot_id=erzeugnis,
    )


async def pruefstand_charge(session: AsyncSession, lot: MaterialLot) -> Pruefstand:
    """Wareneingangsprüfungen einer Charge; bei einer Erzeugnis-Charge die ihres Auftrags."""
    if lot.auftrag_id is not None:
        auftrag = await session.get(JobOrder, lot.auftrag_id)
        if auftrag is None:  # pragma: no cover – Fremdschlüssel
            raise NotFoundError("Auftrag", lot.auftrag_id)
        return await pruefstand_auftrag(session, auftrag)
    plan = await aktiver_plan(session, lot.material_id, PruefAnlass.WARENEINGANG)
    pruefungen = await _pruefungen(
        session,
        Pruefung.lot_id == lot.id,
        Pruefung.anlass == PruefAnlass.WARENEINGANG.value,
    )
    return Pruefstand(
        anlass=PruefAnlass.WARENEINGANG,
        plan=plan,
        pruefungen=pruefungen,
        faellig=1 if plan is not None and not pruefungen else 0,
        # Eine Nachprüfung ersetzt das Ergebnis: maßgeblich ist die letzte Prüfung.
        nio=bool(pruefungen) and not pruefungen[-1].pruefung.io,
        lot_id=lot.id,
    )


async def pruefstand_fuer_charge(sm: Sessionmaker, lot_id: uuid.UUID) -> Pruefstand:
    async with sm() as session:
        lot = await session.get(MaterialLot, lot_id)
        if lot is None:
            raise NotFoundError("Charge", lot_id)
        return await pruefstand_charge(session, lot)


async def pruefstand_fuer_auftrag(sm: Sessionmaker, auftrag_id: uuid.UUID) -> Pruefstand:
    async with sm() as session:
        auftrag = await session.get(JobOrder, auftrag_id)
        if auftrag is None:
            raise NotFoundError("Auftrag", auftrag_id)
        return await pruefstand_auftrag(session, auftrag)


async def _vorhanden(
    session: AsyncSession, pruefung_id: uuid.UUID, anlass: PruefAnlass, bezug: uuid.UUID
) -> bool:
    """Idempotenz: dieselbe ID für denselben Bezug ist eine Wiederholung, sonst ein Konflikt."""
    vorhanden = await session.get(Pruefung, pruefung_id)
    if vorhanden is None:
        return False
    gleicher_bezug = (
        vorhanden.lot_id == bezug
        if anlass == PruefAnlass.WARENEINGANG
        else vorhanden.job_order_id == bezug
    )
    if vorhanden.anlass != anlass.value or not gleicher_bezug:
        raise ConflictError("Diese Prüfungs-ID wurde bereits für eine andere Prüfung verwendet")
    return True


async def _speichern(
    session: AsyncSession,
    principal: Principal,
    *,
    pruefung_id: uuid.UUID,
    plan: PlanMitMerkmalen,
    lot: MaterialLot | None,
    auftrag: JobOrder | None,
    eingaben: Mapping[str, Eingabe],
    kommentar: str,
) -> None:
    ergebnisse = pruefung_bewerten([merkmal_von(m) for m in plan.merkmale], eingaben, kommentar)
    io = all(e.io for e in ergebnisse)
    anlass = PruefAnlass(plan.plan.anlass)
    session.add(
        Pruefung(
            id=pruefung_id,
            pruefplan_id=plan.plan.id,
            anlass=anlass.value,
            material_id=plan.material.id,
            lot_id=lot.id if lot else None,
            job_order_id=auftrag.id if auftrag else None,
            benutzer=principal.username,
            io=io,
            kommentar=kommentar.strip(),
        )
    )
    await session.flush()
    for nr, e in enumerate(ergebnisse, 1):
        m = e.merkmal
        session.add(
            PruefungMerkmal(
                pruefung_id=pruefung_id,
                reihenfolge=nr,
                name=m.name,
                art=m.art.value,
                einheit=m.einheit,
                sollwert=m.sollwert,
                toleranz_min=m.toleranz_min,
                toleranz_max=m.toleranz_max,
                stichprobe=m.stichprobe,
                werte=list(e.eingabe.werte),
                fehlerhaft=e.eingabe.fehlerhaft if m.art == MerkmalArt.ATTRIBUTIV else 0,
                io=e.io,
            )
        )
    await session.flush()
    nio = [e.merkmal.name for e in ergebnisse if not e.io]
    ort = {"job_order_id": auftrag.id, "equipment_id": auftrag.equipment_id} if auftrag else {}
    await record_event(
        session,
        principal,
        "pruefung.erfasst",
        {
            "id": pruefung_id,
            "anlass": anlass.value,
            "material": plan.material.nummer,
            "chargennr": lot.chargennr if lot else None,
            "erp_nr": auftrag.erp_nr if auftrag else None,
            "io": io,
            "nio": nio,
        },
        **ort,
    )
    if not io:
        zeilen = [
            zeile_attributiv(e.merkmal.name, e.eingabe.fehlerhaft, e.merkmal.stichprobe)
            if e.merkmal.art == MerkmalArt.ATTRIBUTIV
            else zeile_messwerte(
                e.merkmal.name,
                e.eingabe.werte,
                e.merkmal.toleranz_min,
                e.merkmal.toleranz_max,
                e.merkmal.einheit,
            )
            for e in ergebnisse
            if not e.io
        ]
        await abweichungen.anlegen(
            session,
            principal,
            quelle=AbweichungsQuelle.PRUEFUNG,
            titel=titel_pruefung(plan.material.nummer, nio),
            beschreibung=beschreibung(kommentar, zeilen),
            auftrag=auftrag,
            lot=lot,
            pruefung_id=pruefung_id,
        )
    if not io and lot is not None and lot.status == LotStatus.FREI:
        # Eine freie Charge mit n. i. O.-Ergebnis darf nicht weiter verwendet werden.
        lot.status = LotStatus.GESPERRT.value
        await session.flush()
        await record_event(
            session,
            principal,
            "charge.gesperrt",
            {
                "id": lot.id,
                "chargennr": lot.chargennr,
                "alt": LotStatus.FREI.value,
                "kommentar": f"Prüfung n. i. O. ({', '.join(nio)}): {kommentar.strip()}",
                # Kennzeichnet die automatische Sperre; Plugins unterscheiden sie daran von einer
                # Sperre von Hand (die z. B. eine Signatur verlangt).
                "pruefung": pruefung_id,
            },
        )


async def pruefung_charge(
    sm: Sessionmaker,
    principal: Principal,
    lot_id: uuid.UUID,
    *,
    pruefung_id: uuid.UUID,
    eingaben: Mapping[str, Eingabe],
    kommentar: str,
) -> Pruefstand:
    """Wareneingangsprüfung einer Charge erfassen (idempotent über ``pruefung_id``)."""
    async with write(sm, principal) as session:
        lot = await session.get(MaterialLot, lot_id, with_for_update=True)
        if lot is None:
            raise NotFoundError("Charge", lot_id)
        if not await _vorhanden(session, pruefung_id, PruefAnlass.WARENEINGANG, lot.id):
            if lot.auftrag_id is not None:
                raise ConflictError(
                    "Erzeugnis-Charge: die Prüfung wird am Auftrag erfasst (Fertigung)"
                )
            if lot.status == LotStatus.VERBRAUCHT:
                raise ConflictError(f"Charge {lot.chargennr} ist verbraucht")
            plan = await aktiver_plan(session, lot.material_id, PruefAnlass.WARENEINGANG)
            if plan is None:
                raise ConflictError(
                    "Für dieses Material gibt es keinen aktiven Prüfplan (Wareneingang)"
                )
            await _speichern(
                session,
                principal,
                pruefung_id=pruefung_id,
                plan=plan,
                lot=lot,
                auftrag=None,
                eingaben=eingaben,
                kommentar=kommentar,
            )
        return await pruefstand_charge(session, lot)


async def pruefung_auftrag(
    sm: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    *,
    pruefung_id: uuid.UUID,
    eingaben: Mapping[str, Eingabe],
    kommentar: str,
) -> Pruefstand:
    """Fertigungsprüfung eines Auftrags erfassen (idempotent über ``pruefung_id``)."""
    async with write(sm, principal) as session:
        auftrag = await session.get(JobOrder, auftrag_id, with_for_update=True)
        if auftrag is None:
            raise NotFoundError("Auftrag", auftrag_id)
        if not await _vorhanden(session, pruefung_id, PruefAnlass.FERTIGUNG, auftrag.id):
            if auftrag.status not in ERFASSBAR_FERTIGUNG:
                raise ConflictError(f"Auftrag {auftrag.erp_nr} ist {auftrag.status}")
            material_id = await _erzeugnis_material_id(session, auftrag)
            plan = await aktiver_plan(session, material_id, PruefAnlass.FERTIGUNG)
            if plan is None:
                raise ConflictError(
                    "Für dieses Erzeugnis gibt es keinen aktiven Prüfplan (Fertigung)"
                )
            lot = await session.scalar(
                select(MaterialLot).where(MaterialLot.auftrag_id == auftrag.id).with_for_update()
            )
            await _speichern(
                session,
                principal,
                pruefung_id=pruefung_id,
                plan=plan,
                lot=lot,
                auftrag=auftrag,
                eingaben=eingaben,
                kommentar=kommentar,
            )
        return await pruefstand_auftrag(session, auftrag)


async def list_pruefungen(
    sm: Sessionmaker,
    *,
    material_id: uuid.UUID | None,
    anlass: PruefAnlass | None,
    nur_nio: bool,
    limit: int,
    offset: int,
) -> tuple[list[PruefungMitMerkmalen], int]:
    query = _pruefung_query()
    if material_id:
        query = query.where(Pruefung.material_id == material_id)
    if anlass:
        query = query.where(Pruefung.anlass == anlass.value)
    if nur_nio:
        query = query.where(Pruefung.io.is_(False))
    async with sm() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = (
            await session.execute(
                query.order_by(Pruefung.zeitpunkt.desc(), Pruefung.id).limit(limit).offset(offset)
            )
        ).all()
        return await _mit_merkmalen(session, [(p, nr, erp, m) for p, nr, erp, m in rows]), total


# ---------- Regelkarte ----------

SECHS_STELLEN = Decimal("0.000001")


@dataclass(frozen=True, slots=True)
class Punkt:
    pruefung_id: uuid.UUID
    zeitpunkt: datetime
    wert: Decimal
    """Mittelwert der Einzelwerte der Prüfung."""
    io: bool
    chargennr: str | None
    erp_nr: str | None


@dataclass(frozen=True, slots=True)
class RegelkartenDaten:
    material: Material
    anlass: PruefAnlass
    merkmal: str
    einheit: str
    sollwert: Decimal | None
    usg: Decimal | None
    osg: Decimal | None
    punkte: list[Punkt]
    karte: Regelkarte | None


async def regelkarte_laden(
    sm: Sessionmaker,
    *,
    material_id: uuid.UUID,
    anlass: PruefAnlass,
    merkmal: str,
    limit: int,
) -> RegelkartenDaten:
    """Einzelwert-Regelkarte über die letzten ``limit`` Prüfungen eines quantitativen Merkmals.

    Je Prüfung zählt der Mittelwert der Stichprobe; die Grenzen kommen aus der letzten Prüfung.
    """
    async with sm() as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise NotFoundError("Material", material_id)
        neueste = (
            await session.execute(
                select(PruefungMerkmal, Pruefung, MaterialLot.chargennr, JobOrder.erp_nr)
                .join(Pruefung, Pruefung.id == PruefungMerkmal.pruefung_id)
                .outerjoin(MaterialLot, MaterialLot.id == Pruefung.lot_id)
                .outerjoin(JobOrder, JobOrder.id == Pruefung.job_order_id)
                .where(
                    Pruefung.material_id == material_id,
                    Pruefung.anlass == anlass.value,
                    PruefungMerkmal.name == merkmal,
                    PruefungMerkmal.art == MerkmalArt.QUANTITATIV.value,
                )
                .order_by(Pruefung.zeitpunkt.desc(), Pruefung.id.desc())
                .limit(limit)
            )
        ).all()
    rows = list(reversed(neueste))
    punkte = [
        Punkt(
            pruefung_id=p.id,
            zeitpunkt=p.zeitpunkt,
            wert=(sum(m.werte, start=Decimal(0)) / len(m.werte)).quantize(SECHS_STELLEN),
            io=m.io,
            chargennr=nr,
            erp_nr=erp,
        )
        for m, p, nr, erp in rows
        if m.werte
    ]
    letzte = rows[-1][0] if rows else None
    usg = letzte.toleranz_min if letzte else None
    osg = letzte.toleranz_max if letzte else None
    return RegelkartenDaten(
        material=material,
        anlass=anlass,
        merkmal=merkmal,
        einheit=letzte.einheit if letzte else "",
        sollwert=letzte.sollwert if letzte else None,
        usg=usg,
        osg=osg,
        punkte=punkte,
        karte=regelkarte(
            [float(p.wert) for p in punkte],
            float(usg) if usg is not None else None,
            float(osg) if osg is not None else None,
        ),
    )
