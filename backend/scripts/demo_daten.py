# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Legt Demodaten an: ein Werk mit Misch- und Montagelinie, Materialien, Rezepturen, Chargen,
Prüfpläne mit Prüfungen, Aufträge in allen Status und einen Produktionsverlauf der letzten
7 Tage (``scripts.demo_verlauf``) für Dashboard und Regelkarte.

Läuft über die Services (gleiche Regeln, Events und Änderungslog wie die API).
Idempotent: ist das Demomaterial schon vorhanden, wird nur der Verlauf ergänzt.
Mischlinie 1 bleibt frei – dort läuft die Vorführung mit der Waage (und die Stack-E2E).

Aufruf im Stack: sh demo.sh im Ordner deploy (mit --neu zurücksetzen), einzeln:
docker compose run --rm migrate python -m scripts.demo_daten
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from decimal import Decimal as D

from sqlalchemy import select

from app.config import DatabaseSettings
from app.db.models import Equipment, JobOrder, Material, MaterialLot
from app.db.session import create_engine, create_sessionmaker
from app.domain.auftrag import AuftragsZeile
from app.domain.enums import (
    AbweichungsKlasse,
    EquipmentType,
    ImportQuelle,
    IntervallArt,
    JobOrderStatus,
    MaterialRole,
    MerkmalArt,
    PruefAnlass,
    Role,
)
from app.domain.permissions import Principal
from app.domain.qm import Eingabe, Merkmal
from app.domain.rezeptur import Arbeitsschritt, RezepturInhalt, Sollparameter, Stuecklistenposition
from app.services import (
    abweichungen,
    auftraege,
    ausfuehrung,
    chargen,
    equipment,
    leitstand,
    materialien,
    qm,
    rezepturen,
    stillstandsgruende,
    stoerungen,
    wartung,
)
from app.services.common import Sessionmaker
from scripts import demo_verlauf

DEMO = Principal(
    subject="system:demo-daten",
    username="demo-daten",
    name="Demodaten",
    roles=frozenset({Role.ADMIN}),
)
WERKER = Principal(
    subject="system:demo-werker",
    username="demo-werker",
    name="Demo Werker",
    roles=frozenset({Role.WERKER}),
)
QUALITAET = Principal(
    subject="system:demo-qualitaet",
    username="demo-qualitaet",
    name="Demo Qualität",
    roles=frozenset({Role.QUALITAET}),
)
INSTANDHALTUNG = Principal(
    subject="system:demo-instandhaltung",
    username="demo-instandhaltung",
    name="Demo Instandhaltung",
    roles=frozenset({Role.INSTANDHALTUNG}),
)


async def _anlagen(sm: Sessionmaker) -> dict[str, Equipment]:
    struktur = [
        (None, EquipmentType.WERK, "werk1", "Werk Süd"),
        ("werk1", EquipmentType.BEREICH, "mischerei", "Mischerei"),
        ("werk1/mischerei", EquipmentType.LINIE, "linie1", "Mischlinie 1"),
        ("werk1/mischerei/linie1", EquipmentType.MASCHINE, "mischer1", "Mischer 1"),
        ("werk1/mischerei/linie1", EquipmentType.MASCHINE, "waage1", "Waage 1 (Mettler)"),
        ("werk1/mischerei", EquipmentType.LINIE, "linie2", "Mischlinie 2"),
        ("werk1", EquipmentType.BEREICH, "montage", "Montage"),
        ("werk1/montage", EquipmentType.LINIE, "linie-a", "Montagelinie A"),
    ]
    angelegt: dict[str, Equipment] = {}
    for parent, typ, kennung, bezeichnung in struktur:
        e = await equipment.create_equipment(
            sm,
            DEMO,
            parent_id=angelegt[parent].id if parent else None,
            typ=typ,
            kennung=kennung,
            bezeichnung=bezeichnung,
        )
        angelegt[e.uns_pfad] = e
    return angelegt


async def _material(
    sm: Sessionmaker, nummer: str, bezeichnung: str, einheit: str = "kg", charge: bool = True
) -> Material:
    return await materialien.create_material(
        sm, DEMO, nummer=nummer, bezeichnung=bezeichnung, einheit=einheit, chargenpflichtig=charge
    )


WAAGE = "werk1/mischerei/linie1/waage1/gewicht"


