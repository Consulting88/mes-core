# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Anwendungsfälle: Auftragsausführung am Werkerterminal."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Equipment,
    JobOrder,
    JobResponse,
    MengenBuchung,
    SchrittQuittung,
    Segment,
    Stillstand,
    Stillstandsgrund,
    TagAktuell,
)
from app.domain.abweichung import beschreibung, titel_sollwert, zeile_messwerte
from app.domain.ausfuehrung import (
    UngueltigeIstwerteError,
    abweichungen,
    ensure_beendbar,
    ensure_quittierbar,
    neue_summen,
    pruefe_uebernahme,
)
from app.domain.chargen import ensure_chargen_vollstaendig, offene_chargenpositionen
from app.domain.enums import AbweichungsQuelle, EquipmentType, JobOrderStatus
from app.domain.permissions import Principal
from app.domain.rezeptur import Sollparameter
from app.domain.rules import ensure_job_order_transition
from app.services import abweichungen as abweichung_service
from app.services import chargen, erp_rueckmeldung
from app.services.auftraege import AuftragUebersicht, _uebersicht, _uebersicht_query
from app.services.common import Sessionmaker, check_version, record_event, write
from app.services.errors import ConflictError, InvalidReferenceError, NotFoundError
from app.services.rezepturen import _param_from_json

Status = JobOrderStatus
AKTIV = (Status.LAUFEND.value, Status.UNTERBROCHEN.value)
AUSFUEHRBAR = frozenset({EquipmentType.LINIE.value, EquipmentType.MASCHINE.value})


@dataclass(frozen=True)
class SchrittStatus:
    segment: Segment
    sollparameter: tuple[Sollparameter, ...]
    quittung: SchrittQuittung | None


@dataclass(frozen=True)
class StillstandInfo:
    stillstand: Stillstand
    grund: Stillstandsgrund


@dataclass(frozen=True)
class Ausfuehrung:
    uebersicht: AuftragUebersicht
    rueckmeldung: JobResponse | None
    schritte: list[SchrittStatus]
    buchungen: list[MengenBuchung]
    stillstaende: list[StillstandInfo]
    chargen: chargen.Chargenstand

    @property
    def offene_pflichtschritte(self) -> list[int]:
        return [
            s.segment.reihenfolge
            for s in self.schritte
            if s.segment.quittierpflicht and s.quittung is None
        ]

    @property
    def offene_chargenpositionen(self) -> list[str]:
        return offene_chargenpositionen(self.chargen.positionen, self.chargen.verbraucht())


# ---------- Lesen ----------


async def _linie(session: AsyncSession, equipment_id: uuid.UUID) -> Equipment:
    linie = await session.get(Equipment, equipment_id)
    if linie is None:
        raise NotFoundError("Linie", equipment_id)
    if linie.typ not in AUSFUEHRBAR:
        raise InvalidReferenceError(f"{linie.uns_pfad} ist keine Linie oder Maschine")
    return linie


async def auftraege_der_linie(
    sessionmaker: Sessionmaker, equipment_id: uuid.UUID
) -> list[AuftragUebersicht]:
    """Was das Terminal zeigt: aktive Aufträge der Linie zuerst, dann freigegebene in der
    Reihenfolge des Leitstands, danach nach Termin.

    Freigegebene Aufträge ohne Linie erscheinen an jedem Terminal und werden beim Start zugeordnet.
    """
    async with sessionmaker() as session:
        await _linie(session, equipment_id)
        query = _uebersicht_query().where(
            (
                (JobOrder.equipment_id == equipment_id)
                & JobOrder.status.in_((Status.FREIGEGEBEN.value, *AKTIV))
            )
            | (JobOrder.equipment_id.is_(None) & (JobOrder.status == Status.FREIGEGEBEN.value))
        )
        rows = await session.execute(
            query.order_by(
                JobOrder.status.in_(AKTIV).desc(),
                JobOrder.reihenfolge.asc().nulls_last(),
                JobOrder.termin.asc().nulls_last(),
                JobOrder.erp_nr,
            )
        )
        return [AuftragUebersicht(*row) for row in rows]


