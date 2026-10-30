# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OEE-Auswertung je Linie und Schicht/Tag, Stillstands-Pareto und Schichtmodell."""

import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, Field

from app.api.auftraege import get_settings
from app.api.common import READ_RESPONSES, Menge
from app.api.deps import Sessionmaker
from app.api.errors import ProblemError
from app.api.security import require
from app.config import Settings
from app.domain import oee as domain
from app.domain.permissions import Permission, Principal
from app.services import oee as service
from app.services.common import Sessionmaker as SessionFactory

router = APIRouter(prefix="/api/v1", tags=["oee"])

Leser = Annotated[Principal, Depends(require(Permission.LESEN))]
Vorgabe = Literal["schicht", "heute", "7tage"]


Einstellungen = Annotated[Settings, Depends(get_settings)]


class KennzahlenOut(BaseModel):
    verfuegbarkeit: float | None = Field(description="Laufzeit ÷ Belegungszeit (0–1)")
    leistung: float | None = Field(
        description="Idealzeit der Menge ÷ Laufzeit; nicht gekappt, über 1 = Idealleistung prüfen"
    )
    qualitaet: float | None = Field(description="Gutmenge ÷ Gesamtmenge (0–1)")
    oee: float | None
    fenster_s: float = Field(description="Ausgewertete Zeit bis jetzt")
    belegt_s: float = Field(description="Zeit mit laufendem oder unterbrochenem Auftrag")
    belegungszeit_s: float = Field(description="Belegt abzüglich geplanter Stillstände")
    laufzeit_s: float
    geplanter_stillstand_s: float
    ungeplanter_stillstand_s: float
    ohne_auftrag_s: float
    gutmenge: Menge
    ausschuss: Menge
    hinweise: list[domain.Hinweis]

    @classmethod
    def from_domain(cls, k: domain.Kennzahlen) -> "KennzahlenOut":
        return cls(
            verfuegbarkeit=k.verfuegbarkeit,
            leistung=k.leistung,
            qualitaet=k.qualitaet,
            oee=k.oee,
            fenster_s=k.fenster_s,
            belegt_s=k.belegt_s,
            belegungszeit_s=k.belegungszeit_s,
            laufzeit_s=k.laufzeit_s,
            geplanter_stillstand_s=k.geplanter_stillstand_s,
            ungeplanter_stillstand_s=k.ungeplanter_stillstand_s,
            ohne_auftrag_s=k.ohne_auftrag_s,
            gutmenge=k.gutmenge,
            ausschuss=k.ausschuss,
            hinweise=k.hinweise,
        )


class FensterOut(KennzahlenOut):
    name: str = Field(description="Schichtname; leer bei Tagesauswertung")
    datum: date = Field(description="Produktionstag in Werkszeit (Nachtschicht: Tag des Beginns)")
    beginn: datetime
    ende: datetime


class LinienStatusOut(BaseModel):
    auftrag_id: uuid.UUID | None
    erp_nr: str | None
    material: str | None
    status: Literal["laufend", "unterbrochen"] | None = Field(description="None = kein Auftrag")
    stillstand_grund: str | None
    stillstand_seit: datetime | None


class LinieOut(BaseModel):
    equipment_id: uuid.UUID
    uns_pfad: str
    bezeichnung: str
    status: LinienStatusOut
    gesamt: KennzahlenOut
    fenster: list[FensterOut]


class AuswertungOut(BaseModel):
    von: datetime
    bis: datetime
    jetzt: datetime
    gruppierung: service.Gruppierung
    linien: list[LinieOut]


class ParetoEintragOut(BaseModel):
    grund_code: str
    grund_bezeichnung: str
    dauer_s: float
    anzahl: int
    anteil: float
    kumuliert: float


class ParetoOut(BaseModel):
    von: datetime
    bis: datetime
    eintraege: list[ParetoEintragOut]


class SchichtOut(BaseModel):
    name: str
    beginn: time
    ende: time


class AktuelleSchichtOut(BaseModel):
    name: str
    datum: date
    beginn: datetime
    ende: datetime


class SchichtmodellOut(BaseModel):
    zeitzone: str
    schichten: list[SchichtOut]
    aktuell: AktuelleSchichtOut | None


