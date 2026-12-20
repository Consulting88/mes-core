# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ausführung eines Auftrags für Plugins lesen (öffentlich über :mod:`app.plugins.api`).

Liefert alles, was zu einem Auftrag am Terminal festgehalten wurde – als JSON-fähiges
Wörterbuch (Mengen als Text, Zeiten als ISO-8601 in UTC), z. B. als Grundlage für einen
elektronischen Chargenbericht. Gelesen wird in der übergebenen Session, in ``before_write``
also mit dem Stand der laufenden Transaktion.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Abweichung, JobOrder, MaterialLot, Pruefung, Stoermeldung
from app.domain import abweichung as abweichung_domain
from app.domain import stoerung as stoerung_domain
from app.plugins.typen import EventDaten
from app.services import abweichungen, ausfuehrung, chargen, qm

FORMAT = 2
"""Version der Struktur; steigt, wenn sich Felder ändern.

2: Qualitätsdaten (``pruefplan``, ``pruefungen_faellig``, ``pruefungen``, ``abweichungen``,
``stoermeldungen``, ``vorstufen``) und ``lot_id`` im Verbrauch.
"""


def _zahl(wert: Decimal | None) -> str | None:
    return None if wert is None else format(wert.normalize(), "f")


def _zeit(wert: datetime | None) -> str | None:
    return None if wert is None else wert.astimezone(UTC).isoformat()


def _datum(wert: date | None) -> str | None:
    return None if wert is None else wert.isoformat()


def _pruefung(p: qm.PruefungMitMerkmalen) -> dict[str, Any]:
    return {
        "id": str(p.pruefung.id),
        "zeitpunkt": _zeit(p.pruefung.zeitpunkt),
        "benutzer": p.pruefung.benutzer,
        "io": p.pruefung.io,
        "kommentar": p.pruefung.kommentar,
        "merkmale": [
            {
                "name": m.name,
                "art": m.art,
                "einheit": m.einheit,
                "soll": _zahl(m.sollwert),
                "min": _zahl(m.toleranz_min),
                "max": _zahl(m.toleranz_max),
                "stichprobe": m.stichprobe,
                "werte": [_zahl(w) for w in m.werte],
                "fehlerhaft": m.fehlerhaft,
                "io": m.io,
            }
            for m in p.merkmale
        ],
    }


async def _qualitaet(
    session: AsyncSession, auftrag: JobOrder, erzeugnis: MaterialLot | None
) -> dict[str, Any]:
    """Was die Qualität zum Auftrag festgehalten hat – auch noch nach seinem Ende."""
    stand = await qm.pruefstand_auftrag(session, auftrag)
    bezug = [Abweichung.job_order_id == auftrag.id]
    if erzeugnis is not None:
        bezug.append(Abweichung.lot_id == erzeugnis.id)
    gemeldet = await session.scalars(
        select(Abweichung).where(or_(*bezug)).order_by(Abweichung.jahr, Abweichung.lfd)
    )
    stoerungen = await session.scalars(
        select(Stoermeldung)
        .where(Stoermeldung.job_order_id == auftrag.id)
        .order_by(Stoermeldung.jahr, Stoermeldung.lfd)
    )
    vorstufen = [] if erzeugnis is None else await chargen.vorstufen(session, erzeugnis.id)
    return {
        "pruefplan": (
            {
                "id": str(stand.plan.plan.id),
                "bezeichnung": stand.plan.plan.bezeichnung,
                "intervall_menge": _zahl(stand.plan.plan.intervall_menge),
            }
            if stand.plan
            else None
        ),
        "pruefungen_faellig": stand.faellig,
        "pruefungen": [_pruefung(p) for p in stand.pruefungen],
        "abweichungen": [
            {
                "id": str(a.id),
                "nummer": abweichung_domain.nummer(a.jahr, a.lfd),
                "titel": a.titel,
                "beschreibung": a.beschreibung,
                "quelle": a.quelle,
                "status": a.status,
                "klasse": a.klasse,
                "pruefung_id": str(a.pruefung_id) if a.pruefung_id else None,
                "gemeldet_am": _zeit(a.erstellt_am),
                "gemeldet_von": a.gemeldet_von,
                "ursache": a.ursache,
                "massnahme": a.massnahme,
                "abgeschlossen_am": _zeit(a.abgeschlossen_am),
                "abgeschlossen_von": a.abgeschlossen_von,
            }
            for a in gemeldet
        ],
        "stoermeldungen": [
            {
                "id": str(s.id),
                "nummer": stoerung_domain.nummer(s.jahr, s.lfd),
                "titel": s.titel,
                "beschreibung": s.beschreibung,
                "status": s.status,
                "gemeldet_am": _zeit(s.erstellt_am),
                "gemeldet_von": s.gemeldet_von,
                "behoben_am": _zeit(s.behoben_am),
                "behoben_von": s.behoben_von,
                "massnahme": s.massnahme,
            }
            for s in stoerungen
        ],
        "vorstufen": [
            {
                "lot_id": str(c.lot.id),
                "charge": c.lot.chargennr,
                "material_id": str(c.material.id),
                "material": c.material.nummer,
                "bezeichnung": c.material.bezeichnung,
                "status": c.lot.status,
                # Steigt mit jeder Änderung: So ist „frei und erneut gesperrt“ erkennbar.
                "version": c.lot.version,
                "verfall": _datum(c.lot.verfall),
                "offene_abweichungen": (
                    await abweichungen.offene_nummern(session, c.lot)
                    if c.offene_abweichungen
                    else []
                ),
            }
            for c in vorstufen
        ],
    }


