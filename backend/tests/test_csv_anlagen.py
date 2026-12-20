# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from app.domain.anlagenimport import AnlagenZeile, plane_anlagen
from app.domain.enums import ImportErgebnis
from app.integrations.csv_anlagen import VORLAGE, parse_anlagen
from app.integrations.csv_datei import CsvDateiFehler

KOPF = "Ebene;Kennung;Bezeichnung;Übergeordnet"
ERWARTET = [
    AnlagenZeile(2, "Werk", "werk1", "Werk Süd", ""),
    AnlagenZeile(4, "Bereich", "ofen", "Öfen & Brenner", "werk1"),
]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
@pytest.mark.parametrize("ende", ["\n", "\r\n"])
@pytest.mark.parametrize("trenner", [";", ","])
def test_excel_variants(encoding: str, ende: str, trenner: str) -> None:
    zeilen = [KOPF, "Werk; werk1 ;Werk Süd;", ";;;", "Bereich;ofen;Öfen & Brenner;werk1", ""]
    text = ende.join(zeilen).replace(";", trenner)

    assert parse_anlagen(text.encode(encoding)) == ERWARTET


def test_columns_are_case_insensitive_and_reorderable() -> None:
    [zeile] = parse_anlagen(
        "ÜBERGEORDNET;kennung;Ebene;Notiz;bezeichnung\nw;b;Bereich;egal;B\n".encode()
    )

    assert zeile == AnlagenZeile(2, "Bereich", "b", "B", "w")


def test_quoted_delimiter_is_text() -> None:
    [zeile] = parse_anlagen(KOPF.replace(";", ",").encode() + b'\nWerk,w,"Werk, Nord",\n')

    assert (zeile.bezeichnung, zeile.formfehler) == ("Werk, Nord", "")


def test_unquoted_delimiter_is_reported() -> None:
    [zeile] = parse_anlagen(f"{KOPF}\nBereich;b;Halle; Nord;werk1\n".encode())

    assert "Trennzeichen" in zeile.formfehler


def test_short_rows_are_filled_up() -> None:
    [zeile] = parse_anlagen(f"{KOPF}\nWerk;w;Werk\n".encode())

    assert zeile == AnlagenZeile(2, "Werk", "w", "Werk", "")


@pytest.mark.parametrize(
    ("data", "meldung"),
    [
        (b"", "leer"),
        (b"Ebene;Kennung;Bezeichnung\nWerk;w;W\n", "Übergeordnet"),
        (KOPF.encode("utf-16"), "keine CSV-Datei"),
        (b"PK\x03\x04\x14\x00\x06\x00\x81\x8d", "keine CSV-Datei"),
        (f'{KOPF}\nWerk;w;"{"x" * 140_000}";\n'.encode(), "Kein gültiges CSV"),
    ],
)
def test_unusable_files(data: bytes, meldung: str) -> None:
    with pytest.raises(CsvDateiFehler, match=meldung):
        parse_anlagen(data)


def test_line_limit_ignores_blank_lines() -> None:
    data = f"{KOPF}\nWerk;a;A;\n;;;\nWerk;b;B;\n".encode()

    assert len(parse_anlagen(data, max_zeilen=2)) == 2
    with pytest.raises(CsvDateiFehler, match="Mehr als 1 "):
        parse_anlagen(data, max_zeilen=1)


def test_template_is_importable() -> None:
    plan = plane_anlagen(parse_anlagen(VORLAGE), [])

    assert {e.ergebnis for e in plan.ergebnisse} == {ImportErgebnis.ANGELEGT}
    assert len(plan.neu) == 5
