# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsames Einlesen der CSV-Importe: Kodierung, Kopfzeile, Leerzeilen, Zeilengrenze."""

import csv
import io
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping
from typing import NamedTuple


class CsvDateiFehler(ValueError):
    """Die Datei als Ganzes ist unbrauchbar (Kodierung, Kopfzeile, Größe)."""


KEINE_CSV = "Das ist keine CSV-Datei – in Excel als „CSV UTF-8“ speichern"


class CsvZeile(NamedTuple):
    nummer: int
    """Zeilennummer wie in Excel, die Kopfzeile ist Zeile 1."""
    felder: defaultdict[str, str]
    """Feld → Inhalt ohne Leerzeichen am Rand; fehlende Zellen und Spalten sind leer."""
    zu_viele_zellen: bool
    """Rechts von der letzten Spalte steht noch etwas, meist ein Trennzeichen im Text."""


def decode(data: bytes) -> str:
    """UTF-8 (mit/ohne BOM) oder Windows-1252, wie Excel speichert."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise CsvDateiFehler(KEINE_CSV) from None
    if "\x00" in text:  # Excel-Arbeitsmappe oder UTF-16 („Unicode-Text“)
        raise CsvDateiFehler(KEINE_CSV)
    return text


def lies_csv(
    text: str,
    *,
    spalten: Mapping[str, str],
    pflichtfelder: Collection[str],
    trennzeichen: str,
    max_zeilen: int,
    zeilenart: str,
) -> Iterator[CsvZeile]:
    """Liefert die nicht leeren Zeilen; ungültige Dateien → ``CsvDateiFehler``.

    ``spalten`` ordnet jedem Feld seine Überschrift zu (Groß-/Kleinschreibung egal).
    """
    reader = csv.reader(io.StringIO(text), delimiter=trennzeichen)
    try:
        header = next(reader, None)
        if header is None:
            raise CsvDateiFehler("Die Datei ist leer")
        index = {name.strip().lower(): i for i, name in enumerate(header)}
        fehlend = [
            spalte
            for feld, spalte in spalten.items()
            if feld in pflichtfelder and spalte.strip().lower() not in index
        ]
        if fehlend:
            raise CsvDateiFehler(
                f"Pflichtspalten fehlen: {', '.join(fehlend)} (gefunden: {', '.join(header)})"
            )
        positionen = {
            feld: index[spalte.strip().lower()]
            for feld, spalte in spalten.items()
            if spalte.strip().lower() in index
        }

        anzahl = 0
        for nummer, row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in row):
                continue
            anzahl += 1
            if anzahl > max_zeilen:
                raise CsvDateiFehler(f"Mehr als {max_zeilen} {zeilenart}")
            yield CsvZeile(
                nummer,
                defaultdict(
                    str,
                    {f: row[pos].strip() for f, pos in positionen.items() if pos < len(row)},
                ),
                any(cell.strip() for cell in row[len(header) :]),
            )
    except csv.Error as exc:
        raise CsvDateiFehler(f"Kein gültiges CSV (um Zeile {reader.line_num}): {exc}") from exc