async def _lade(session: AsyncSession, auftrag_id: uuid.UUID) -> Ausfuehrung:
    uebersicht = await _uebersicht(session, auftrag_id)
    auftrag = uebersicht.auftrag
    segmente = list(
        await session.scalars(
            select(Segment)
            .where(Segment.operations_definition_id == auftrag.operations_definition_id)
            .order_by(Segment.reihenfolge)
        )
    )
    quittungen = {
        q.segment_id: q
        for q in await session.scalars(
            select(SchrittQuittung).where(SchrittQuittung.job_order_id == auftrag_id)
        )
    }
    stillstaende = [
        StillstandInfo(s, g)
        for s, g in await session.execute(
            select(Stillstand, Stillstandsgrund)
            .join(Stillstandsgrund, Stillstandsgrund.id == Stillstand.grund_id)
            .where(Stillstand.job_order_id == auftrag_id)
            .order_by(Stillstand.beginn)
        )
    ]
    return Ausfuehrung(
        uebersicht=uebersicht,
        rueckmeldung=await session.scalar(
            select(JobResponse).where(JobResponse.job_order_id == auftrag_id)
        ),
        schritte=[
            SchrittStatus(
                s,
                tuple(_param_from_json(p) for p in s.sollparameter),
                quittungen.get(s.id),
            )
            for s in segmente
        ],
        buchungen=list(
            await session.scalars(
                select(MengenBuchung)
                .where(MengenBuchung.job_order_id == auftrag_id)
                .order_by(MengenBuchung.zeitpunkt, MengenBuchung.id)
            )
        ),
        stillstaende=stillstaende,
        chargen=await chargen.chargenstand(session, auftrag),
    )


async def ausfuehrung(sessionmaker: Sessionmaker, auftrag_id: uuid.UUID) -> Ausfuehrung:
    async with sessionmaker() as session:
        return await _lade(session, auftrag_id)


# ---------- Statuswechsel ----------


async def _gesperrt(
    session: AsyncSession, auftrag_id: uuid.UUID, version: int | None = None
) -> JobOrder:
    auftrag = await session.get(JobOrder, auftrag_id, with_for_update=True)
    if auftrag is None:
        raise NotFoundError("Auftrag", auftrag_id)
    if version is not None:
        check_version(auftrag, version)
    return auftrag


def _ensure_status(auftrag: JobOrder, *erlaubt: Status) -> None:
    if auftrag.status not in {s.value for s in erlaubt}:
        raise ConflictError(f"Auftrag {auftrag.erp_nr} ist {auftrag.status}")


async def _wechsel(
    session: AsyncSession,
    principal: Principal,
    auftrag: JobOrder,
    ziel: Status,
    payload: Mapping[str, object] | None = None,
) -> None:
    ensure_job_order_transition(Status(auftrag.status), ziel)
    auftrag.status = ziel.value
    await session.flush()
    await session.refresh(auftrag)
    await record_event(
        session,
        principal,
        f"auftrag.{ziel.value}",
        {"erp_nr": auftrag.erp_nr, **(payload or {})},
        job_order_id=auftrag.id,
        equipment_id=auftrag.equipment_id,
    )


async def starten(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    version: int,
    equipment_id: uuid.UUID | None,
) -> Ausfuehrung:
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id, version)
        _ensure_status(auftrag, Status.FREIGEGEBEN)
        if auftrag.equipment_id is None:
            if equipment_id is None:
                raise InvalidReferenceError("Auftrag ohne Linie: bitte Linie angeben")
            auftrag.equipment_id = (await _linie(session, equipment_id)).id
        elif equipment_id is not None and equipment_id != auftrag.equipment_id:
            raise ConflictError("Der Auftrag ist einer anderen Linie zugeordnet")

        belegt = await session.scalar(
            select(JobOrder.erp_nr).where(
                JobOrder.equipment_id == auftrag.equipment_id,
                JobOrder.status.in_(AKTIV),
                JobOrder.id != auftrag.id,
            )
        )
        if belegt:
            raise ConflictError(f"An dieser Linie ist bereits Auftrag {belegt} aktiv")

        if await session.scalar(select(JobResponse).where(JobResponse.job_order_id == auftrag.id)):
            raise ConflictError("Auftrag wurde bereits gestartet")
        await _wechsel(session, principal, auftrag, Status.LAUFEND)
        if await chargen.erzeugnis_chargenpflichtig(session, auftrag):
            await chargen.erzeugnis_charge(session, auftrag)
        rueckmeldung = JobResponse(job_order_id=auftrag.id, start=func.now())
        session.add(rueckmeldung)
        await session.flush()
        await session.refresh(rueckmeldung)
        return await _lade(session, auftrag_id)


async def unterbrechen(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    version: int,
    grund_id: uuid.UUID,
    kommentar: str,
) -> Ausfuehrung:
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id, version)
        _ensure_status(auftrag, Status.LAUFEND)
        grund = await session.get(Stillstandsgrund, grund_id)
        if grund is None or not grund.aktiv:
            raise InvalidReferenceError("Stillstandsgrund unbekannt oder deaktiviert")
        if auftrag.equipment_id is None:  # pragma: no cover – laufende Aufträge haben eine Linie
            raise ConflictError("Auftrag ohne Linie kann nicht unterbrochen werden")
        session.add(
            Stillstand(
                equipment_id=auftrag.equipment_id,
                job_order_id=auftrag.id,
                grund_id=grund.id,
                beginn=func.now(),
                benutzer=principal.username,
                kommentar=kommentar,
            )
        )
        await _wechsel(session, principal, auftrag, Status.UNTERBROCHEN, {"grund": grund.code})
        return await _lade(session, auftrag_id)


