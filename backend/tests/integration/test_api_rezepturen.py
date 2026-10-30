# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any

import pytest
from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, if_match, ok, problem
from tests.integration.conftest import as_role

URL = "/api/v1/rezepturen"


def _inhalt(produkt: dict[str, Any], rohstoff: dict[str, Any]) -> dict[str, Any]:
    return {
        "schritte": [
            {
                "bezeichnung": "Einwiegen",
                "sollparameter": [
                    {
                        "name": "Gewicht",
                        "sollwert": "50.25",
                        "einheit": "kg",
                        "toleranz_min": "50",
                        "toleranz_max": "50.5",
                    }
                ],
            },
            {"bezeichnung": "Mischen", "anweisung": "12 Minuten", "quittierpflicht": True},
        ],
        "stueckliste": [
            {"material_id": rohstoff["id"], "rolle": "verbrauch", "menge": "50.25", "schritt": 1},
            {"material_id": produkt["id"], "rolle": "erzeugnis", "menge": "50.25"},
        ],
    }


@pytest.fixture
async def materials(api: AsyncClient, idp: TestIdp) -> tuple[dict[str, Any], dict[str, Any]]:
    produkt = await create_material(api, idp, bezeichnung="Gewürzmischung")
    rohstoff = await create_material(api, idp, bezeichnung="Paprika")
    return produkt, rohstoff


async def _create(api: AsyncClient, idp: TestIdp, material: dict[str, Any]) -> Any:
    return await api.post(
        URL,
        json={"material_id": material["id"], "bezeichnung": "Standard"},
        headers=as_role(idp, "planer"),
    )