def _p(
    name: str,
    soll: str,
    einheit: str,
    low: str | None = None,
    high: str | None = None,
    quelle: str | None = None,
) -> Sollparameter:
    return Sollparameter(
        name,
        Decimal(soll),
        einheit,
        Decimal(low) if low else None,
        Decimal(high) if high else None,
        quelle,
    )


async def _rezeptur(
    sm: Sessionmaker,
    material: Material,
    bezeichnung: str,
    inhalt: RezepturInhalt,
    *,
    freigeben: bool,
    ideal_leistung_je_h: str | None = None,
) -> None:
    detail = await rezepturen.create_rezeptur(
        sm,
        DEMO,
        material_id=material.id,
        bezeichnung=bezeichnung,
        ideal_leistung_je_h=Decimal(ideal_leistung_je_h) if ideal_leistung_je_h else None,
    )
    detail = await rezepturen.replace_inhalt(
        sm, DEMO, detail.rezeptur.id, detail.rezeptur.version, inhalt
    )
    if freigeben:
        await rezepturen.release(sm, DEMO, detail.rezeptur.id, detail.rezeptur.version)


async def _auftrag(sm: Sessionmaker, erp_nr: str) -> JobOrder:
    treffer, _ = await auftraege.list_auftraege(
        sm, status=None, equipment_id=None, suche=erp_nr, limit=1, offset=0
    )
    return treffer[0].auftrag


async def _freigeben(sm: Sessionmaker, erp_nr: str) -> JobOrder:
    auftrag = await _auftrag(sm, erp_nr)
    uebersicht = await auftraege.statuswechsel(
        sm, DEMO, auftrag.id, auftrag.version, JobOrderStatus.FREIGEGEBEN
    )
    return uebersicht.auftrag


async def _starten(sm: Sessionmaker, erp_nr: str) -> uuid.UUID:
    auftrag = await _freigeben(sm, erp_nr)
    await ausfuehrung.starten(sm, WERKER, auftrag.id, auftrag.version, None)
    return auftrag.id


async def _version(sm: Sessionmaker, auftrag_id: uuid.UUID) -> int:
    return (await ausfuehrung.ausfuehrung(sm, auftrag_id)).uebersicht.auftrag.version


async def _buchen(sm: Sessionmaker, auftrag_id: uuid.UUID, gut: str, aus: str, text: str) -> None:
    await ausfuehrung.buchen(sm, WERKER, auftrag_id, uuid.uuid4(), Decimal(gut), Decimal(aus), text)


async def _quittieren(
    sm: Sessionmaker, auftrag_id: uuid.UUID, schritt: int, istwerte: dict[str, str] | None = None
) -> None:
    werte = {name: Decimal(w) for name, w in (istwerte or {}).items()}
    await ausfuehrung.quittieren(sm, WERKER, auftrag_id, schritt, werte, "")


async def _pruefplaene(sm: Sessionmaker, rohstoff: Material, baugruppe: Material) -> None:
    """Wareneingang Paprika (je Charge) und Fertigung Baugruppe (alle 50 Stk).

    Die Mischung bleibt ohne Fertigungsprüfung: ihre Erzeugnis-Charge gibt die Qualität in der
    Vorführung (und in der Stack-E2E) direkt frei.
    """
    await qm.create_pruefplan(
        sm,
        DEMO,
        material_id=rohstoff.id,
        anlass=PruefAnlass.WARENEINGANG,
        bezeichnung="Wareneingang Paprika",
        intervall_menge=None,
        merkmale=[
            Merkmal("Feuchte", MerkmalArt.QUANTITATIV, "%", D("9"), D("8"), D("10"), 3),
            Merkmal("Fremdkörper", MerkmalArt.ATTRIBUTIV, stichprobe=5),
        ],
    )
    await qm.create_pruefplan(
        sm,
        DEMO,
        material_id=baugruppe.id,
        anlass=PruefAnlass.FERTIGUNG,
        bezeichnung="Inprozesskontrolle Schaltkasten",
        intervall_menge=D("50"),
        merkmale=[
            Merkmal(
                "Drehmoment Nachprüfung",
                MerkmalArt.QUANTITATIV,
                "Nm",
                D("2.5"),
                D("2.3"),
                D("2.7"),
                3,
            ),
            Merkmal("Sichtprüfung Gehäuse", MerkmalArt.ATTRIBUTIV, stichprobe=5),
        ],
    )


