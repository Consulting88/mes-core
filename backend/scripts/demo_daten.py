# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Legt Demodaten an: ein Werk mit Misch- und Montagelinie, Materialien, Rezepturen, Aufträge
und einen Produktionsverlauf der letzten 7 Tage (``scripts.demo_verlauf``) für das Dashboard.

Läuft über die Services (gleiche Regeln, Events und Änderungslog wie die API).
Idempotent: ist das Demomaterial schon vorhanden, passiert nichts.

Aufruf im Stack: docker compose run --rm migrate python -m scripts.demo_daten
"""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.config import DatabaseSettings
from app.db.models import Equipment, Material
from app.db.session import create_engine, create_sessionmaker
from app.domain.auftrag import AuftragsZeile
from app.domain.enums import EquipmentType, ImportQuelle, JobOrderStatus, MaterialRole, Role
from app.domain.permissions import Principal
from app.domain.rezeptur import Arbeitsschritt, RezepturInhalt, Sollparameter, Stuecklistenposition
from app.services import auftraege, chargen, equipment, materialien, rezepturen
from app.services.common import Sessionmaker
from scripts import demo_verlauf

DEMO = Principal(
    subject="system:demo-daten",
    username="demo-daten",
    name="Demodaten",
    roles=frozenset({Role.ADMIN}),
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


async def main() -> None:
    engine = create_engine(DatabaseSettings())
    sm = create_sessionmaker(engine)
    try:
        async with sm() as session:
            vorhanden = await session.scalar(select(Material).where(Material.nummer == "100-4711"))
        if vorhanden:
            # Ältere Demo-Installationen bekommen den OEE-Verlauf nachgetragen.
            anzahl = await demo_verlauf.anlegen(sm, DEMO)
            print(f"Demodaten sind schon vorhanden – Verlauf: {anzahl} Aufträge ergänzt.")
            return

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

        morgen = datetime.now(UTC).replace(hour=5, minute=0, second=0, microsecond=0)
        zeilen = [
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
        ]
        bericht = await auftraege.import_zeilen(sm, DEMO, quelle=ImportQuelle.REST, zeilen=zeilen)
        erster, _ = await auftraege.list_auftraege(
            sm, status=None, equipment_id=None, suche="4500123987", limit=1, offset=0
        )
        await auftraege.statuswechsel(
            sm, DEMO, erster[0].auftrag.id, erster[0].auftrag.version, JobOrderStatus.FREIGEGEBEN
        )

        # Freigegebene Rohstoff-Chargen: am Terminal scannen, Rückverfolgung zeigt die Herkunft.
        heute = datetime.now(UTC).date()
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
            await chargen.status_setzen(
                sm, DEMO, charge.lot.id, charge.lot.version, "frei", "Demo: Wareneingang geprüft"
            )

        verlauf = await demo_verlauf.anlegen(sm, DEMO)
        print(
            f"Demodaten angelegt: {len(anlagen)} Anlagen, 7 Materialien, "
            f"3 Rezepturversionen, Aufträge {bericht.zaehler}, Verlauf {verlauf} Aufträge"
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
