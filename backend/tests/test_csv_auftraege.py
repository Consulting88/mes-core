# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.config import DEFAULT_CSV_SPALTEN
from app.domain.enums import ImportErgebnis
from app.integrations.csv_auftraege import parse_csv, parse_decimal
from app.integrations.csv_datei import CsvDateiFehler

KOPF = "Auftrag;Material;Menge;Einheit;Termin;Linie\n"


def _parse(text: str, encoding: str = "utf-8", **kwargs: object):  # type: ignore[no-untyped-def]
    return parse_csv(text.encode(encoding), spalten=DEFAULT_CSV_SPALTEN, **kwargs)  # type: ignore[arg-type]


def test_typical_excel_export() -> None:
    zeilen, fehler = _parse(
        KOPF
        + "1000123;100-4711;1.200,5;kg;02.11.2026 06:00;werk1/mischerei/linie1\n"
        + "1000124;100-4712;800;kg;03.11.2026;\n"
    )

    assert fehler == []
    erste, zweite = zeilen
    assert (erste.zeile, erste.erp_nr, erste.sollmenge) == (2, "1000123", Decimal("1200.5"))
    # 06:00 Uhr Werkszeit (MEZ) = 05:00 UTC
    assert erste.termin is not None
    assert erste.termin.astimezone(UTC) == datetime(2026, 11, 2, 5, 0, tzinfo=UTC)
    assert erste.linie == "werk1/mischerei/linie1"
    assert zweite.linie is None
    assert zweite.termin is not None


def test_windows_1252_and_bom_are_accepted() -> None:
    text = KOPF + "A-1;Gewürz-ä;1;kg;;\n"

    cp1252, _ = _parse(text, encoding="cp1252")
    bom, _ = _parse("﻿" + text, encoding="utf-8")

    assert cp1252[0].material_nummer == "Gewürz-ä"
    assert bom[0].erp_nr == "A-1"


def test_column_names_are_case_insensitive_and_reorderable() -> None:
    zeilen, _ = _parse("menge;EINHEIT;material;auftrag\n5;kg;M1;A1\n")

    assert (zeilen[0].erp_nr, zeilen[0].material_nummer, zeilen[0].sollmenge) == (
        "A1",
        "M1",
        Decimal(5),
    )


def test_custom_column_mapping() -> None:
    spalten = {**DEFAULT_CSV_SPALTEN, "erp_nr": "Fertigungsauftrag", "menge": "Sollmenge"}

    zeilen, _ = parse_csv(
        b"Fertigungsauftrag;Material;Sollmenge;Einheit\nF1;M1;3;kg\n", spalten=spalten
    )

    assert zeilen[0].erp_nr == "F1"


def test_missing_required_column_rejects_file() -> None:
    with pytest.raises(CsvDateiFehler, match="Menge"):
        _parse("Auftrag;Material;Einheit\nA1;M1;kg\n")


def test_empty_file_rejected() -> None:
    with pytest.raises(CsvDateiFehler, match="leer"):
        _parse("")


def test_bad_lines_are_reported_with_line_number() -> None:
    zeilen, fehler = _parse(
        KOPF
        + "A1;M1;viel;kg;;\n"  # Zeile 2: Menge
        + "\n"  # Leerzeile wird übersprungen
        + "A2;M1;5;kg;31.02.2026;\n"  # Zeile 4: Datum
        + ";M1;5;kg;;\n"  # Zeile 5: Auftragsnummer fehlt
        + "A3;M1;5;kg;;\n"
    )

    assert [z.erp_nr for z in zeilen] == ["A3"]
    assert [(f.zeile, f.ergebnis) for f in fehler] == [
        (2, ImportErgebnis.FEHLER),
        (4, ImportErgebnis.FEHLER),
        (5, ImportErgebnis.FEHLER),
    ]
    assert "keine Zahl" in fehler[0].meldung
    assert "Datum" in fehler[1].meldung
    assert "Auftragsnummer" in fehler[2].meldung


def test_line_limit() -> None:
    with pytest.raises(CsvDateiFehler, match="Mehr als 2"):
        _parse(KOPF + "A1;M;1;kg;;\nA2;M;1;kg;;\nA3;M;1;kg;;\n", max_zeilen=2)


def test_other_delimiter() -> None:
    zeilen, _ = _parse("Auftrag,Material,Menge,Einheit\nA1,M1,5,kg\n", trennzeichen=",")

    assert zeilen[0].sollmenge == Decimal(5)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1.200,5", "1200.5"), ("1200.5", "1200.5"), ("50", "50"), (" 7,25 ", "7.25")],
)
def test_parse_decimal(text: str, expected: str) -> None:
    assert parse_decimal(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "NaN", "Infinity"])
def test_parse_decimal_rejects(text: str) -> None:
    with pytest.raises(ValueError, match="keine Zahl"):
        parse_decimal(text)


@pytest.mark.parametrize(
    "data",
    [
        b"PK\x03\x04\x14\x00\x06\x00\x81\x8d",
        KOPF.encode("utf-16"),
        f'{KOPF}"{"x" * 140_000}'.encode(),
    ],
    ids=["xlsx", "utf-16", "offenes-anfuehrungszeichen"],
)
def test_unreadable_files_are_rejected_as_a_whole(data: bytes) -> None:
    with pytest.raises(CsvDateiFehler, match="CSV"):
        parse_csv(data, spalten=DEFAULT_CSV_SPALTEN)


def test_optional_columns_may_be_missing_in_the_mapping() -> None:
    spalten = {k: v for k, v in DEFAULT_CSV_SPALTEN.items() if k not in ("termin", "linie")}

    zeilen, fehler = parse_csv(b"Auftrag;Material;Menge;Einheit\nA1;M1;3;kg\n", spalten=spalten)

    assert (zeilen[0].termin, zeilen[0].linie, fehler) == (None, None, [])
