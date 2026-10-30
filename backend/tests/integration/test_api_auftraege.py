# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import (
    create_material,
    if_match,
    ok,
    problem,
    release_new_recipe,
    released_material,
)
from tests.integration.conftest import as_role, unique

URL = "/api/v1/auftraege"
KOPF = "Auftrag;Material;Menge;Einheit;Termin;Linie\n"


async def _csv(
    api: AsyncClient, idp: TestIdp, text: str, *, probelauf: bool = False, role: str = "planer"
) -> Any:
    return await api.post(
        f"{URL}/import/csv",
        params={"probelauf": str(probelauf).lower()},
        files={"datei": ("auftraege.csv", text.encode("utf-8"), "text/csv")},
        headers=as_role(idp, role),
    )


async def _json(api: AsyncClient, idp: TestIdp, zeilen: list[dict[str, Any]], role: str) -> Any:
    return await api.post(f"{URL}/import", json={"zeilen": zeilen}, headers=as_role(idp, role))


def _ergebnisse(bericht: dict[str, Any]) -> list[tuple[str, str]]:
    return [(z["erp_nr"], z["ergebnis"]) for z in bericht["zeilen"]]


async def _auftrag(api: AsyncClient, idp: TestIdp, erp_nr: str) -> dict[str, Any]:
    page = ok(await api.get(URL, params={"suche": erp_nr}, headers=as_role(idp, "werker")))
    auftrag: dict[str, Any] = next(a for a in page["items"] if a["erp_nr"] == erp_nr)
    return auftrag