async def _wareneingangspruefung(
    sm: Sessionmaker,
    lot_id: uuid.UUID,
    feuchte: tuple[str, ...],
    fehlerhaft: int,
    kommentar: str = "",
) -> None:
    await qm.pruefung_charge(
        sm,
        DEMO,
        lot_id,
        pruefung_id=uuid.uuid4(),
        eingaben={
            "Feuchte": Eingabe(tuple(D(w) for w in feuchte)),
            "Fremdkörper": Eingabe(fehlerhaft=fehlerhaft),
        },
        kommentar=kommentar,
    )


async def _instandhaltung(sm: Sessionmaker, anlagen: dict[str, Equipment]) -> None:
    """Wartungspläne in jedem Zustand und Störmeldungen (eine offen, eine behoben)."""
    jetzt = datetime.now(UTC)
    tage, stunden, menge = IntervallArt.TAGE, IntervallArt.BETRIEBSSTUNDEN, IntervallArt.STUECKZAHL
    plaene = [
        # Pfad, Bezeichnung, Anweisung, Art, Intervall, Vorwarnung, letzte Wartung vor … Tagen
        (
            "werk1/mischerei/linie1/mischer1",
            "Mischwerkzeug prüfen und reinigen",
            "Mischer sperren, Werkzeug auf Verschleiß und Anhaftungen prüfen, reinigen.",
            tage,
            "7",
            "1",
            7.5,
        ),
        (
            "werk1/mischerei/linie1/waage1",
            "Waage mit Prüfgewicht kontrollieren",
            "Prüfgewicht 50 kg auflegen; Abweichung > 0,05 kg: Waage sperren, Service rufen.",
            tage,
            "30",
            "5",
            27,
        ),
        (
            "werk1/mischerei/linie2",
            "Getriebeöl Mischer wechseln",
            "Öl ablassen, Filter tauschen, 2 l Getriebeöl CLP 220 einfüllen.",
            stunden,
            "500",
            "50",
            60,
        ),
        (
            "werk1/montage/linie-a",
            "Schrauber-Drehmoment prüfen",
            "Mit Messschlüssel an 5 Verschraubungen prüfen, Soll 2,5 Nm ± 0,1.",
            menge,
            "500",
            "50",
            10,
        ),
        (
            "werk1/montage/linie-a",
            "Sichtprüfung Schutzgitter",
            "Gitter, Türschalter und Not-Aus auf Funktion prüfen.",
            tage,
            "1",
            "0.25",
            1,
        ),
    ]
    sichtpruefung = None
    for pfad, bezeichnung, anweisung, art, intervall, vorwarnung, vor_tagen in plaene:
        ansicht = await wartung.anlegen(
            sm,
            INSTANDHALTUNG,
            equipment_id=anlagen[pfad].id,
            daten=wartung.PlanDaten(
                bezeichnung, anweisung, art, Decimal(intervall), Decimal(vorwarnung)
            ),
            letzte_wartung=jetzt - timedelta(days=vor_tagen),
        )
        sichtpruefung = ansicht.plan.id
    if sichtpruefung:  # die tägliche Sichtprüfung ist heute erledigt
        await wartung.durchfuehren(
            sm,
            INSTANDHALTUNG,
            sichtpruefung,
            wartung_id=uuid.uuid4(),
            kommentar="Alles in Ordnung",
        )

    # Offen: zur unterbrochenen Mischlinie 2 (gehört zu ihrem offenen Stillstand).
    await stoerungen.melden(
        sm,
        WERKER,
        meldung_id=uuid.uuid4(),
        equipment_id=anlagen["werk1/mischerei/linie2"].id,
        titel="Öldosierung undicht",
        beschreibung="Unter der Dosierpumpe steht Öl, Verschraubung am Saugschlauch tropft.",
    )
    # Behoben: Lichtschranke der Montagelinie
    licht = await stoerungen.melden(
        sm,
        WERKER,
        meldung_id=uuid.uuid4(),
        equipment_id=anlagen["werk1/montage/linie-a"].id,
        titel="Lichtschranke löst ohne Grund aus",
        beschreibung="",
    )
    angenommen = await stoerungen.annehmen(
        sm, INSTANDHALTUNG, licht.meldung.id, licht.meldung.version
    )
    await stoerungen.beheben(
        sm,
        INSTANDHALTUNG,
        licht.meldung.id,
        angenommen.meldung.version,
        massnahme="Sender verschmutzt – gereinigt und neu ausgerichtet",
    )