async def _zeitraum(
    sm: SessionFactory,
    settings: Settings,
    von: datetime | None,
    bis: datetime | None,
    zeitraum: Vorgabe,
) -> tuple[datetime, datetime, datetime]:
    jetzt = await service.jetzt(sm)
    if (von is None) != (bis is None):
        raise ProblemError(422, "Ungültige Eingabe", "von und bis nur gemeinsam angeben")
    if von is None or bis is None:
        von, bis = domain.zeitraum_vorgabe(
            zeitraum, settings.schichtmodell, settings.werkszone, jetzt
        )
    return von, bis, jetzt


ZEITRAUM_DOKU = (
    "Zeitraum über ``von``/``bis`` (höchstens 31 Tage) oder die Vorgabe ``zeitraum``: "
    "laufende Schicht, heute oder die letzten 7 Tage in Werkszeit."
)


@router.get(
    "/oee",
    summary="OEE je Linie",
    description="Verfügbarkeit × Leistung × Qualität je Linie, gesamt und je Schicht oder Tag. "
    + ZEITRAUM_DOKU,
    responses=READ_RESPONSES,
)
async def auswertung(
    _: Leser,
    sessionmaker: Sessionmaker,
    settings: Einstellungen,
    von: AwareDatetime | None = None,
    bis: AwareDatetime | None = None,
    zeitraum: Vorgabe = "schicht",
    gruppierung: service.Gruppierung = "schicht",
    equipment_id: uuid.UUID | None = None,
) -> AuswertungOut:
    von_, bis_, jetzt = await _zeitraum(sessionmaker, settings, von, bis, zeitraum)
    a = await service.auswertung(
        sessionmaker,
        von=von_,
        bis=bis_,
        jetzt=jetzt,
        equipment_id=equipment_id,
        gruppierung=gruppierung,
        schichten=settings.schichtmodell,
        zone=settings.werkszone,
    )
    return AuswertungOut(
        von=a.von,
        bis=a.bis,
        jetzt=a.jetzt,
        gruppierung=gruppierung,
        linien=[
            LinieOut(
                equipment_id=li.linie.id,
                uns_pfad=li.linie.uns_pfad,
                bezeichnung=li.linie.bezeichnung,
                status=LinienStatusOut.model_validate(li.status, from_attributes=True),
                gesamt=KennzahlenOut.from_domain(li.gesamt),
                fenster=[
                    FensterOut(
                        name=f.fenster.name,
                        datum=f.fenster.datum,
                        beginn=f.fenster.beginn,
                        ende=f.fenster.ende,
                        **KennzahlenOut.from_domain(f.kennzahlen).model_dump(),
                    )
                    for f in li.fenster
                ],
            )
            for li in a.linien
        ],
    )


@router.get(
    "/oee/pareto",
    summary="Stillstands-Pareto",
    description="Ungeplante Stillstände je Grund, längste zuerst, mit kumuliertem Anteil. "
    + ZEITRAUM_DOKU,
    responses=READ_RESPONSES,
)
async def pareto(
    _: Leser,
    sessionmaker: Sessionmaker,
    settings: Einstellungen,
    von: AwareDatetime | None = None,
    bis: AwareDatetime | None = None,
    zeitraum: Vorgabe = "schicht",
    equipment_id: uuid.UUID | None = None,
) -> ParetoOut:
    von_, bis_, jetzt = await _zeitraum(sessionmaker, settings, von, bis, zeitraum)
    eintraege = await service.pareto(
        sessionmaker, von=von_, bis=bis_, jetzt=jetzt, equipment_id=equipment_id
    )
    return ParetoOut(
        von=von_,
        bis=bis_,
        eintraege=[ParetoEintragOut.model_validate(e, from_attributes=True) for e in eintraege],
    )


@router.get("/schichten", summary="Schichtmodell und laufende Schicht", responses=READ_RESPONSES)
async def schichtmodell(
    _: Leser, sessionmaker: Sessionmaker, settings: Einstellungen
) -> SchichtmodellOut:
    aktuell = domain.aktuelle_schicht(
        settings.schichtmodell, settings.werkszone, await service.jetzt(sessionmaker)
    )
    return SchichtmodellOut(
        zeitzone=settings.zeitzone,
        schichten=[
            SchichtOut(name=s.name, beginn=s.beginn, ende=s.ende) for s in settings.schichten
        ],
        aktuell=None
        if aktuell is None
        else AktuelleSchichtOut(
            name=aktuell.name, datum=aktuell.datum, beginn=aktuell.beginn, ende=aktuell.ende
        ),
    )