async def ausfuehrung_lesen(session: AsyncSession, auftrag_id: uuid.UUID) -> dict[str, Any]:
    """Auftrag, Rezeptur, Schritte mit Soll/Ist, Mengen, Chargen, Stillstände und Qualitätsdaten.

    Die Qualitätsdaten ändern sich auch nach dem Auftragsende: Prüfungen und Abweichungen kommen
    hinzu, verarbeitete Chargen (``vorstufen``, alle Stufen) werden gesperrt oder wieder frei.
    ``pruefungen_faellig`` richtet sich nach dem derzeit aktiven Prüfplan.
    """
    a = await ausfuehrung._lade(session, auftrag_id)
    u = a.uebersicht
    return {
        "format": FORMAT,
        "auftrag": {
            "id": str(u.auftrag.id),
            "erp_nr": u.auftrag.erp_nr,
            "status": u.auftrag.status,
            "sollmenge": _zahl(u.auftrag.sollmenge),
            "termin": _zeit(u.auftrag.termin),
        },
        "material": {
            "id": str(u.material.id),
            "nummer": u.material.nummer,
            "bezeichnung": u.material.bezeichnung,
            "einheit": u.material.einheit,
        },
        "rezeptur": {
            "id": str(u.rezeptur.id),
            "bezeichnung": u.rezeptur.bezeichnung,
            "version": u.rezeptur.version_nr,
            "status": u.rezeptur.status,
        },
        "linie": (
            {"uns_pfad": u.equipment.uns_pfad, "bezeichnung": u.equipment.bezeichnung}
            if u.equipment
            else None
        ),
        "rueckmeldung": (
            {
                "start": _zeit(a.rueckmeldung.start),
                "ende": _zeit(a.rueckmeldung.ende),
                "istmenge": _zahl(a.rueckmeldung.istmenge),
                "ausschuss": _zahl(a.rueckmeldung.ausschuss),
            }
            if a.rueckmeldung
            else None
        ),
        "schritte": [
            {
                "nr": s.segment.reihenfolge,
                "bezeichnung": s.segment.bezeichnung,
                "anweisung": s.segment.anweisung,
                "quittierpflicht": s.segment.quittierpflicht,
                "sollparameter": [
                    {
                        "name": p.name,
                        "soll": _zahl(p.sollwert),
                        "einheit": p.einheit,
                        "min": _zahl(p.toleranz_min),
                        "max": _zahl(p.toleranz_max),
                        "quelle": p.quelle,
                    }
                    for p in s.sollparameter
                ],
                "quittung": (
                    {
                        "zeitpunkt": _zeit(s.quittung.quittiert_am),
                        "benutzer": s.quittung.benutzer,
                        "istwerte": dict(s.quittung.istwerte),
                        "herkunft": dict(s.quittung.herkunft),
                        "abweichung": s.quittung.abweichung,
                        "kommentar": s.quittung.kommentar,
                    }
                    if s.quittung
                    else None
                ),
            }
            for s in a.schritte
        ],
        "buchungen": [
            {
                "zeitpunkt": _zeit(b.zeitpunkt),
                "menge": _zahl(b.menge),
                "ausschuss": _zahl(b.ausschuss),
                "kommentar": b.kommentar,
                "benutzer": b.benutzer,
            }
            for b in a.buchungen
        ],
        "verbrauch": [
            {
                "zeitpunkt": _zeit(v.buchung.zeitpunkt),
                "material_id": str(v.lot.material_id),
                "lot_id": str(v.lot.id),
                "charge": v.lot.chargennr,
                "menge": _zahl(v.buchung.menge),
                "kommentar": v.buchung.kommentar,
                "benutzer": v.buchung.benutzer,
            }
            for v in a.chargen.verbraeuche
        ],
        "positionen": [
            {
                "nummer": p.nummer,
                "bezeichnung": p.bezeichnung,
                "einheit": p.einheit,
                "chargenpflichtig": p.chargenpflichtig,
                "soll": _zahl(p.soll),
            }
            for p in a.chargen.positionen
        ],
        "erzeugnis_charge": a.chargen.erzeugnis.chargennr if a.chargen.erzeugnis else None,
        "stillstaende": [
            {
                "beginn": _zeit(st.stillstand.beginn),
                "ende": _zeit(st.stillstand.ende),
                "grund": st.grund.code,
                "grund_bezeichnung": st.grund.bezeichnung,
                "geplant": st.grund.geplant,
                "kommentar": st.stillstand.kommentar,
                "benutzer": st.stillstand.benutzer,
            }
            for st in a.stillstaende
        ],
        **await _qualitaet(session, u.auftrag, a.chargen.erzeugnis),
    }


