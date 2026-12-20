# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV-Auftragsdateien, wie Excel sie im deutschen Mittelstand erzeugt.

Semikolon, Dezimalkomma, Datum TT.MM.JJJJ [HH:MM], UTF-8 (mit/ohne BOM) oder Windows-1252.
Spaltennamen sind konfigurierbar (``MES_CSV_SPALTEN``).
"""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from app.domain.auftrag import AuftragsZeile, ZeilenErgebnis
from app.domain.enums import ImportErgebnis
from app.integrations.csv_datei import decode, lies_csv

PFLICHTFELDER = ("erp_nr", "material", "menge", "einheit")
DATUMSFORMATE = ("%d.%m.%Y %H:%M", "%d.%m.%Y", "%Y-%m-%dT%H:%M", "%Y-%m-%d")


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
    zeilen: list[AuftragsZeile] = []
    fehler: list[ZeilenErgebnis] = []
    for nummer, felder, _ in lies_csv(
        decode(data),
        spalten=spalten,
        pflichtfelder=PFLICHTFELDER,
        trennzeichen=trennzeichen,
        max_zeilen=max_zeilen,
        zeilenart="Auftragszeilen",
    ):
        erp_nr = felder["erp_nr"]
        try:
            if not erp_nr:
                raise ValueError("Auftragsnummer fehlt")
            if not felder["material"]:
                raise ValueError("Materialnummer fehlt")
            zeilen.append(
                AuftragsZeile(
                    zeile=nummer,
                    erp_nr=erp_nr,
                    material_nummer=felder["material"],
                    sollmenge=parse_decimal(felder["menge"]),
                    einheit=felder["einheit"],
                    termin=parse_termin(felder["termin"], zone),
                    linie=felder["linie"] or None,
                )
            )
        except ValueError as exc:
            fehler.append(ZeilenErgebnis(nummer, erp_nr, ImportErgebnis.FEHLER, str(exc)))
    return zeilen, fehler
