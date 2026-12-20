# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""CSV-Import der Anlagenhierarchie."""

import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Event
from app.domain.anlagenimport import plane_anlagen
from app.integrations.csv_anlagen import VORLAGE
from app.plugins.api import Plugin, PluginAbgelehnt, SchreibKontext
from app.plugins.registry import INFO_SCHLUESSEL, PluginRegistry
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import ok, problem
from tests.integration.conftest import as_role, unique

URL = "/api/v1/equipment"
KOPF = "Ebene;Kennung;Bezeichnung;Übergeordnet\n"


async def _import(
    api: AsyncClient,
    idp: TestIdp,
    zeilen: str,
    *,
    probelauf: bool = False,
    role: str = "planer",
) -> Response:
    return await api.post(
        f"{URL}/import/csv",
        params={"probelauf": str(probelauf).lower()},
        files={"datei": ("anlagen.csv", (KOPF + zeilen).encode("cp1252"), "text/csv")},
        headers=as_role(idp, role),
    )


async def _anlegen(
    api: AsyncClient, idp: TestIdp, typ: str, kennung: str, parent_id: str | None = None
) -> Response:
    return await api.post(
        URL,
        json={"typ": typ, "kennung": kennung, "bezeichnung": kennung, "parent_id": parent_id},
        headers=as_role(idp, "planer"),
    )


async def _bestand(api: AsyncClient, idp: TestIdp, werk: str) -> dict[str, dict[str, Any]]:
    response = await api.get(URL, headers=as_role(idp, "werker"))
    assert response.status_code == 200
    return {e["uns_pfad"]: e for e in response.json() if f"{e['uns_pfad']}/".startswith(f"{werk}/")}


def _ergebnisse(bericht: dict[str, Any]) -> list[tuple[int, str]]:
    return [(z["zeile"], z["ergebnis"]) for z in bericht["zeilen"]]


@pytest.fixture
def werk() -> str:
    return unique("imp").lower()


def _baum(werk: str) -> str:
    """Absichtlich von unten nach oben."""
    return (
        f"Maschine;m1;Mischer Süd;{werk}/halle/l1\n"
        f"Linie;l1;Linie 1;{werk}/halle\n"
        f"Bereich;halle;Halle;{werk}\n"
        f"Werk;{werk};Werk;\n"
    )