async def _linie(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    planer = as_role(idp, "planer")
    parent: dict[str, Any] | None = None
    for typ in ("werk", "bereich", "linie"):
        kennung = unique(typ).lower()
        parent = ok(
            await api.post(
                "/api/v1/equipment",
                json={
                    "typ": typ,
                    "kennung": kennung,
                    "bezeichnung": kennung,
                    "parent_id": parent["id"] if parent else None,
                },
                headers=planer,
            ),
            201,
        )
    assert parent is not None
    return parent


async def test_csv_import_creates_orders_and_logs_run(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    linie = await _linie(api, idp)
    a1, a2 = unique("A"), unique("A")

    bericht = ok(
        await _csv(
            api,
            idp,
            KOPF
            + f"{a1};{material['nummer']};1.200,5;kg;02.11.2026 06:00;{linie['uns_pfad']}\n"
            + f"{a2};{material['nummer']};800;KG;;\n",
        )
    )

    assert _ergebnisse(bericht) == [(a1, "angelegt"), (a2, "angelegt")]
    assert bericht["lauf_id"] is not None
    auftrag = await _auftrag(api, idp, a1)
    assert auftrag["status"] == "angelegt"
    assert auftrag["sollmenge"] == "1200.5"
    assert auftrag["linie"] == linie["uns_pfad"]
    assert auftrag["termin"].startswith("2026-11-02T05:00:00")
    assert auftrag["rezeptur_version_nr"] == 1

    laeufe = ok_list(await api.get(f"{URL}/importe", headers=as_role(idp, "planer")))
    lauf = next(lauf for lauf in laeufe if lauf["id"] == bericht["lauf_id"])
    assert (lauf["quelle"], lauf["dateiname"], lauf["zaehler"]["angelegt"]) == (
        "csv",
        "auftraege.csv",
        2,
    )


async def test_dry_run_saves_nothing(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    erp_nr = unique("A")

    bericht = ok(
        await _csv(api, idp, KOPF + f"{erp_nr};{material['nummer']};5;kg;;\n", probelauf=True)
    )

    assert (bericht["probelauf"], bericht["lauf_id"]) == (True, None)
    assert _ergebnisse(bericht) == [(erp_nr, "angelegt")]
    page = ok(await api.get(URL, params={"suche": erp_nr}, headers=as_role(idp, "planer")))
    assert page["total"] == 0


async def test_reimport_is_idempotent_and_updates_open_orders(
    api: AsyncClient, idp: TestIdp
) -> None:
    material = await released_material(api, idp)
    erp_nr = unique("A")
    zeile = f"{erp_nr};{material['nummer']};5;kg;;\n"

    ok(await _csv(api, idp, KOPF + zeile))
    assert _ergebnisse(ok(await _csv(api, idp, KOPF + zeile))) == [(erp_nr, "unveraendert")]

    bericht = ok(await _csv(api, idp, KOPF + f"{erp_nr};{material['nummer']};7;kg;;\n"))

    assert _ergebnisse(bericht) == [(erp_nr, "aktualisiert")]
    assert "sollmenge" in bericht["zeilen"][0]["meldung"]
    assert (await _auftrag(api, idp, erp_nr))["sollmenge"] == "7"


async def test_released_orders_are_not_changed_by_erp(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    erp_nr = unique("A")
    ok(await _csv(api, idp, KOPF + f"{erp_nr};{material['nummer']};5;kg;;\n"))
    auftrag = await _auftrag(api, idp, erp_nr)
    ok(
        await api.post(
            f"{URL}/{auftrag['id']}/freigeben",
            headers={**as_role(idp, "planer"), "If-Match": f'"{auftrag["version"]}"'},
        )
    )

    bericht = ok(await _csv(api, idp, KOPF + f"{erp_nr};{material['nummer']};9;kg;;\n"))

    assert _ergebnisse(bericht) == [(erp_nr, "uebersprungen")]
    assert (await _auftrag(api, idp, erp_nr))["sollmenge"] == "5"


async def test_line_errors_are_reported_individually(api: AsyncClient, idp: TestIdp) -> None:
    released = await released_material(api, idp)
    ohne_rezeptur = await create_material(api, idp)
    gut, doppelt = unique("A"), unique("A")

    bericht = ok(
        await _csv(
            api,
            idp,
            KOPF
            + f"{gut};{released['nummer']};5;kg;;\n"
            + f"{doppelt};{released['nummer']};5;kg;;\n"
            + f"{doppelt};{released['nummer']};6;kg;;\n"
            + f"{unique('A')};{ohne_rezeptur['nummer']};5;kg;;\n"
            + f"{unique('A')};{released['nummer']};5;Stk;;\n"
            + f"{unique('A')};gibt-es-nicht;5;kg;;\n"
            + f"{unique('A')};{released['nummer']};5;kg;;werk/unbekannt\n"
            + f"{unique('A')};{released['nummer']};abc;kg;;\n",
        )
    )

    meldungen = [(z["zeile"], z["ergebnis"], z["meldung"]) for z in bericht["zeilen"]]
    assert meldungen[0][:2] == (2, "angelegt")
    assert meldungen[1][:2] == (3, "angelegt")
    assert meldungen[2][1:] == ("fehler", "Auftragsnummer mehrfach in dieser Lieferung")
    assert "Keine freigegebene Rezeptur" in meldungen[3][2]
    assert "Einheit Stk passt nicht" in meldungen[4][2]
    assert "unbekannt" in meldungen[5][2]
    assert "Linie werk/unbekannt" in meldungen[6][2]
    assert "keine Zahl" in meldungen[7][2]
    assert bericht["zaehler"] == {
        "angelegt": 2,
        "aktualisiert": 0,
        "unveraendert": 0,
        "uebersprungen": 0,
        "fehler": 6,
    }


async def test_recipe_version_is_bound_at_import(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    alt, neu = unique("A"), unique("A")
    ok(await _csv(api, idp, KOPF + f"{alt};{material['nummer']};5;kg;;\n"))

    # Neue Version freigeben – archiviert V1, bestehende Aufträge bleiben gebunden.
    await release_new_recipe(api, idp, material)

    ok(await _csv(api, idp, KOPF + f"{neu};{material['nummer']};5;kg;;\n"))

    assert (await _auftrag(api, idp, alt))["rezeptur_version_nr"] == 1
    assert (await _auftrag(api, idp, neu))["rezeptur_version_nr"] == 2


async def test_json_import_requires_timezone_aware_dates(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)

    response = await _json(
        api,
        idp,
        [
            {
                "erp_nr": unique("A"),
                "material": material["nummer"],
                "menge": "5",
                "einheit": "kg",
                "termin": "2026-11-02T06:00:00",
            }
        ],
        "planer",
    )

    assert problem(response, 422)["errors"][0]["feld"] == "zeilen.0.termin"


async def test_erp_role_may_import_but_not_read(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    erp_nr = unique("A")

    bericht = ok(
        await _json(
            api,
            idp,
            [{"erp_nr": erp_nr, "material": material["nummer"], "menge": "5", "einheit": "kg"}],
            "erp_import",
        )
    )

    assert _ergebnisse(bericht) == [(erp_nr, "angelegt")]
    problem(await api.get(URL, headers=as_role(idp, "erp_import")), 403)
    problem(await api.get("/api/v1/materialien", headers=as_role(idp, "erp_import")), 403)


async def test_werker_and_qualitaet_may_not_import(api: AsyncClient, idp: TestIdp) -> None:
    for role in ("werker", "qualitaet"):
        problem(await _csv(api, idp, KOPF, role=role), 403)


async def test_too_many_lines_413(api: AsyncClient, idp: TestIdp) -> None:
    zeile = {"erp_nr": "X", "material": "M", "menge": "1", "einheit": "kg"}

    problem(await _json(api, idp, [zeile] * 10_001, "planer"), 413)


async def test_unreadable_file_422(api: AsyncClient, idp: TestIdp) -> None:
    body = problem(await _csv(api, idp, "Spalte;Andere\n1;2\n"), 422)

    assert body["title"] == "Datei nicht lesbar"


async def test_erp_fetch_without_adapter_409(api: AsyncClient, idp: TestIdp) -> None:
    problem(await api.post(f"{URL}/abruf", headers=as_role(idp, "planer")), 409)
    info = ok(await api.get(f"{URL}/erp", headers=as_role(idp, "planer")))
    assert info == {"adapter": "keiner", "name": None, "automatischer_abruf_s": None}


async def test_release_and_cancel(api: AsyncClient, idp: TestIdp) -> None:
    material = await released_material(api, idp)
    erp_nr = unique("A")
    ok(await _csv(api, idp, KOPF + f"{erp_nr};{material['nummer']};5;kg;;\n"))
    auftrag = await _auftrag(api, idp, erp_nr)
    planer = as_role(idp, "planer")
    url = f"{URL}/{auftrag['id']}"

    problem(await api.post(f"{url}/freigeben", headers=planer), 428)
    problem(await api.post(f"{url}/freigeben", headers=as_role(idp, "werker")), 403)

    read = await api.get(url, headers=planer)
    released = await api.post(f"{url}/freigeben", headers={**planer, **if_match(read)})
    assert ok(released)["status"] == "freigegeben"

    problem(await api.post(f"{url}/freigeben", headers={**planer, **if_match(released)}), 409)
    cancelled = ok(await api.post(f"{url}/abbrechen", headers={**planer, **if_match(released)}))
    assert cancelled["status"] == "abgebrochen"


def ok_list(response: Any) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body


async def test_released_recipe_helper_is_reusable(api: AsyncClient, idp: TestIdp) -> None:
    """Absicherung des Test-Helfers: eine zweite Freigabe legt V2 an und archiviert V1."""
    material = await released_material(api, idp)

    v2 = await release_new_recipe(api, idp, material)

    assert (v2["version_nr"], v2["status"]) == (2, "freigegeben")
