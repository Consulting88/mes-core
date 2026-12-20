# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Chargen, Verbrauch am Auftrag, Rückverfolgung (Genealogie)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Select, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    JobOrder,
    LotGenealogy,
    Material,
    MaterialLot,
    MaterialSpec,
    MaterialVerbrauch,
    OperationsDefinition,
)
from app.domain.abweichung import ensure_freigabe_ohne_offene
from app.domain.chargen import (
    Position,
    StatuswechselError,
    ensure_statuswechsel,
    ensure_verbrauch,
    ensure_verbrauchbar,
    sollmengen,
)
from app.domain.enums import JobOrderStatus, LotStatus, MaterialRole
from app.domain.permissions import Principal
from app.domain.qm import ensure_freigabe
from app.services import abweichungen, erp_rueckmeldung, qm
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError

MAX_TIEFE = 20


@dataclass(frozen=True, slots=True)
class Charge:
    lot: MaterialLot
    material: Material
    erp_nr: str | None
    """Auftrag, der die Charge erzeugt hat."""
    offene_abweichungen: int = 0
    """Offene Abweichungen zur Charge oder zu ihrem Auftrag – sperren die Freigabe."""


def _charge_query() -> Select[MaterialLot, Material, str, int]:
    return (
        select(MaterialLot, Material, JobOrder.erp_nr, abweichungen.offene_je_charge())
        .join(Material, Material.id == MaterialLot.material_id)
        .outerjoin(JobOrder, JobOrder.id == MaterialLot.auftrag_id)
    )