async def test_preview_then_import_in_any_order(
    api: AsyncClient, idp: TestIdp, werk: str, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    vorschau = ok(await _import(api, idp, _baum(werk), probelauf=True))
    assert vorschau["probelauf"] is True
    assert _ergebnisse(vorschau) == [(n, "angelegt") for n in (2, 3, 4, 5)]
    assert await _bestand(api, idp, werk) == {}

    bericht = ok(await _import(api, idp, _baum(werk)))
    assert (bericht["zeilen"], bericht["zaehler"]) == (vorschau["zeilen"], vorschau["zaehler"])
    assert bericht["zeilen"][0]["uns_pfad"] == f"{werk}/halle/l1/m1"

    bestand = await _bestand(api, idp, werk)
    pfade = [werk, f"{werk}/halle", f"{werk}/halle/l1", f"{werk}/halle/l1/m1"]
    assert list(bestand) == pfade
    assert bestand[pfade[3]]["parent_id"] == bestand[pfade[2]]["id"]
    assert bestand[pfade[3]]["bezeichnung"] == "Mischer Süd"
    assert {(e["version"], e["aktiv"]) for e in bestand.values()} == {(1, True)}

    # Dieselben Ereignisse wie bei der Einzelanlage, übergeordnete zuerst.
    einzeln = ok(await _anlegen(api, idp, "werk", f"{werk}-e"), 201)
    async with sessionmaker() as session:
        events = list(
            await session.scalars(
                select(Event)
                .where(
                    Event.equipment_id.in_([einzeln["id"], *(e["id"] for e in bestand.values())])
                )
                .order_by(Event.nr)
            )
        )
    assert [e.payload["uns_pfad"] for e in events] == [*pfade, f"{werk}-e"]
    assert {e.typ for e in events} == {"equipment.angelegt"}
    assert {tuple(sorted(e.payload)) for e in events} == {("benutzer", "id", "typ", "uns_pfad")}
    assert [e.payload["typ"] for e in events] == ["werk", "bereich", "linie", "maschine", "werk"]


async def test_reimport_creates_nothing_twice_and_changes_nothing(
    api: AsyncClient, idp: TestIdp, werk: str
) -> None:
    ok(await _import(api, idp, _baum(werk)))
    vorher = await _bestand(api, idp, werk)

    wieder = ok(await _import(api, idp, _baum(werk)))
    anders = ok(await _import(api, idp, _baum(werk).replace("Mischer Süd", "Anderer Name")))

    assert wieder["zaehler"]["unveraendert"] == 4
    assert _ergebnisse(anders)[0] == (2, "uebersprungen")
    assert "Mischer Süd" in anders["zeilen"][0]["meldung"]
    assert await _bestand(api, idp, werk) == vorher


async def test_valid_rows_are_imported_children_of_faulty_rows_are_not(
    api: AsyncClient, idp: TestIdp, werk: str
) -> None:
    bericht = ok(
        await _import(
            api,
            idp,
            f"Werk;{werk};Werk;\n"
            f"Bereich;Halle 1;Halle 1;{werk}\n"
            f"Linie;l1;Linie;{werk}/Halle 1\n"
            f"Bereich;halle2;Halle 2;{werk}\n",
        )
    )

    assert _ergebnisse(bericht) == [(2, "angelegt"), (3, "fehler"), (4, "fehler"), (5, "angelegt")]
    assert list(await _bestand(api, idp, werk)) == [werk, f"{werk}/halle2"]


async def test_cycle_creates_nothing(api: AsyncClient, idp: TestIdp, werk: str) -> None:
    a, b = f"{werk}-a", f"{werk}-b"
    bericht = ok(await _import(api, idp, f"Bereich;{a};A;{b}\nLinie;{b};B;{a}\n"))

    assert bericht["zaehler"]["fehler"] == 2
    assert await _bestand(api, idp, a) == {}


async def test_ambiguous_parent_in_stock(api: AsyncClient, idp: TestIdp, werk: str) -> None:
    halle = f"{werk}-halle"
    for w in (f"{werk}-1", f"{werk}-2"):
        ok(await _import(api, idp, f"Werk;{w};W;\nBereich;{halle};H;{w}\n"))

    bericht = ok(await _import(api, idp, f"Linie;l;L;{halle}\nLinie;l;L;{werk}-2/{halle}\n"))

    assert _ergebnisse(bericht) == [(2, "fehler"), (3, "angelegt")]
    assert f"({werk}-1/{halle}, {werk}-2/{halle})" in bericht["zeilen"][0]["meldung"]


async def test_changes_between_preview_and_import(
    api: AsyncClient, idp: TestIdp, werk: str
) -> None:
    """Werk wird nach der Vorschau deaktiviert: Die Übernahme prüft neu."""
    angelegt = ok(await _anlegen(api, idp, "werk", werk), 201)
    zeilen = f"Bereich;b;B;{werk}\nLinie;l;L;{werk}/b\n"
    assert ok(await _import(api, idp, zeilen, probelauf=True))["zaehler"]["angelegt"] == 2
    ok(
        await api.patch(
            f"{URL}/{angelegt['id']}",
            json={"aktiv": False},
            headers={**as_role(idp, "planer"), "If-Match": '"1"'},
        )
    )

    bericht = ok(await _import(api, idp, zeilen))

    assert _ergebnisse(bericht) == [(2, "fehler"), (3, "fehler")]
    assert "deaktiviert" in bericht["zeilen"][0]["meldung"]
    assert list(await _bestand(api, idp, werk)) == [werk]


async def test_concurrent_creation_rolls_everything_back(
    api: AsyncClient, idp: TestIdp, werk: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Jemand legt dieselbe Maschine an, nachdem der Import den Bestand gelesen hat."""
    ok(await _import(api, idp, f"Werk;{werk};W;\nBereich;b;B;{werk}\nLinie;l;L;{werk}/b\n"))
    linie = (await _bestand(api, idp, werk))[f"{werk}/b/l"]
    flush = AsyncSession.flush
    geprueft: list[bool] = []

    def plane_und_merke(*args: Any) -> Any:
        geprueft.append(True)
        return plane_anlagen(*args)

    async def flush_nach_konkurrent(self: AsyncSession, *args: Any) -> None:
        if geprueft:
            geprueft.clear()
            ok(await _anlegen(api, idp, "maschine", "m2", linie["id"]), 201)
        await flush(self, *args)

    monkeypatch.setattr("app.services.equipment.plane_anlagen", plane_und_merke)
    monkeypatch.setattr(AsyncSession, "flush", flush_nach_konkurrent)

    fehler = problem(
        await _import(api, idp, f"Maschine;m1;M;{werk}/b/l\nMaschine;m2;M;{werk}/b/l\n"), 409
    )

    assert "Kennung" in fehler["detail"]
    assert f"{werk}/b/l/m1" not in await _bestand(api, idp, werk)


class _KeineOefen(Plugin):
    """Lehnt eine bestimmte Kennung ab und merkt sich die Aufrufe."""

    name = "keine-oefen"
    version = "1.0"

    def __init__(self) -> None:
        self.aufrufe: list[list[str]] = []

    async def before_write(self, ctx: SchreibKontext) -> None:
        pfade = [str(e.payload["uns_pfad"]) for e in ctx.events]
        self.aufrufe.append(pfade)
        if any(p.endswith("/ofen") for p in pfade):
            raise PluginAbgelehnt("Öfen nur mit Genehmigung", feld="kennung")


@pytest.fixture
async def plugin(sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIterator[_KeineOefen]:
    plugin = _KeineOefen()
    PluginRegistry([plugin]).binden(sessionmaker)
    yield plugin
    sessionmaker.configure(info={INFO_SCHLUESSEL: None})


async def test_plugin_rejection_is_the_same_as_for_single_creation(
    api: AsyncClient, idp: TestIdp, werk: str, plugin: _KeineOefen
) -> None:
    angelegt = ok(await _anlegen(api, idp, "werk", werk), 201)
    einzeln = problem(await _anlegen(api, idp, "bereich", "ofen", angelegt["id"]), 422)

    abgelehnt = problem(
        await _import(api, idp, f"Bereich;gut;Gut;{werk}\nBereich;ofen;Ofen;{werk}\n"), 422
    )

    assert abgelehnt == einzeln
    assert abgelehnt["title"] == "Abgelehnt von Plugin keine-oefen"
    assert plugin.aufrufe[-1] == [f"{werk}/gut", f"{werk}/ofen"]
    assert list(await _bestand(api, idp, werk)) == [werk]  # auch „gut“ nicht: alles zurück

    ok(await _import(api, idp, f"Bereich;gut;Gut;{werk}\n"))
    assert list(await _bestand(api, idp, werk)) == [werk, f"{werk}/gut"]


@pytest.mark.parametrize("role", ["werker", "qualitaet", "instandhaltung", "erp_import"])
async def test_needs_the_same_permission_as_single_creation(
    api: AsyncClient, idp: TestIdp, werk: str, role: str
) -> None:
    for probelauf in (True, False):
        response = await _import(api, idp, f"Werk;{werk};Werk;\n", probelauf=probelauf, role=role)
        problem(response, 403)
    problem(await api.get(f"{URL}/import/vorlage", headers=as_role(idp, role)), 403)
    assert await _bestand(api, idp, werk) == {}


async def test_login_required(api: AsyncClient) -> None:
    problem(await api.post(f"{URL}/import/csv", files={"datei": ("a.csv", b"x")}), 401)


async def test_unusable_file_is_422_and_too_large_413(api: AsyncClient, idp: TestIdp) -> None:
    planer = as_role(idp, "planer")
    xlsx = {"datei": ("anlagen.xlsx", b"PK\x03\x04\x00\x81", "application/octet-stream")}
    gross = {"datei": ("anlagen.csv", b"x" * (5 * 1024 * 1024 + 1), "text/csv")}

    for url in (f"{URL}/import/csv", "/api/v1/auftraege/import/csv"):
        fehler = problem(await api.post(url, files=xlsx, headers=planer), 422)
        assert fehler["title"] == "Datei nicht lesbar"
        assert "CSV UTF-8" in fehler["detail"]
        problem(await api.post(url, files=gross, headers=planer), 413)


async def test_template_download(api: AsyncClient, idp: TestIdp) -> None:
    response = await api.get(f"{URL}/import/vorlage", headers=as_role(idp, "planer"))

    assert (response.status_code, response.content) == (200, VORLAGE)
    assert response.headers["content-type"] == "text/csv; charset=utf-8"


async def test_500_rows_in_reasonable_time(api: AsyncClient, idp: TestIdp, werk: str) -> None:
    zeilen = [f"Maschine;m{i};Maschine {i};{werk}/b{i % 5}/l{i % 5}" for i in range(489)]
    zeilen += [f"Linie;l{i};Linie {i};{werk}/b{i}" for i in range(5)]
    zeilen += [f"Bereich;b{i};Bereich {i};{werk}" for i in range(5)]
    zeilen += [f"Werk;{werk};Werk;"]
    text = "\n".join(zeilen)

    beginn = time.perf_counter()
    bericht = ok(await _import(api, idp, text))
    dauer = time.perf_counter() - beginn

    assert bericht["zaehler"]["angelegt"] == 500
    assert len(await _bestand(api, idp, werk)) == 500
    print(f"500 Zeilen in {dauer:.2f} s")
    assert dauer < 10