async def _leitstand(sm: Sessionmaker, anlagen: dict[str, Equipment]) -> None:
    """Warteschlangen im Leitstand: Mischlinie 1 und Montagelinie A in fester Reihenfolge."""
    for pfad, nummern in (
        ("werk1/mischerei/linie1", ("4500123987", "4500123989")),
        ("werk1/montage/linie-a", ("4500124002", "4500124003")),
    ):
        folge = [await _auftrag(sm, nr) for nr in nummern]
        await leitstand.reihenfolge_setzen(
            sm, DEMO, anlagen[pfad].id, [(a.id, a.version) for a in folge]
        )


async def _betrieb_heute(sm: Sessionmaker, lots: dict[str, MaterialLot]) -> None:
    """Der laufende Tag an Mischlinie 2 und Montagelinie A, über die Terminal-Services.

    Ergibt Aufträge in jedem Status (neu, freigegeben, laufend, unterbrochen, beendet),
    eine Genealogie Rohstoff → Mischung und Ausschuss mit Kommentar, wie ihn das
    Beispiel-Plugin ``pflichtkommentar`` verlangt.
    """

    async def verbrauchen(auftrag_id: uuid.UUID, nummer: str, menge: str) -> None:
        await ausfuehrung.verbrauchen(
            sm,
            WERKER,
            auftrag_id,
            buchung_id=uuid.uuid4(),
            lot_id=lots[nummer].id,
            menge=Decimal(menge),
            kommentar="",
        )

    # Mischlinie 2: eine Charge komplett gefertigt (beendet) …
    fertig = await _starten(sm, "4500123986")
    for nummer, menge in (("200-1001", "50"), ("200-1002", "8"), ("200-1010", "1.2")):
        await verbrauchen(fertig, nummer, menge)
    await _quittieren(sm, fertig, 1)
    await _quittieren(sm, fertig, 2, {"Gewicht": "50.05"})
    await _quittieren(sm, fertig, 3, {"Salz": "8.01", "Öl": "1.2"})
    await _quittieren(sm, fertig, 4, {"Dauer": "12", "Drehzahl": "42"})
    await _quittieren(sm, fertig, 5)
    await _buchen(sm, fertig, "58.8", "0.4", "Rückstellproben und Anhaftungen im Mischer")
    await ausfuehrung.beenden(sm, WERKER, fertig, await _version(sm, fertig))

    # … und die nächste wartet auf Material (unterbrochen).
    gruende = {g.code: g for g in await stillstandsgruende.list_gruende(sm, aktiv=True)}
    wartet = await _starten(sm, "4500123988")
    await verbrauchen(wartet, "200-1001", "50")
    await _quittieren(sm, wartet, 1)
    await _quittieren(sm, wartet, 2, {"Gewicht": "49.9"})
    await ausfuehrung.unterbrechen(
        sm,
        WERKER,
        wartet,
        await _version(sm, wartet),
        gruende["MATERIAL"].id,
        "Rapsöl-Gebinde undicht, Ersatz ist angefordert",
    )

    # Montagelinie A: läuft, Verschrauben quittiert, Sichtprüfung offen; die erste
    # Inprozesskontrolle (alle 50 Stk) ist fällig – das Terminal zeigt sie an.
    montage = await _starten(sm, "4500124001")
    await _quittieren(sm, montage, 1)
    await _quittieren(sm, montage, 2, {"Drehmoment": "2.48"})
    await _buchen(sm, montage, "36", "0", "")
    await _buchen(sm, montage, "0", "2", "Gewinde am Gehäuse ausgerissen")

    # Abweichungen: eine offene vom Terminal der Montagelinie, eine abgeschlossene aus der
    # Mischlinie (die zur n. i. O.-Paprika-Lieferung entsteht automatisch).
    await abweichungen.melden(
        sm,
        WERKER,
        abweichung_id=uuid.uuid4(),
        titel="Schrauber 2: Drehmoment schwankt",
        beschreibung="Anzeige springt beim Anziehen zwischen 2,3 und 2,7 Nm – bitte prüfen.",
        job_order_id=montage,
        lot_id=None,
        equipment_id=None,
    )
    oel = await abweichungen.melden(
        sm,
        WERKER,
        abweichung_id=uuid.uuid4(),
        titel="Rapsöl von Hand nachdosiert",
        beschreibung="Dosierpumpe hat Luft gezogen, 0,1 kg Öl von Hand nachdosiert und gewogen.",
        job_order_id=fertig,
        lot_id=None,
        equipment_id=None,
    )
    await abweichungen.abschliessen(
        sm,
        QUALITAET,
        oel.abweichung.id,
        oel.abweichung.version,
        klasse=AbweichungsKlasse.GERING,
        ursache="Ansaugleitung der Dosierpumpe undicht",
        massnahme="Leitung getauscht; Sollmenge eingehalten, kein Einfluss auf die Qualität",
    )


