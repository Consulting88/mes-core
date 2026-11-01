# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement über die API: Prüfpläne."""

from typing import Any

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, if_match, ok, problem
from tests.integration.conftest import as_role

PLAENE = "/api/v1/pruefplaene"

FEUCHTE: dict[str, Any] = {
    "name": "Feuchte",
    "art": "quantitativ",
    "einheit": "%",
    "sollwert": "5",
    "toleranz_min": "4",
    "toleranz_max": "6",
    "stichprobe": 3,
}
OPTIK: dict[str, Any] = {"name": "Optik", "art": "attributiv", "stichprobe": 5}


async def test_inspection_plan_lifecycle(api: AsyncClient, idp: TestIdp) -> None:
    qs = as_role(idp, "qualitaet")
    zucker = await create_material(api, idp, chargenpflichtig=True)
    neu = {
        "material_id": zucker["id"],
        "anlass": "wareneingang",
        "bezeichnung": "Wareneingang Zucker",
        "merkmale": [FEUCHTE, OPTIK],
    }

    problem(await api.post(PLAENE, json=neu, headers=as_role(idp, "planer")), 403)
    falsch = {**neu, "intervall_menge": "100"}
    assert "Intervall" in problem(await api.post(PLAENE, json=falsch, headers=qs), 422)["detail"]

    angelegt = await api.post(PLAENE, json=neu, headers=qs)
    plan = ok(angelegt, 201)
    assert (plan["material_nummer"], plan["anlass"], plan["version"]) == (
        zucker["nummer"],
        "wareneingang",
        1,
    )
    assert [(m["name"], m["toleranz_max"], m["stichprobe"]) for m in plan["merkmale"]] == [
        ("Feuchte", "6", 3),
        ("Optik", None, 5),
    ]
    doppelt = problem(await api.post(PLAENE, json=neu, headers=qs), 409)
    assert "schon einen aktiven" in doppelt["detail"]

    # Merkmale ersetzen erhöht die Version des Plans; alte Version → 412.
    geaendert = await api.patch(
        f"{PLAENE}/{plan['id']}",
        json={"merkmale": [OPTIK]},
        headers={**qs, **if_match(angelegt)},
    )
    plan2 = ok(geaendert)
    assert ([m["name"] for m in plan2["merkmale"]], plan2["version"]) == (["Optik"], 2)
    veraltet = await api.patch(
        f"{PLAENE}/{plan['id']}", json={"aktiv": False}, headers={**qs, **if_match(angelegt)}
    )
    problem(veraltet, 412)

    inaktiv = ok(
        await api.patch(
            f"{PLAENE}/{plan['id']}", json={"aktiv": False}, headers={**qs, **if_match(geaendert)}
        )
    )
    assert inaktiv["aktiv"] is False
    ok(await api.post(PLAENE, json=neu, headers=qs), 201)

    gefunden = ok(
        await api.get(PLAENE, params={"material_id": zucker["id"], "aktiv": True}, headers=qs)
    )
    assert len(gefunden) == 1
    werker = await api.get(
        PLAENE, params={"material_id": zucker["id"]}, headers=as_role(idp, "werker")
    )
    assert len(werker.json()) == 2


async def test_production_plan_with_interval(api: AsyncClient, idp: TestIdp) -> None:
    qs = as_role(idp, "qualitaet")
    gebaeck = await create_material(api, idp)
    plan = ok(
        await api.post(
            PLAENE,
            json={
                "material_id": gebaeck["id"],
                "anlass": "fertigung",
                "bezeichnung": "Inprozess",
                "intervall_menge": "100",
                "merkmale": [{**FEUCHTE, "toleranz_min": "7"}],
            },
            headers=qs,
        ),
        422,
    )
    assert "Untergrenze" in plan["detail"]