async def betroffene_auftraege(session: AsyncSession, event: EventDaten) -> list[uuid.UUID]:
    """Aufträge, deren Ausführungsdaten (:func:`ausfuehrung_lesen`) das Event ändern kann.

    Neben dem Auftrag des Events sind das bei Chargen – gesperrt, freigegeben, zurückgerufen oder
    mit Abweichung – alle Aufträge, in deren Erzeugnis die Charge über beliebig viele Stufen
    steckt. Für ``on_event``, um abgeleitete Daten nachzuführen.
    """
    auftraege = {event.job_order_id} if event.job_order_id else set()
    bereich, _, vorgang = event.typ.partition(".")
    kennung = event.payload.get("ausloeser" if vorgang == "rueckruf" else "id")
    lots: set[uuid.UUID] = set()
    if kennung and bereich == "charge":
        lots.add(uuid.UUID(str(kennung)))
    elif kennung and bereich in ("abweichung", "pruefung"):
        bezug = await session.get(
            Abweichung if bereich == "abweichung" else Pruefung, uuid.UUID(str(kennung))
        )
        if isinstance(bezug, Abweichung | Pruefung):
            if bezug.job_order_id:
                auftraege.add(bezug.job_order_id)
            if bezug.lot_id:
                lots.add(bezug.lot_id)
    if auftraege:  # Eine Abweichung am Auftrag betrifft auch, was aus seinem Erzeugnis wurde.
        lots.update(
            await session.scalars(
                select(MaterialLot.id).where(MaterialLot.auftrag_id.in_(auftraege))
            )
        )
    for lot_id in lots:
        auftraege.update(await chargen.auftraege_mit_charge(session, lot_id))
    return sorted(auftraege)