async def list_chargen(
    sm: Sessionmaker,
    *,
    suche: str | None,
    status: str | None,
    material_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> tuple[list[Charge], int]:
    query = _charge_query()
    if suche:
        muster = f"%{suche}%"
        query = query.where(
            or_(
                MaterialLot.chargennr.ilike(muster),
                Material.nummer.ilike(muster),
                Material.bezeichnung.ilike(muster),
            )
        )
    if status:
        query = query.where(MaterialLot.status == status)
    if material_id:
        query = query.where(MaterialLot.material_id == material_id)
    async with sm() as session:
        total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await session.execute(
            query.order_by(MaterialLot.erstellt_am.desc(), MaterialLot.chargennr)
            .limit(limit)
            .offset(offset)
        )
        return [Charge(lot, m, nr, offen) for lot, m, nr, offen in rows], total


async def _charge(session: AsyncSession, lot_id: uuid.UUID) -> Charge:
    row = (await session.execute(_charge_query().where(MaterialLot.id == lot_id))).first()
    if row is None:
        raise NotFoundError("Charge", lot_id)
    lot, material, erp_nr, offen = row
    return Charge(lot, material, erp_nr, offen)


async def get_charge(sm: Sessionmaker, lot_id: uuid.UUID) -> Charge:
    async with sm() as session:
        return await _charge(session, lot_id)


async def wareneingang(
    sm: Sessionmaker,
    principal: Principal,
    *,
    material_id: uuid.UUID,
    chargennr: str,
    menge: Decimal,
    verfall: date | None,
) -> Charge:
    """Neue Rohstoff-Charge; gesperrt, bis die Qualität sie freigibt."""
    async with write(sm, principal) as session:
        material = await session.get(Material, material_id)
        if material is None:
            raise InvalidReferenceError("Material existiert nicht")
        if not material.chargenpflichtig:
            raise ConflictError(f"Material {material.nummer} ist nicht chargenpflichtig")
        lot = MaterialLot(
            material_id=material.id,
            chargennr=chargennr,
            menge=menge,
            status=LotStatus.GESPERRT.value,
            verfall=verfall,
        )
        session.add(lot)
        await session.flush()
        await record_event(
            session,
            principal,
            "charge.angelegt",
            {"id": lot.id, "chargennr": chargennr, "material": material.nummer, "menge": menge},
        )
        return await _charge(session, lot.id)


async def _offener_auftrag(session: AsyncSession, lot: MaterialLot) -> str | None:
    """Nummer des erzeugenden Auftrags, solange er noch Menge oder Abweichungen bringen kann."""
    if lot.auftrag_id is None:
        return None
    return await session.scalar(
        select(JobOrder.erp_nr).where(
            JobOrder.id == lot.auftrag_id,
            JobOrder.status.not_in(
                (JobOrderStatus.BEENDET.value, JobOrderStatus.ABGEBROCHEN.value)
            ),
        )
    )


def _verwandte(lot_id: uuid.UUID, richtung: Literal["vorstufen", "folgestufen"]) -> Any:
    """IDs aller Chargen, aus denen ``lot_id`` besteht bzw. in denen sie steckt (alle Stufen)."""
    # UNION statt UNION ALL: jede Charge einmal, endet auch bei Zyklen und ohne Tiefengrenze.
    # Ganz zurückgebucht heißt Menge 0: dann steckt nichts mehr darin. Ohne vorab zu summieren,
    # damit die Abfrage nur die verwandten Chargen liest und nicht die ganze Genealogie.
    von, nach = LotGenealogy.child_lot_id, LotGenealogy.parent_lot_id
    if richtung == "folgestufen":
        von, nach = nach, von
    enthalten = LotGenealogy.menge > 0
    stufen = (
        select(nach.label("lot_id")).where(von == lot_id, enthalten).cte(richtung, recursive=True)
    )
    stufen = stufen.union(select(nach).join(stufen, von == stufen.c.lot_id).where(enthalten))
    return select(stufen.c.lot_id)


async def vorstufen(session: AsyncSession, lot_id: uuid.UUID) -> list[Charge]:
    """Alle verarbeiteten Chargen mit aktuellem Status, nach Chargennummer."""
    rows = await session.execute(
        _charge_query()
        .where(MaterialLot.id.in_(_verwandte(lot_id, "vorstufen")), MaterialLot.id != lot_id)
        .order_by(MaterialLot.chargennr, MaterialLot.id)
    )
    return [Charge(*row) for row in rows]


async def auftraege_mit_charge(session: AsyncSession, lot_id: uuid.UUID) -> list[uuid.UUID]:
    """Auftrag, der die Charge erzeugt hat, und alle, in deren Erzeugnis sie steckt."""
    return list(
        await session.scalars(
            select(MaterialLot.auftrag_id)
            .where(
                or_(
                    MaterialLot.id == lot_id,
                    MaterialLot.id.in_(_verwandte(lot_id, "folgestufen")),
                ),
                MaterialLot.auftrag_id.is_not(None),
            )
            .distinct()
        )
    )


async def _problematische_vorstufen(session: AsyncSession, lot_id: uuid.UUID) -> list[str]:
    """Verarbeitete Chargen (alle Stufen), die gesperrt sind oder offene Abweichungen haben."""
    return list(
        await session.scalars(
            select(MaterialLot.chargennr)
            .where(
                MaterialLot.id.in_(_verwandte(lot_id, "vorstufen")),
                MaterialLot.id != lot_id,
                or_(
                    MaterialLot.status == LotStatus.GESPERRT.value,
                    abweichungen.offene_je_charge() > 0,
                ),
            )
            .order_by(MaterialLot.chargennr)
        )
    )


async def status_setzen(
    sm: Sessionmaker,
    principal: Principal,
    lot_id: uuid.UUID,
    expected_version: int,
    status: str,
    kommentar: str,
    *,
    sonderfreigabe: bool = False,
) -> Charge:
    """Sperren oder Freigeben. Eine Erzeugnis-Charge erst nach Auftragsende, mit Prüfplan erst
    nach der Prüfung; n. i. O. oder mit gesperrter Vorstufe nur als Sonderfreigabe."""
    async with write(sm, principal) as session:
        lot = await session.get(MaterialLot, lot_id, with_for_update=True)
        if lot is None:
            raise NotFoundError("Charge", lot_id)
        check_version(lot, expected_version)
        ensure_statuswechsel(lot.status, status, kommentar)
        problematisch: list[str] = []
        if status == LotStatus.FREI:
            ensure_freigabe_ohne_offene(await abweichungen.offene_nummern(session, lot))
            stand = await qm.pruefstand_charge(session, lot)
            problematisch = await _problematische_vorstufen(session, lot.id)
            ensure_freigabe(
                fehlend=stand.faellig,
                nio=stand.nio,
                sonderfreigabe=sonderfreigabe,
                offener_auftrag=await _offener_auftrag(session, lot),
                vorstufen=problematisch,
            )
        elif sonderfreigabe:
            raise StatuswechselError("Eine Sonderfreigabe gibt es nur beim Freigeben")
        alt, lot.status = lot.status, status
        await session.flush()
        payload: dict[str, object] = {
            "id": lot.id,
            "chargennr": lot.chargennr,
            "alt": alt,
            "kommentar": kommentar.strip(),
        }
        if sonderfreigabe:
            payload["sonderfreigabe"] = True
            if problematisch:
                payload["vorstufen"] = problematisch
        await record_event(
            session,
            principal,
            "charge.gesperrt" if status == LotStatus.GESPERRT else "charge.freigegeben",
            payload,
        )
        return await _charge(session, lot.id)


# ---------- Verbrauch am Auftrag


@dataclass(frozen=True, slots=True)
class Verbrauch:
    buchung: MaterialVerbrauch
    lot: MaterialLot


@dataclass(frozen=True, slots=True)
class Chargenstand:
    """Chargen-Sicht eines Auftrags: Sollmengen, gebuchter Verbrauch, Erzeugnis-Charge."""

    positionen: list[Position]
    verbraeuche: list[Verbrauch]
    erzeugnis: MaterialLot | None

    def verbraucht(self) -> dict[uuid.UUID, Decimal]:
        summe: dict[uuid.UUID, Decimal] = {}
        for v in self.verbraeuche:
            summe[v.lot.material_id] = summe.get(v.lot.material_id, Decimal(0)) + v.buchung.menge
        return summe


async def chargenstand(session: AsyncSession, auftrag: JobOrder) -> Chargenstand:
    specs = (
        await session.execute(
            select(MaterialSpec, Material)
            .join(Material, Material.id == MaterialSpec.material_id)
            .where(MaterialSpec.operations_definition_id == auftrag.operations_definition_id)
            .order_by(MaterialSpec.erstellt_am, Material.nummer)
        )
    ).all()
    erzeugnis_menge = next(
        (s.menge for s, _ in specs if s.rolle == MaterialRole.ERZEUGNIS and s.menge > 0), None
    )
    positionen = sollmengen(
        [
            (m.id, m.nummer, m.bezeichnung, m.einheit, m.chargenpflichtig, s.menge)
            for s, m in specs
            if s.rolle == MaterialRole.VERBRAUCH
        ],
        erzeugnis_menge,
        auftrag.sollmenge,
    )
    verbraeuche = [
        Verbrauch(b, lot)
        for b, lot in await session.execute(
            select(MaterialVerbrauch, MaterialLot)
            .join(MaterialLot, MaterialLot.id == MaterialVerbrauch.lot_id)
            .where(MaterialVerbrauch.job_order_id == auftrag.id)
            .order_by(MaterialVerbrauch.zeitpunkt, MaterialVerbrauch.id)
        )
    ]
    erzeugnis = await session.scalar(
        select(MaterialLot).where(MaterialLot.auftrag_id == auftrag.id)
    )
    return Chargenstand(positionen, verbraeuche, erzeugnis)


async def erzeugnis_chargenpflichtig(session: AsyncSession, auftrag: JobOrder) -> bool:
    return bool(
        await session.scalar(
            select(Material.chargenpflichtig)
            .join(OperationsDefinition, OperationsDefinition.material_id == Material.id)
            .where(OperationsDefinition.id == auftrag.operations_definition_id)
        )
    )


async def erzeugnis_charge(session: AsyncSession, auftrag: JobOrder) -> MaterialLot:
    """Charge des Erzeugnisses (Chargennummer = Auftragsnummer); bei Bedarf angelegt.

    Gesperrt bis zur Freigabe durch die Qualität – fertige Ware geht erst nach Prüfung raus.
    """
    lot = await session.scalar(select(MaterialLot).where(MaterialLot.auftrag_id == auftrag.id))
    if lot is None:
        material_id = await session.scalar(
            select(OperationsDefinition.material_id).where(
                OperationsDefinition.id == auftrag.operations_definition_id
            )
        )
        lot = MaterialLot(
            material_id=material_id,
            chargennr=auftrag.erp_nr,
            menge=Decimal(0),
            status=LotStatus.GESPERRT.value,
            auftrag_id=auftrag.id,
        )
        session.add(lot)
        await session.flush()
    return lot


async def verbrauch_buchen(
    session: AsyncSession,
    principal: Principal,
    auftrag: JobOrder,
    *,
    buchung_id: uuid.UUID,
    lot_id: uuid.UUID,
    menge: Decimal,
    kommentar: str,
) -> bool:
    """Bucht eine Entnahme (oder Rückgabe) aus einer Charge. ``False``: bereits gebucht."""
    vorhanden = await session.get(MaterialVerbrauch, buchung_id)
    if vorhanden is not None:
        if (vorhanden.job_order_id, vorhanden.lot_id, vorhanden.menge) != (
            auftrag.id,
            lot_id,
            menge,
        ):
            raise ConflictError("Diese Buchungs-ID wurde bereits für andere Werte verwendet")
        return False
    if auftrag.status not in (JobOrderStatus.LAUFEND, JobOrderStatus.UNTERBROCHEN):
        raise ConflictError("Verbrauch nur bei laufendem oder unterbrochenem Auftrag")
    lot = await session.get(MaterialLot, lot_id, with_for_update=True)
    if lot is None:
        raise InvalidReferenceError("Charge existiert nicht")
    stand = await chargenstand(session, auftrag)
    if lot.material_id not in {p.material_id for p in stand.positionen}:
        raise ConflictError("Material dieser Charge steht nicht in der Stückliste des Auftrags")
    bisher = sum(
        (v.buchung.menge for v in stand.verbraeuche if v.lot.id == lot.id), start=Decimal(0)
    )
    ensure_verbrauch(menge, kommentar, bisher)
    if menge > 0:
        heute: date = (await session.execute(select(func.current_date()))).scalar_one()
        ensure_verbrauchbar(
            status=lot.status, verfall=lot.verfall, heute=heute, bestand=lot.menge, menge=menge
        )
    lot.menge -= menge
    erzeugnis = await erzeugnis_charge(session, auftrag)
    kante = await session.scalar(
        select(LotGenealogy).where(
            LotGenealogy.parent_lot_id == lot.id,
            LotGenealogy.child_lot_id == erzeugnis.id,
            LotGenealogy.auftrag_id == auftrag.id,
        )
    )
    if kante is None:
        session.add(
            LotGenealogy(
                parent_lot_id=lot.id, child_lot_id=erzeugnis.id, menge=menge, auftrag_id=auftrag.id
            )
        )
    else:
        kante.menge += menge
    session.add(
        MaterialVerbrauch(
            id=buchung_id,
            job_order_id=auftrag.id,
            lot_id=lot.id,
            menge=menge,
            kommentar=kommentar.strip(),
            benutzer=principal.username,
        )
    )
    await session.flush()
    await erp_rueckmeldung.verbrauch(session, auftrag, buchung_id, lot, menge)
    await record_event(
        session,
        principal,
        "charge.verbraucht",
        {
            "erp_nr": auftrag.erp_nr,
            "chargennr": lot.chargennr,
            "menge": menge,
            "erzeugnis": erzeugnis.chargennr,
        },
        job_order_id=auftrag.id,
        equipment_id=auftrag.equipment_id,
    )
    return True


async def charge_per_nummer(
    sm: Sessionmaker, chargennr: str, material_id: uuid.UUID | None
) -> list[Charge]:
    """Für den Scanner: exakte Chargennummer, optional auf ein Material eingeschränkt."""
    query = _charge_query().where(MaterialLot.chargennr == chargennr.strip())
    if material_id:
        query = query.where(MaterialLot.material_id == material_id)
    async with sm() as session:
        return [Charge(*row) for row in await session.execute(query)]


# ---------- Rückverfolgung


@dataclass(frozen=True, slots=True)
class Knoten:
    lot_id: uuid.UUID
    ueber: uuid.UUID | None
    """Nachbar eine Ebene näher an der Ausgangscharge (``None`` = Ausgangscharge)."""
    ebene: int
    menge: Decimal | None
    """Menge auf der Kante zum Nachbarn."""
    erp_nr: str | None
    """Auftrag, in dem die Kante entstand."""
    zeit: datetime | None
    charge: Charge


_BAUM = {
    # rückwärts: woraus wurde die Charge gemacht (Eltern = Rohstoffe)
    "rueckwaerts": ("child_lot_id", "parent_lot_id"),
    # vorwärts: wo steckt die Charge drin (Kinder = Erzeugnisse)
    "vorwaerts": ("parent_lot_id", "child_lot_id"),
}


async def baum(
    sm: Sessionmaker, lot_id: uuid.UUID, richtung: Literal["rueckwaerts", "vorwaerts"]
) -> list[Knoten]:
    von, nach = _BAUM[richtung]
    # Rekursiv über die Genealogie; der Pfad verhindert Zyklen, MAX_TIEFE begrenzt die Last.
    stmt = text(
        f"""
        WITH RECURSIVE kanten AS (
            SELECT {von} AS von, {nach} AS nach, auftrag_id,
                   sum(menge) AS menge, max(geaendert_am) AS zeit
            FROM lot_genealogy GROUP BY {von}, {nach}, auftrag_id
            HAVING sum(menge) <> 0
        ),
        baum AS (
            SELECT k.nach AS lot_id, k.von AS ueber, 1 AS ebene, k.menge, k.auftrag_id, k.zeit,
                   ARRAY[k.von, k.nach] AS pfad
            FROM kanten k WHERE k.von = :start
            UNION ALL
            SELECT k.nach, k.von, b.ebene + 1, k.menge, k.auftrag_id, k.zeit, b.pfad || k.nach
            FROM kanten k JOIN baum b ON k.von = b.lot_id
            WHERE NOT k.nach = ANY(b.pfad) AND b.ebene < :max_tiefe
        )
        SELECT lot_id, ueber, ebene, menge, auftrag_id, zeit FROM baum ORDER BY ebene, zeit
        """  # noqa: S608 – nur Spaltennamen aus _BAUM, keine Benutzereingaben
    )
    async with sm() as session:
        start = await _charge(session, lot_id)
        rows = (await session.execute(stmt, {"start": lot_id, "max_tiefe": MAX_TIEFE})).all()
        ids = {r.lot_id for r in rows}
        chargen = (
            {
                lot.id: Charge(lot, m, nr, offen)
                for lot, m, nr, offen in await session.execute(
                    _charge_query().where(MaterialLot.id.in_(ids))
                )
            }
            if ids
            else {}
        )
        auftraege = (
            dict(
                (
                    await session.execute(
                        select(JobOrder.id, JobOrder.erp_nr).where(
                            JobOrder.id.in_({r.auftrag_id for r in rows if r.auftrag_id})
                        )
                    )
                ).all()
            )
            if rows
            else {}
        )
    knoten = [Knoten(lot_id, None, 0, None, start.erp_nr, None, start)]
    knoten += [
        Knoten(
            r.lot_id,
            r.ueber,
            r.ebene,
            r.menge,
            auftraege.get(r.auftrag_id),
            r.zeit,
            chargen[r.lot_id],
        )
        for r in rows
    ]
    return knoten


async def rueckruf(
    sm: Sessionmaker, principal: Principal, lot_id: uuid.UUID, kommentar: str
) -> list[Charge]:
    """Sperrt die Charge und alle freien Chargen, in denen sie steckt (vorwärts)."""
    if not kommentar.strip():
        ensure_statuswechsel(LotStatus.FREI, LotStatus.GESPERRT, kommentar)
    betroffen = [k.lot_id for k in await baum(sm, lot_id, "vorwaerts")]
    gesperrt: list[Charge] = []
    async with write(sm, principal) as session:
        lots: Sequence[MaterialLot] = (
            await session.scalars(
                select(MaterialLot)
                .where(MaterialLot.id.in_(betroffen), MaterialLot.status == LotStatus.FREI)
                .with_for_update()
            )
        ).all()
        for lot in lots:
            lot.status = LotStatus.GESPERRT.value
        await session.flush()
        await record_event(
            session,
            principal,
            "charge.rueckruf",
            {
                "ausloeser": lot_id,
                "gesperrt": [lot.chargennr for lot in lots],
                "kommentar": kommentar.strip(),
            },
        )
        for lot in lots:
            gesperrt.append(await _charge(session, lot.id))
    return gesperrt
