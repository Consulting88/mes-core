# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV-Auftragsdateien, wie Excel sie im deutschen Mittelstand erzeugt.

Semikolon, Dezimalkomma, Datum TT.MM.JJJJ [HH:MM], UTF-8 (mit/ohne BOM) oder Windows-1252.
Spaltennamen sind konfigurierbar (``MES_CSV_SPALTEN``).
"""

import csv
import io
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.domain.auftrag import AuftragsZeile, ZeilenErgebnis
from app.domain.enums import ImportErgebnis

PFLICHTFELDER = ("erp_nr", "material", "menge", "einheit")
DATUMSFORMATE = ("%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


class CsvDateiFehler(ValueError):
    """Die Datei als Ganzes ist unbrauchbar (Kodierung, Kopfzeile, Größe)."""


def decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def parse_decimal(text: str) -> Decimal:
    """``1.200,5`` → 1200.5, ``1200.5`` → 1200.5, ``50`` → 50."""
    value = text.strip().replace(" ", "")
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    try:
        result = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"keine Zahl: {text!r}") from None
    if not result.is_finite():
        raise ValueError(f"keine Zahl: {text!r}")
    return result


def parse_termin(text: str, zone: ZoneInfo) -> datetime | None:
    value = text.strip()
    if not value:
        return None
    for fmt in DATUMSFORMATE:
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=zone)
        except ValueError:
            continue
    raise ValueError(f"Datum nicht lesbar: {text!r} (erwartet TT.MM.JJJJ [HH:MM])")


def parse_csv(
    data: bytes,
    *,
    spalten: Mapping[str, str],
    trennzeichen: str = ";",
    zeitzone: str = "Europe/Berlin",
    max_zeilen: int = 10_000,
) -> tuple[list[AuftragsZeile], list[ZeilenErgebnis]]:
    """Liefert gültige Zeilen und Fehler je Zeile; ungültige Dateien → ``CsvDateiFehler``."""
    zone = ZoneInfo(zeitzone)
    reader = csv.reader(io.StringIO(decode(data)), delimiter=trennzeichen)
    try:
        header = next(reader)
    except StopIteration:
        raise CsvDateiFehler("Die Datei ist leer") from None

    index = {name.strip().lower(): i for i, name in enumerate(header)}
    positions: dict[str, int] = {}
    fehlend = []
    for feld, spalte in spalten.items():
        if spalte.strip().lower() in index:
            positions[feld] = index[spalte.strip().lower()]
        elif feld in PFLICHTFELDER:
            fehlend.append(spalte)
    if fehlend:
        raise CsvDateiFehler(
            f"Pflichtspalten fehlen: {', '.join(fehlend)} (gefunden: {', '.join(header)})"
        )

    zeilen: list[AuftragsZeile] = []
    fehler: list[ZeilenErgebnis] = []
    for nummer, row in enumerate(reader, start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(zeilen) + len(fehler) >= max_zeilen:
            raise CsvDateiFehler(f"Mehr als {max_zeilen} Auftragszeilen")

        def cell(feld: str, row: list[str] = row) -> str:
            pos = positions.get(feld)
            return row[pos].strip() if pos is not None and pos < len(row) else ""

        erp_nr = cell("erp_nr")
        try:
            if not erp_nr:
                raise ValueError("Auftragsnummer fehlt")
            if not cell("material"):
                raise ValueError("Materialnummer fehlt")
            zeilen.append(
                AuftragsZeile(
                    zeile=nummer,
                    erp_nr=erp_nr,
                    material_nummer=cell("material"),
                    sollmenge=parse_decimal(cell("menge")),
                    einheit=cell("einheit"),
                    termin=parse_termin(cell("termin"), zone),
                    linie=cell("linie") or None,
                )
            )
        except ValueError as exc:
            fehler.append(ZeilenErgebnis(nummer, erp_nr, ImportErgebnis.FEHLER, str(exc)))
    return zeilen, fehler
