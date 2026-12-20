# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV-Liste von Werken, Bereichen, Linien und Maschinen (Aufbau: ``docs/anlagen-import.md``)."""

from app.domain.anlagenimport import AnlagenZeile
from app.integrations.csv_datei import decode, lies_csv

SPALTEN = {
    "ebene": "Ebene",
    "kennung": "Kennung",
    "bezeichnung": "Bezeichnung",
    "uebergeordnet": "Übergeordnet",
}

VORLAGE = (
    "\r\n".join(
        (
            ";".join(SPALTEN.values()),
            "Werk;beispielwerk;Beispielwerk;",
            "Bereich;mischerei;Mischerei;beispielwerk",
            "Linie;linie1;Mischlinie 1;beispielwerk/mischerei",
            "Maschine;mischer1;Mischer 1 (Öldosierung);beispielwerk/mischerei/linie1",
            "Maschine;waage1;Bodenwaage;beispielwerk/mischerei/linie1",
        )
    )
    + "\r\n"
).encode("utf-8-sig")
"""Mit BOM, damit Excel die Umlaute erkennt."""


def parse_anlagen(data: bytes, *, max_zeilen: int = 10_000) -> list[AnlagenZeile]:
    """Semikolon oder Komma, erkannt an der Kopfzeile; ungültige Dateien → ``CsvDateiFehler``."""
    text = decode(data)
    kopf = text.partition("\n")[0]
    return [
        AnlagenZeile(
            zeile=nummer,
            ebene=felder["ebene"],
            kennung=felder["kennung"],
            bezeichnung=felder["bezeichnung"],
            uebergeordnet=felder["uebergeordnet"],
            formfehler="Mehr Zellen als Spalten – Trennzeichen im Text?" if zu_viele else "",
        )
        for nummer, felder, zu_viele in lies_csv(
            text,
            spalten=SPALTEN,
            pflichtfelder=SPALTEN,
            trennzeichen="," if kopf.count(",") > kopf.count(";") else ";",
            max_zeilen=max_zeilen,
            zeilenart="Anlagenzeilen",
        )
    ]
