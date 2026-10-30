# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Werkerterminal: Aufträge der Linie, Starten/Unterbrechen/Beenden, Quittieren, Buchen."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.auftraege import AuftragOut, _auftrag
from app.api.common import READ_RESPONSES, WRITE_RESPONSES, IfMatch, Menge, set_etag
from app.api.deps import Sessionmaker
from app.api.rezepturen import SollparameterSchema
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.services import ausfuehrung as service
from app.services import chargen as chargen_service

router = APIRouter(tags=["werkerterminal"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Werker = Annotated[Principal, Depends(require(Permission.AUFTRAG_AUSFUEHREN))]
Kommentar = Annotated[str, Field(max_length=2000)]


# ---------- Schemas ----------


class HerkunftOut(BaseModel):
    quelle: str
    zeit: datetime
    """Zeitstempel des übernommenen Messwerts."""


class QuittungOut(BaseModel):
    quittiert_am: datetime
    benutzer: str
    istwerte: dict[str, str]
    herkunft: dict[str, HerkunftOut] = Field(
        default_factory=dict, description="Istwerte, die aus einem Messwert übernommen wurden"
    )
    abweichung: bool
    kommentar: str


class SchrittOut(BaseModel):
    nr: int
    bezeichnung: str
    anweisung: str
    quittierpflicht: bool
    sollparameter: list[SollparameterSchema]
    quittung: QuittungOut | None


class BuchungOut(BaseModel):
    id: uuid.UUID
    zeitpunkt: datetime
    benutzer: str
    menge: Menge
    ausschuss: Menge
    kommentar: str


class StillstandOut(BaseModel):
    id: uuid.UUID
    grund_code: str
    grund_bezeichnung: str
    geplant: bool
    beginn: datetime
    ende: datetime | None
    benutzer: str
    kommentar: str


class PositionOut(BaseModel):
    material_id: uuid.UUID
    nummer: str
    bezeichnung: str
    einheit: str
    chargenpflichtig: bool
    soll: Menge
    """Stücklistenmenge, auf die Auftragsmenge umgerechnet."""
    verbraucht: Menge


class VerbrauchOut(BaseModel):
    id: uuid.UUID
    zeitpunkt: datetime
    benutzer: str
    lot_id: uuid.UUID
    chargennr: str
    material_id: uuid.UUID
    menge: Menge
    kommentar: str


class ErzeugnisChargeOut(BaseModel):
    id: uuid.UUID
    chargennr: str
    menge: Menge
    status: str


class ChargenstandOut(BaseModel):
    erzeugnis: ErzeugnisChargeOut | None
    positionen: list[PositionOut]
    verbraeuche: list[VerbrauchOut]


class AusfuehrungOut(BaseModel):
    auftrag: AuftragOut
    start: datetime | None
    ende: datetime | None
    istmenge: Menge
    ausschuss: Menge
    schritte: list[SchrittOut]
    offene_pflichtschritte: list[int]
    buchungen: list[BuchungOut]
    stillstaende: list[StillstandOut]
    chargen: ChargenstandOut
    offene_chargenpositionen: list[str]
    """Chargenpflichtige Rohstoffe ohne gebuchten Verbrauch (Materialnummern)."""


class StartenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equipment_id: uuid.UUID | None = Field(
        None, description="Linie des Terminals – nötig, wenn der Auftrag noch keine Linie hat"
    )


class UnterbrechenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    grund_id: uuid.UUID
    kommentar: Kommentar = ""


class QuittierenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    istwerte: dict[str, Menge] = Field(
        default_factory=dict, examples=[{"Dauer": "12.5", "Drehzahl": "42"}]
    )
    kommentar: Kommentar = Field(
        "", description="Pflicht, wenn ein Istwert außerhalb der Toleranz liegt"
    )
    uebernommen: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Parameter, deren Istwert aus der Messwert-Quelle übernommen wurde; "
        "das Backend prüft ihn gegen den aktuellen, stabilen Messwert",
    )


class VerbrauchAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Terminal erzeugt – Wiederholungen buchen nicht doppelt")
    lot_id: uuid.UUID
    menge: Menge = Field(description="Entnahme; negativ = Rückgabe/Korrektur (mit Kommentar)")
    kommentar: Kommentar = ""


class BuchungAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: uuid.UUID = Field(description="Vom Terminal erzeugt – schützt vor Doppelbuchungen")
    menge: Menge = Field(Decimal(0), examples=["120"])
    ausschuss: Menge = Field(Decimal(0), examples=["2"])
    kommentar: Kommentar = Field("", description="Pflicht bei Korrekturen (negative Werte)")


def _out(a: service.Ausfuehrung, response: Response) -> AusfuehrungOut:
    set_etag(response, a.uebersicht.auftrag.version)
    r = a.rueckmeldung
    return AusfuehrungOut(
        auftrag=_auftrag(a.uebersicht),
        start=r.start if r else None,
        ende=r.ende if r else None,
        istmenge=r.istmenge if r else Decimal(0),
        ausschuss=r.ausschuss if r else Decimal(0),
        schritte=[
            SchrittOut(
                nr=s.segment.reihenfolge,
                bezeichnung=s.segment.bezeichnung,
                anweisung=s.segment.anweisung,
                quittierpflicht=s.segment.quittierpflicht,
                sollparameter=[
                    SollparameterSchema(
                        name=p.name,
                        sollwert=p.sollwert,
                        einheit=p.einheit,
                        toleranz_min=p.toleranz_min,
                        toleranz_max=p.toleranz_max,
                        quelle=p.quelle,
                    )
                    for p in s.sollparameter
                ],
                quittung=QuittungOut(
                    quittiert_am=s.quittung.quittiert_am,
                    benutzer=s.quittung.benutzer,
                    istwerte={k: str(v) for k, v in s.quittung.istwerte.items()},
                    herkunft={
                        k: HerkunftOut.model_validate(v) for k, v in s.quittung.herkunft.items()
                    },
                    abweichung=s.quittung.abweichung,
                    kommentar=s.quittung.kommentar,
                )
                if s.quittung
                else None,
            )
            for s in a.schritte
        ],
        offene_pflichtschritte=a.offene_pflichtschritte,
        buchungen=[
            BuchungOut(
                id=b.id,
                zeitpunkt=b.zeitpunkt,
                benutzer=b.benutzer,
                menge=b.menge,
                ausschuss=b.ausschuss,
                kommentar=b.kommentar,
            )
            for b in a.buchungen
        ],
        stillstaende=[
            StillstandOut(
                id=s.stillstand.id,
                grund_code=s.grund.code,
                grund_bezeichnung=s.grund.bezeichnung,
                geplant=s.grund.geplant,
                beginn=s.stillstand.beginn,
                ende=s.stillstand.ende,
                benutzer=s.stillstand.benutzer,
                kommentar=s.stillstand.kommentar,
            )
            for s in a.stillstaende
        ],
        chargen=_chargen(a.chargen),
        offene_chargenpositionen=a.offene_chargenpositionen,
    )


def _chargen(c: chargen_service.Chargenstand) -> ChargenstandOut:
    verbraucht = c.verbraucht()
    return ChargenstandOut(
        erzeugnis=ErzeugnisChargeOut(
            id=c.erzeugnis.id,
            chargennr=c.erzeugnis.chargennr,
            menge=c.erzeugnis.menge,
            status=c.erzeugnis.status,
        )
        if c.erzeugnis
        else None,
        positionen=[
            PositionOut(
                material_id=p.material_id,
                nummer=p.nummer,
                bezeichnung=p.bezeichnung,
                einheit=p.einheit,
                chargenpflichtig=p.chargenpflichtig,
                soll=p.soll,
                verbraucht=verbraucht.get(p.material_id, Decimal(0)),
            )
            for p in c.positionen
        ],
        verbraeuche=[
            VerbrauchOut(
                id=v.buchung.id,
                zeitpunkt=v.buchung.zeitpunkt,
                benutzer=v.buchung.benutzer,
                lot_id=v.lot.id,
                chargennr=v.lot.chargennr,
                material_id=v.lot.material_id,
                menge=v.buchung.menge,
                kommentar=v.buchung.kommentar,
            )
            for v in c.verbraeuche
        ],
    )


AuftragId = Annotated[uuid.UUID, Path(description="ID des Auftrags")]


# ---------- Endpunkte ----------


@router.get(
    "/api/v1/terminal/linien/{equipment_id}/auftraege",
    summary="Aufträge für das Terminal einer Linie",
    description="Aktive Aufträge zuerst, dann freigegebene (auch ohne Linie) nach Termin.",
    responses=READ_RESPONSES,
)
async def auftraege_der_linie(
    equipment_id: uuid.UUID, _: Werker, sessionmaker: Sessionmaker
) -> list[AuftragOut]:
    return [_auftrag(u) for u in await service.auftraege_der_linie(sessionmaker, equipment_id)]


@router.get(
    "/api/v1/auftraege/{auftrag_id}/ausfuehrung",
    summary="Ausführungsstand: Schritte, Mengen, Stillstände",
    responses=READ_RESPONSES,
)
async def ausfuehrung(
    auftrag_id: AuftragId, _: Leser, sessionmaker: Sessionmaker, response: Response
) -> AusfuehrungOut:
    return _out(await service.ausfuehrung(sessionmaker, auftrag_id), response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/starten", summary="Auftrag starten", responses=WRITE_RESPONSES
)
async def starten(
    auftrag_id: AuftragId,
    body: StartenAnfrage,
    principal: Werker,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    a = await service.starten(sessionmaker, principal, auftrag_id, version, body.equipment_id)
    return _out(a, response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/unterbrechen",
    summary="Auftrag mit Stillstandsgrund unterbrechen",
    responses=WRITE_RESPONSES,
)
async def unterbrechen(
    auftrag_id: AuftragId,
    body: UnterbrechenAnfrage,
    principal: Werker,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    a = await service.unterbrechen(
        sessionmaker, principal, auftrag_id, version, body.grund_id, body.kommentar
    )
    return _out(a, response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/fortsetzen",
    summary="Unterbrochenen Auftrag fortsetzen",
    responses=WRITE_RESPONSES,
)
async def fortsetzen(
    auftrag_id: AuftragId,
    principal: Werker,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    return _out(await service.fortsetzen(sessionmaker, principal, auftrag_id, version), response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/beenden",
    summary="Auftrag beenden (alle Pflichtschritte quittiert)",
    responses=WRITE_RESPONSES,
)
async def beenden(
    auftrag_id: AuftragId,
    principal: Werker,
    version: IfMatch,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    return _out(await service.beenden(sessionmaker, principal, auftrag_id, version), response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/schritte/{nr}/quittieren",
    summary="Arbeitsschritt quittieren (mit Istwerten)",
    responses=WRITE_RESPONSES,
)
async def quittieren(
    auftrag_id: AuftragId,
    nr: Annotated[int, Path(ge=1, description="Schrittnummer")],
    body: QuittierenAnfrage,
    principal: Werker,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    a = await service.quittieren(
        sessionmaker,
        principal,
        auftrag_id,
        nr,
        body.istwerte,
        body.kommentar,
        uebernommen=body.uebernommen,
    )
    return _out(a, response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/buchungen",
    summary="Gutmenge und Ausschuss buchen",
    description="Idempotent über die Buchungs-ID: Wiederholungen buchen nicht doppelt.",
    responses=WRITE_RESPONSES,
)
async def buchen(
    auftrag_id: AuftragId,
    body: BuchungAnfrage,
    principal: Werker,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    a = await service.buchen(
        sessionmaker, principal, auftrag_id, body.id, body.menge, body.ausschuss, body.kommentar
    )
    return _out(a, response)


@router.post(
    "/api/v1/auftraege/{auftrag_id}/verbrauch",
    summary="Rohstoff-Charge verbrauchen",
    description="Entnahme aus einer freien, nicht abgelaufenen Charge laut Stückliste. "
    "Idempotent über die Buchungs-ID; negative Mengen sind Rückgaben (mit Kommentar).",
    responses=WRITE_RESPONSES,
)
async def verbrauchen(
    auftrag_id: AuftragId,
    body: VerbrauchAnfrage,
    principal: Werker,
    sessionmaker: Sessionmaker,
    response: Response,
) -> AusfuehrungOut:
    a = await service.verbrauchen(
        sessionmaker,
        principal,
        auftrag_id,
        buchung_id=body.id,
        lot_id=body.lot_id,
        menge=body.menge,
        kommentar=body.kommentar,
    )
    return _out(a, response)