async def fortsetzen(
    sessionmaker: Sessionmaker, principal: Principal, auftrag_id: uuid.UUID, version: int
) -> Ausfuehrung:
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id, version)
        _ensure_status(auftrag, Status.UNTERBROCHEN)
        offen = await session.scalar(
            select(Stillstand).where(
                Stillstand.job_order_id == auftrag.id, Stillstand.ende.is_(None)
            )
        )
        if offen is not None:
            offen.ende = func.now()
            await session.flush()
            await session.refresh(offen)
        await _wechsel(session, principal, auftrag, Status.LAUFEND)
        return await _lade(session, auftrag_id)


async def beenden(
    sessionmaker: Sessionmaker, principal: Principal, auftrag_id: uuid.UUID, version: int
) -> Ausfuehrung:
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id, version)
        _ensure_status(auftrag, Status.LAUFEND)
        stand = await _lade(session, auftrag_id)
        ensure_beendbar(stand.offene_pflichtschritte)
        ensure_chargen_vollstaendig(stand.offene_chargenpositionen)
        rueckmeldung = await session.scalar(
            select(JobResponse).where(JobResponse.job_order_id == auftrag.id)
        )
        if rueckmeldung is not None:
            rueckmeldung.ende = func.now()
            await session.flush()
            await session.refresh(rueckmeldung)
            await erp_rueckmeldung.abschluss(session, auftrag, rueckmeldung)
        await _wechsel(session, principal, auftrag, Status.BEENDET)
        return await _lade(session, auftrag_id)


# ---------- Quittieren und Buchen ----------


async def quittieren(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    schritt_nr: int,
    istwerte: Mapping[str, Decimal],
    kommentar: str,
    *,
    uebernommen: Sequence[str] = (),
) -> Ausfuehrung:
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id)
        _ensure_status(auftrag, Status.LAUFEND)
        segment = await session.scalar(
            select(Segment).where(
                Segment.operations_definition_id == auftrag.operations_definition_id,
                Segment.reihenfolge == schritt_nr,
            )
        )
        if segment is None:
            raise NotFoundError("Schritt", schritt_nr)
        if await session.scalar(
            select(SchrittQuittung.id).where(
                SchrittQuittung.job_order_id == auftrag.id,
                SchrittQuittung.segment_id == segment.id,
            )
        ):
            raise ConflictError(f"Schritt {schritt_nr} ist bereits quittiert")

        params = [_param_from_json(p) for p in segment.sollparameter]
        ausserhalb = abweichungen(params, istwerte)
        ensure_quittierbar(ausserhalb, kommentar)
        herkunft = await _herkunft(session, params, istwerte, uebernommen)
        quittung = SchrittQuittung(
            job_order_id=auftrag.id,
            segment_id=segment.id,
            reihenfolge=segment.reihenfolge,
            benutzer=principal.username,
            istwerte={k: str(v) for k, v in istwerte.items()},
            herkunft=herkunft,
            abweichung=bool(ausserhalb),
            kommentar=kommentar.strip(),
        )
        session.add(quittung)
        await session.flush()
        await record_event(
            session,
            principal,
            "schritt.quittiert",
            {
                "erp_nr": auftrag.erp_nr,
                "schritt": schritt_nr,
                "abweichung": ausserhalb,
                "uebernommen": sorted(herkunft),
            },
            job_order_id=auftrag.id,
            equipment_id=auftrag.equipment_id,
        )
        if ausserhalb:
            nach_name = {p.name: p for p in params}
            await abweichung_service.anlegen(
                session,
                principal,
                quelle=AbweichungsQuelle.SOLLWERT,
                titel=titel_sollwert(schritt_nr, ausserhalb),
                beschreibung=beschreibung(
                    kommentar,
                    [
                        zeile_messwerte(
                            name,
                            [istwerte[name]],
                            nach_name[name].toleranz_min,
                            nach_name[name].toleranz_max,
                            nach_name[name].einheit,
                        )
                        for name in ausserhalb
                    ],
                ),
                auftrag=auftrag,
                schritt_quittung_id=quittung.id,
            )
        return await _lade(session, auftrag_id)