async def test_full_lifecycle(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    produkt, rohstoff = materials
    planer, qualitaet = as_role(idp, "planer"), as_role(idp, "qualitaet")

    created = await _create(api, idp, produkt)
    v1 = ok(created, 201)
    assert (v1["version_nr"], v1["status"]) == (1, "entwurf")

    filled = await api.put(
        f"{URL}/{v1['id']}/inhalt",
        json=_inhalt(produkt, rohstoff),
        headers={**planer, **if_match(created)},
    )
    body = ok(filled)
    assert body["inhalt"]["stueckliste"][0]["menge"] == "50.25"
    assert body["inhalt"]["schritte"][0]["sollparameter"][0]["toleranz_max"] == "50.5"
    assert body["version"] == 2, "Inhaltsänderung erhöht die Version des Kopfes"

    # Planer darf nicht freigeben – Vier-Augen-Prinzip über Rollen.
    problem(
        await api.post(f"{URL}/{v1['id']}/freigeben", headers={**planer, **if_match(filled)}), 403
    )

    released = await api.post(
        f"{URL}/{v1['id']}/freigeben", headers={**qualitaet, **if_match(filled)}
    )
    assert ok(released)["status"] == "freigegeben"
    assert released.json()["freigegeben_am"] is not None

    # Freigegebene Version ist unveränderlich.
    response = await api.put(
        f"{URL}/{v1['id']}/inhalt",
        json=_inhalt(produkt, rohstoff),
        headers={**planer, **if_match(released)},
    )
    assert "neue Version" in problem(response, 409)["detail"]

    # Neue Version kopiert den Inhalt als Entwurf.
    v2 = ok(await api.post(f"{URL}/{v1['id']}/neue-version", headers=planer), 201)
    assert (v2["version_nr"], v2["status"]) == (2, "entwurf")
    assert v2["inhalt"] == body["inhalt"]

    # Freigabe von V2 archiviert V1 automatisch.
    read_v2 = await api.get(f"{URL}/{v2['id']}", headers=qualitaet)
    ok(await api.post(f"{URL}/{v2['id']}/freigeben", headers={**qualitaet, **if_match(read_v2)}))
    assert ok(await api.get(f"{URL}/{v1['id']}", headers=qualitaet))["status"] == "archiviert"

    listing = ok(await api.get(URL, params={"material_id": produkt["id"]}, headers=planer))
    assert [(r["version_nr"], r["status"]) for r in listing["items"]] == [
        (2, "freigegeben"),
        (1, "archiviert"),
    ]


async def test_release_reports_all_issues(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    created = await _create(api, idp, materials[0])

    response = await api.post(
        f"{URL}/{created.json()['id']}/freigeben",
        headers={**as_role(idp, "qualitaet"), **if_match(created)},
    )

    body = problem(response, 409)
    assert body["title"] == "Freigabe nicht möglich"
    assert len(body["errors"]) == 2


async def test_only_one_draft_per_material(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    ok(await _create(api, idp, materials[0]), 201)

    assert "bereits einen Entwurf" in problem(await _create(api, idp, materials[0]), 409)["detail"]


@pytest.mark.parametrize(
    ("change", "expected_field"),
    [
        (lambda i: i["schritte"][0]["sollparameter"][0].update(toleranz_min="51"), None),
        (lambda i: i["stueckliste"][0].update(schritt=7), None),
        (lambda i: i["stueckliste"][0].update(menge="-1"), "stueckliste.0.menge"),
    ],
    ids=["toleranz", "schrittverweis", "negative-menge"],
)
async def test_invalid_content_422(
    api: AsyncClient,
    idp: TestIdp,
    materials: tuple[dict[str, Any], dict[str, Any]],
    change: Any,
    expected_field: str | None,
) -> None:
    created = await _create(api, idp, materials[0])
    inhalt = _inhalt(*materials)
    change(inhalt)

    response = await api.put(
        f"{URL}/{created.json()['id']}/inhalt",
        json=inhalt,
        headers={**as_role(idp, "planer"), **if_match(created)},
    )

    body = problem(response, 422)
    if expected_field:
        assert body["errors"][0]["feld"] == expected_field


async def test_unknown_material_in_bom_422(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    created = await _create(api, idp, materials[0])
    inhalt = _inhalt(*materials)
    inhalt["stueckliste"][0]["material_id"] = "00000000-0000-0000-0000-000000000000"

    response = await api.put(
        f"{URL}/{created.json()['id']}/inhalt",
        json=inhalt,
        headers={**as_role(idp, "planer"), **if_match(created)},
    )

    problem(response, 422)


async def test_stale_etag_on_content_412(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    created = await _create(api, idp, materials[0])
    headers = {**as_role(idp, "planer"), **if_match(created)}
    url = f"{URL}/{created.json()['id']}/inhalt"
    ok(await api.put(url, json=_inhalt(*materials), headers=headers))

    problem(await api.put(url, json=_inhalt(*materials), headers=headers), 412)


async def test_recipe_for_unknown_material_422(api: AsyncClient, idp: TestIdp) -> None:
    response = await _create(api, idp, {"id": "00000000-0000-0000-0000-000000000000"})

    problem(response, 422)


async def test_ideal_rate_in_header_and_copied_to_new_version(
    api: AsyncClient, idp: TestIdp, materials: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    produkt, rohstoff = materials
    planer = as_role(idp, "planer")
    created = await api.post(
        URL,
        json={
            "material_id": produkt["id"],
            "bezeichnung": "Standard",
            "ideal_leistung_je_h": "600",
        },
        headers=planer,
    )
    rezeptur = ok(created, 201)
    assert rezeptur["ideal_leistung_je_h"] == "600"
    url = f"{URL}/{rezeptur['id']}"

    zero = await api.patch(
        url,
        json={"bezeichnung": "Standard", "ideal_leistung_je_h": "0"},
        headers={**planer, **if_match(created)},
    )
    problem(zero, 422)
    changed = await api.patch(
        url,
        json={"bezeichnung": "Schnell", "ideal_leistung_je_h": "750.5"},
        headers={**planer, **if_match(created)},
    )
    assert ok(changed)["ideal_leistung_je_h"] == "750.5"

    filled = await api.put(
        f"{url}/inhalt", json=_inhalt(produkt, rohstoff), headers={**planer, **if_match(changed)}
    )
    ok(
        await api.post(
            f"{url}/freigeben", headers={**as_role(idp, "qualitaet"), **if_match(filled)}
        )
    )
    copy = await api.post(f"{url}/neue-version", headers=planer)
    assert ok(copy, 201)["ideal_leistung_je_h"] == "750.5"

    cleared = await api.patch(
        f"{URL}/{copy.json()['id']}",
        json={"bezeichnung": "Ohne Takt"},
        headers={**planer, **if_match(copy)},
    )
    assert ok(cleared)["ideal_leistung_je_h"] is None