async def anlegen(sm: Sessionmaker) -> str:
    """Legt die Demodaten an; Rückgabe: Zusammenfassung für die Konsole."""
    async with sm() as session:
        vorhanden = await session.scalar(select(Material).where(Material.nummer == "100-4711"))
    if vorhanden:
        # Ältere Demo-Installationen bekommen den OEE-Verlauf nachgetragen.
        anzahl = await demo_verlauf.anlegen(sm, DEMO)
        return f"Demodaten sind schon vorhanden – Verlauf: {anzahl} Aufträge ergänzt."

    anlagen = await _anlagen(sm)

    paprika = await _material(sm, "200-1001", "Paprika edelsüß gemahlen")
    salz = await _material(sm, "200-1002", "Speisesalz fein")
    oel = await _material(sm, "200-1010", "Rapsöl raffiniert")
    mischung = await _material(sm, "100-4711", "Gewürzmischung Paprika edelsüß")
    await _material(sm, "100-4712", "Gewürzmischung Curry (ohne Rezeptur)")
    gehaeuse = await _material(sm, "400-0001", "Gehäuse Unterteil", "Stk", charge=False)
    baugruppe = await _material(sm, "300-0815", "Baugruppe Schaltkasten A", "Stk", charge=False)

    mischen = RezepturInhalt(
        schritte=(
            Arbeitsschritt("Rohstoffe bereitstellen", "Chargen scannen und bereitlegen."),
            Arbeitsschritt(
                "Paprika einwiegen",
                "Auf Waage 1 einwiegen.",
                sollparameter=(
                    # Simulator-Waage (edge/config.demo.yaml) – Istwert per Knopf übernehmen.
                    _p("Gewicht", "50", "kg", "49.75", "50.25", WAAGE),
                ),
            ),
            Arbeitsschritt(
                "Salz und Öl einwiegen",
                sollparameter=(
                    _p("Salz", "8", "kg", "7.95", "8.05"),
                    _p("Öl", "1.2", "kg", "1.18", "1.22"),
                ),
            ),
            Arbeitsschritt(
                "Mischen",
                "Deckel schließen, Mischer starten.",
                quittierpflicht=True,
                sollparameter=(
                    _p("Dauer", "12", "min", "11", "13"),
                    _p("Drehzahl", "42", "U/min", "40", "45"),
                ),
            ),
            Arbeitsschritt("Abfüllen und Probe ziehen", "2 × 100 g Rückstellprobe.", True),
        ),
        stueckliste=(
            Stuecklistenposition(paprika.id, MaterialRole.VERBRAUCH, Decimal("50"), 2),
            Stuecklistenposition(salz.id, MaterialRole.VERBRAUCH, Decimal("8"), 3),
            Stuecklistenposition(oel.id, MaterialRole.VERBRAUCH, Decimal("1.2"), 3),
            Stuecklistenposition(mischung.id, MaterialRole.ERZEUGNIS, Decimal("59.2"), 5),
        ),
    )
    await _rezeptur(
        sm, mischung, "Standard 59,2 kg", mischen, freigeben=True, ideal_leistung_je_h="240"
    )
    # Version 2 als Entwurf – zum Ausprobieren der Freigabe durch die Qualität.
    await _rezeptur(
        sm,
        mischung,
        "Standard 59,2 kg (längere Mischzeit)",
        mischen,
        freigeben=False,
        ideal_leistung_je_h="220",
    )

    montage = RezepturInhalt(
        schritte=(
            Arbeitsschritt("Gehäuse einlegen"),
            Arbeitsschritt(
                "Verschrauben",
                sollparameter=(_p("Drehmoment", "2.5", "Nm", "2.3", "2.7"),),
                quittierpflicht=True,
            ),
            Arbeitsschritt("Sichtprüfung", quittierpflicht=True),
        ),
        stueckliste=(
            Stuecklistenposition(gehaeuse.id, MaterialRole.VERBRAUCH, Decimal("1"), 1),
            Stuecklistenposition(baugruppe.id, MaterialRole.ERZEUGNIS, Decimal("1")),
        ),
    )
    await _rezeptur(
        sm, baugruppe, "Montage Standard", montage, freigeben=True, ideal_leistung_je_h="30"
    )
    await _pruefplaene(sm, paprika, baugruppe)

    morgen = datetime.now(UTC).replace(hour=5, minute=0, second=0, microsecond=0)
    zeilen = [
        AuftragsZeile(
            0, "4500123986", "100-4711", Decimal("59.2"), "kg", morgen, "werk1/mischerei/linie2"
        ),
        AuftragsZeile(
            1, "4500123987", "100-4711", Decimal("1200"), "kg", morgen, "werk1/mischerei/linie1"
        ),
        AuftragsZeile(
            2,
            "4500123988",
            "100-4711",
            Decimal("600"),
            "kg",
            morgen + timedelta(hours=8),
            "werk1/mischerei/linie2",
        ),
        AuftragsZeile(
            3,
            "4500124002",
            "300-0815",
            Decimal("250"),
            "Stk",
            morgen + timedelta(days=1),
            "werk1/montage/linie-a",
        ),
        AuftragsZeile(
            4, "4500124001", "300-0815", Decimal("120"), "Stk", morgen, "werk1/montage/linie-a"
        ),
        # Für den Leitstand: Folgeaufträge in der Warteschlange und einer noch ohne Linie.
        AuftragsZeile(
            5,
            "4500123989",
            "100-4711",
            Decimal("2400"),
            "kg",
            morgen + timedelta(days=2),
            "werk1/mischerei/linie1",
        ),
        AuftragsZeile(
            6,
            "4500124003",
            "300-0815",
            Decimal("300"),
            "Stk",
            morgen + timedelta(hours=12),
            "werk1/montage/linie-a",
        ),
        AuftragsZeile(
            7, "4500123990", "100-4711", Decimal("1800"), "kg", morgen + timedelta(days=3)
        ),
    ]
    bericht = await auftraege.import_zeilen(sm, DEMO, quelle=ImportQuelle.REST, zeilen=zeilen)
    await _freigeben(sm, "4500123987")
    await _freigeben(sm, "4500123989")

    # Freigegebene Rohstoff-Chargen: am Terminal scannen, Rückverfolgung zeigt die Herkunft.
    heute = datetime.now(UTC).date()
    lots: dict[str, MaterialLot] = {}
    for material, chargennr, menge, verfall in (
        (paprika, "CH-2026-10-0417", "500", 365),
        (salz, "CH-2026-09-2231", "200", 730),
        (oel, "CH-2026-10-0888", "100", 180),
    ):
        charge = await chargen.wareneingang(
            sm,
            DEMO,
            material_id=material.id,
            chargennr=chargennr,
            menge=Decimal(menge),
            verfall=heute + timedelta(days=verfall),
        )
        if material.id == paprika.id:  # Prüfplan Wareneingang: erst prüfen, dann freigeben
            await _wareneingangspruefung(sm, charge.lot.id, ("9.1", "8.8", "9.3"), 0)
        charge = await chargen.status_setzen(
            sm, DEMO, charge.lot.id, charge.lot.version, "frei", "Demo: Wareneingang geprüft"
        )
        lots[material.nummer] = charge.lot
    # Zweite Paprika-Lieferung: Fremdkörper gefunden – bleibt gesperrt (n. i. O.).
    gesperrt = await chargen.wareneingang(
        sm,
        DEMO,
        material_id=paprika.id,
        chargennr="CH-2026-11-0233",
        menge=Decimal("250"),
        verfall=heute + timedelta(days=365),
    )
    await _wareneingangspruefung(
        sm,
        gesperrt.lot.id,
        ("9.4", "9.6", "9.2"),
        1,
        "Steinchen in Probe 3 – Lieferant informiert, Reklamation läuft",
    )

    await _betrieb_heute(sm, lots)
    await _leitstand(sm, anlagen)
    verlauf = await demo_verlauf.anlegen(sm, DEMO)
    await _instandhaltung(sm, anlagen)
    return (
        f"Demodaten angelegt: {len(anlagen)} Anlagen, 7 Materialien, 4 Chargen, "
        f"3 Rezepturversionen, 2 Prüfpläne, 3 Abweichungen, 5 Wartungspläne, "
        f"2 Störmeldungen, Aufträge {bericht.zaehler}, Verlauf {verlauf} Aufträge"
    )


async def main() -> None:
    engine = create_engine(DatabaseSettings())
    try:
        print(await anlegen(create_sessionmaker(engine)))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