async def _herkunft(
    session: AsyncSession,
    params: Sequence[Sollparameter],
    istwerte: Mapping[str, Decimal],
    uebernommen: Sequence[str],
) -> dict[str, dict[str, str]]:
    """Prüft übernommene Istwerte gegen den aktuellen Messwert; Ergebnis für die Quittung."""
    nach_name = {p.name: p for p in params}
    herkunft: dict[str, dict[str, str]] = {}
    for name in dict.fromkeys(uebernommen):
        param = nach_name.get(name)
        if param is None:
            raise UngueltigeIstwerteError(f"Unbekannter Parameter: {name}")
        messwert = qualitaet = alter = zeit = None
        if param.quelle:
            pfad, _, tag = param.quelle.rpartition("/")
            row = (
                await session.execute(
                    select(TagAktuell, func.extract("epoch", func.now() - TagAktuell.zeit))
                    .join(Equipment, Equipment.id == TagAktuell.equipment_id)
                    .where(Equipment.uns_pfad == pfad, TagAktuell.tag == tag)
                )
            ).first()
            if row is not None and row[0].wert is not None:
                aktuell, alter_s = row
                messwert = Decimal(str(aktuell.wert))
                qualitaet, alter, zeit = aktuell.qualitaet, float(alter_s), aktuell.zeit
        pruefe_uebernahme(param, istwerte[name], messwert, qualitaet, alter)
        if param.quelle and zeit:  # nach pruefe_uebernahme immer gesetzt
            herkunft[name] = {"quelle": param.quelle, "zeit": zeit.isoformat()}
    return herkunft


async def buchen(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    buchung_id: uuid.UUID,
    menge: Decimal,
    ausschuss: Decimal,
    kommentar: str,
) -> Ausfuehrung:
    """Bucht Gutmenge/Ausschuss. Dieselbe ``buchung_id`` noch einmal bucht nicht doppelt."""
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id)
        vorhanden = await session.get(MengenBuchung, buchung_id)
        if vorhanden is not None:
            if (
                vorhanden.job_order_id != auftrag.id
                or vorhanden.menge != menge
                or vorhanden.ausschuss != ausschuss
            ):
                raise ConflictError("Diese Buchungs-ID wurde bereits für andere Werte verwendet")
            return await _lade(session, auftrag_id)

        _ensure_status(auftrag, Status.LAUFEND, Status.UNTERBROCHEN)
        rueckmeldung = await session.scalar(
            select(JobResponse).where(JobResponse.job_order_id == auftrag.id)
        )
        if rueckmeldung is None:
            raise ConflictError("Auftrag wurde noch nicht gestartet")
        rueckmeldung.istmenge, rueckmeldung.ausschuss = neue_summen(
            (rueckmeldung.istmenge, rueckmeldung.ausschuss), menge, ausschuss, kommentar
        )
        if menge != 0 and await chargen.erzeugnis_chargenpflichtig(session, auftrag):
            # Bestand der Erzeugnis-Charge folgt der Gutmenge (Korrekturen eingeschlossen).
            erzeugnis = await chargen.erzeugnis_charge(session, auftrag)
            if erzeugnis.menge + menge < 0:
                raise ConflictError(
                    f"Aus Charge {erzeugnis.chargennr} wurde bereits weiterverarbeitet – "
                    "Korrektur nicht möglich"
                )
            erzeugnis.menge += menge
        session.add(
            MengenBuchung(
                id=buchung_id,
                job_order_id=auftrag.id,
                menge=menge,
                ausschuss=ausschuss,
                kommentar=kommentar.strip(),
                benutzer=principal.username,
            )
        )
        await session.flush()
        await erp_rueckmeldung.menge(session, auftrag, buchung_id, menge, ausschuss)
        await record_event(
            session,
            principal,
            "menge.gebucht",
            {
                "erp_nr": auftrag.erp_nr,
                "menge": menge,
                "ausschuss": ausschuss,
                "kommentar": kommentar.strip(),
            },
            job_order_id=auftrag.id,
            equipment_id=auftrag.equipment_id,
        )
        return await _lade(session, auftrag_id)


def laufzeit_start(a: Ausfuehrung) -> datetime | None:
    return a.rueckmeldung.start if a.rueckmeldung else None


async def verbrauchen(
    sessionmaker: Sessionmaker,
    principal: Principal,
    auftrag_id: uuid.UUID,
    *,
    buchung_id: uuid.UUID,
    lot_id: uuid.UUID,
    menge: Decimal,
    kommentar: str,
) -> Ausfuehrung:
    """Rohstoff-Charge am Auftrag verbrauchen (idempotent über ``buchung_id``)."""
    async with write(sessionmaker, principal) as session:
        auftrag = await _gesperrt(session, auftrag_id)
        await chargen.verbrauch_buchen(
            session,
            principal,
            auftrag,
            buchung_id=buchung_id,
            lot_id=lot_id,
            menge=menge,
            kommentar=kommentar,
        )
        return await _lade(session, auftrag_id)
