# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Prüfungen erfassen (Wareneingang, Fertigung) und Regelkarte."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.common import READ_RESPONSES, WRITE_RESPONSES, Limit, Menge, Offset, Page
from app.api.deps import Sessionmaker
from app.api.qm import PruefplanOut
from app.api.qm import _out as plan_out
from app.api.security import require
from app.domain.enums import MerkmalArt, PruefAnlass
from app.domain.permissions import Permission, Principal
from app.domain.qm import MAX_STICHPROBE, Eingabe, UngueltigesPruefergebnisError
from app.services import qm as service

router = APIRouter(tags=["qualität: prüfungen"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Pruefer = Annotated[Principal, Depends(require(Permission.PRUEFUNG_ERFASSEN))]
ChargeId = Annotated[uuid.UUID, Path(description="ID der Charge")]
AuftragId = Annotated[uuid.UUID, Path(description="ID des Auftrags")]


# ---------- Schemas ----------


class MerkmalEingabe(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255, examples=["Feuchte"])
    werte: list[Menge] = Field(
        default_factory=list,
        max_length=MAX_STICHPROBE,
        description="Einzelwerte (quantitativ), so viele wie die Stichprobe",
        examples=[["5.1", "4.9", "5.0"]],
    )
    fehlerhaft: int = Field(
        0, ge=0, le=MAX_STICHPROBE, description="Fehlerhafte Teile der Stichprobe (attributiv)"
    )


class PruefungAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Client erzeugt – Wiederholungen erfassen nicht doppelt")
    merkmale: list[MerkmalEingabe] = Field(min_length=1, max_length=50)
    kommentar: str = Field("", max_length=2000, description="Pflicht bei n. i. O.")

    def eingaben(self) -> dict[str, Eingabe]:
        namen = [m.name for m in self.merkmale]
        if len(namen) != len(set(namen)):
            raise UngueltigesPruefergebnisError("Prüfmerkmale sind doppelt angegeben")
        return {m.name: Eingabe(tuple(m.werte), m.fehlerhaft) for m in self.merkmale}


class MerkmalErgebnisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    art: MerkmalArt
    einheit: str
    sollwert: Menge | None
    toleranz_min: Menge | None
    toleranz_max: Menge | None
    stichprobe: int
    werte: list[Menge]
    fehlerhaft: int
    io: bool


class PruefungOut(BaseModel):
    id: uuid.UUID
    anlass: PruefAnlass
    material_id: uuid.UUID
    material_nummer: str
    material_bezeichnung: str
    lot_id: uuid.UUID | None
    chargennr: str | None
    job_order_id: uuid.UUID | None
    erp_nr: str | None
    zeitpunkt: datetime
    benutzer: str
    io: bool
    kommentar: str
    merkmale: list[MerkmalErgebnisOut]


class PruefstandOut(BaseModel):
    anlass: PruefAnlass
    plan: PruefplanOut | None
    """Aktiver Prüfplan, nach dem die nächste Prüfung erfasst wird."""
    pruefungen: list[PruefungOut]
    faellig: int = Field(description="Wie viele Prüfungen noch fehlen")
    nio: bool = Field(
        description="Maßgebliches Ergebnis n. i. O. (Wareneingang: letzte Prüfung, "
        "Fertigung: irgendeine) – Freigabe dann nur als Sonderfreigabe"
    )
    auftrag_id: uuid.UUID | None
    lot_id: uuid.UUID | None


class RegelpunktOut(BaseModel):
    pruefung_id: uuid.UUID
    zeitpunkt: datetime
    wert: Menge = Field(description="Mittelwert der Stichprobe")
    io: bool
    chargennr: str | None
    erp_nr: str | None
    verletzungen: list[str] = Field(description="Verletzte Regeln nach Western Electric")


class RegelkarteOut(BaseModel):
    material_id: uuid.UUID
    material_nummer: str
    anlass: PruefAnlass
    merkmal: str
    einheit: str
    sollwert: Menge | None
    usg: Menge | None = Field(description="Untere Spezifikationsgrenze (letzte Prüfung)")
    osg: Menge | None = Field(description="Obere Spezifikationsgrenze (letzte Prüfung)")
    punkte: list[RegelpunktOut]
    mittelwert: float | None
    ogw: float | None = Field(description="Obere Eingriffsgrenze (Mittelwert + 3σ)")
    ugw: float | None = Field(description="Untere Eingriffsgrenze (Mittelwert − 3σ)")
    sigma: float | None
    cp: float | None
    cpk: float | None


def _pruefung(p: service.PruefungMitMerkmalen) -> PruefungOut:
    return PruefungOut(
        id=p.pruefung.id,
        anlass=PruefAnlass(p.pruefung.anlass),
        material_id=p.pruefung.material_id,
        material_nummer=p.material.nummer,
        material_bezeichnung=p.material.bezeichnung,
        lot_id=p.pruefung.lot_id,
        chargennr=p.chargennr,
        job_order_id=p.pruefung.job_order_id,
        erp_nr=p.erp_nr,
        zeitpunkt=p.pruefung.zeitpunkt,
        benutzer=p.pruefung.benutzer,
        io=p.pruefung.io,
        kommentar=p.pruefung.kommentar,
        merkmale=[MerkmalErgebnisOut.model_validate(m) for m in p.merkmale],
    )


def _stand(s: service.Pruefstand) -> PruefstandOut:
    return PruefstandOut(
        anlass=s.anlass,
        plan=plan_out(s.plan) if s.plan else None,
        pruefungen=[_pruefung(p) for p in s.pruefungen],
        faellig=s.faellig,
        nio=s.nio,
        auftrag_id=s.auftrag_id,
        lot_id=s.lot_id,
    )


# ---------- Endpunkte ----------


@router.get(
    "/api/v1/chargen/{charge_id}/pruefungen",
    summary="Prüfstand einer Charge",
    description="Wareneingang; bei einer Erzeugnis-Charge die Fertigungsprüfungen ihres Auftrags.",
    responses=READ_RESPONSES,
)
async def pruefstand_charge(
    charge_id: ChargeId, _: Leser, sessionmaker: Sessionmaker
) -> PruefstandOut:
    return _stand(await service.pruefstand_fuer_charge(sessionmaker, charge_id))


@router.post(
    "/api/v1/chargen/{charge_id}/pruefungen",
    summary="Wareneingangsprüfung erfassen",
    description="Nach dem aktiven Prüfplan des Materials. Idempotent über die ID; n. i. O. "
    "braucht einen Kommentar und sperrt eine freie Charge.",
    responses=WRITE_RESPONSES,
)
async def pruefung_charge(
    charge_id: ChargeId, body: PruefungAnfrage, principal: Pruefer, sessionmaker: Sessionmaker
) -> PruefstandOut:
    stand = await service.pruefung_charge(
        sessionmaker,
        principal,
        charge_id,
        pruefung_id=body.id,
        eingaben=body.eingaben(),
        kommentar=body.kommentar,
    )
    return _stand(stand)


@router.get(
    "/api/v1/auftraege/{auftrag_id}/pruefungen",
    summary="Prüfstand eines Auftrags (Fertigung)",
    responses=READ_RESPONSES,
)
async def pruefstand_auftrag(
    auftrag_id: AuftragId, _: Leser, sessionmaker: Sessionmaker
) -> PruefstandOut:
    return _stand(await service.pruefstand_fuer_auftrag(sessionmaker, auftrag_id))


@router.post(
    "/api/v1/auftraege/{auftrag_id}/pruefungen",
    summary="Fertigungsprüfung erfassen",
    description="Nach dem aktiven Fertigungs-Prüfplan des Erzeugnisses, bei laufendem, "
    "unterbrochenem oder beendetem Auftrag. Idempotent über die ID; n. i. O. braucht einen "
    "Kommentar und sperrt eine freie Erzeugnis-Charge.",
    responses=WRITE_RESPONSES,
)
async def pruefung_auftrag(
    auftrag_id: AuftragId, body: PruefungAnfrage, principal: Pruefer, sessionmaker: Sessionmaker
) -> PruefstandOut:
    stand = await service.pruefung_auftrag(
        sessionmaker,
        principal,
        auftrag_id,
        pruefung_id=body.id,
        eingaben=body.eingaben(),
        kommentar=body.kommentar,
    )
    return _stand(stand)


@router.get(
    "/api/v1/pruefungen",
    summary="Prüfungen (neueste zuerst)",
    responses=READ_RESPONSES,
)
async def list_pruefungen(
    _: Leser,
    sessionmaker: Sessionmaker,
    material_id: uuid.UUID | None = None,
    anlass: PruefAnlass | None = None,
    nur_nio: Annotated[bool, Query(description="Nur n. i. O.-Prüfungen")] = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[PruefungOut]:
    items, total = await service.list_pruefungen(
        sessionmaker,
        material_id=material_id,
        anlass=anlass,
        nur_nio=nur_nio,
        limit=limit,
        offset=offset,
    )
    return Page(items=[_pruefung(p) for p in items], total=total, limit=limit, offset=offset)


@router.get(
    "/api/v1/regelkarte",
    summary="Regelkarte eines quantitativen Prüfmerkmals",
    description="Einzelwert-Regelkarte (I-MR) über die Mittelwerte der letzten Prüfungen, mit "
    "Eingriffsgrenzen, Verletzungen nach Western Electric und Prozessfähigkeit (Cp, Cpk).",
    responses=READ_RESPONSES,
)
async def regelkarte(
    _: Leser,
    sessionmaker: Sessionmaker,
    material_id: uuid.UUID,
    anlass: PruefAnlass,
    merkmal: Annotated[str, Query(min_length=1, max_length=255)],
    limit: Annotated[int, Query(ge=2, le=500, description="Anzahl Prüfungen")] = 50,
) -> RegelkarteOut:
    d = await service.regelkarte_laden(
        sessionmaker, material_id=material_id, anlass=anlass, merkmal=merkmal, limit=limit
    )
    verletzt: dict[int, list[str]] = {}
    for index, regel in d.karte.verletzungen if d.karte else ():
        verletzt.setdefault(index, []).append(regel)
    return RegelkarteOut(
        material_id=d.material.id,
        material_nummer=d.material.nummer,
        anlass=d.anlass,
        merkmal=d.merkmal,
        einheit=d.einheit,
        sollwert=d.sollwert,
        usg=d.usg,
        osg=d.osg,
        punkte=[
            RegelpunktOut(
                pruefung_id=p.pruefung_id,
                zeitpunkt=p.zeitpunkt,
                wert=p.wert,
                io=p.io,
                chargennr=p.chargennr,
                erp_nr=p.erp_nr,
                verletzungen=verletzt.get(i, []),
            )
            for i, p in enumerate(d.punkte)
        ],
        mittelwert=d.karte.mittelwert if d.karte else None,
        ogw=d.karte.ogw if d.karte else None,
        ugw=d.karte.ugw if d.karte else None,
        sigma=d.karte.sigma if d.karte else None,
        cp=d.karte.cp if d.karte else None,
        cpk=d.karte.cpk if d.karte else None,
    )
