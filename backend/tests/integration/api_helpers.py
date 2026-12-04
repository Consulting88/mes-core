# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Kleine Helfer für API-Tests."""

from typing import Any

from httpx import AsyncClient, Response

from tests.auth_helpers import TestIdp
from tests.integration.conftest import as_role, unique


def ok(response: Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json()
    return body


def problem(response: Response, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    return body


def if_match(response: Response) -> dict[str, str]:
    return {"If-Match": response.headers["ETag"]}


async def create_material(
    api: AsyncClient, idp: TestIdp, *, nummer: str | None = None, **fields: Any
) -> dict[str, Any]:
    payload = {
        "nummer": nummer or unique("M"),
        "bezeichnung": "Testmaterial",
        "einheit": "kg",
        **fields,
    }
    return ok(
        await api.post("/api/v1/materialien", json=payload, headers=as_role(idp, "planer")), 201
    )


async def released_material(api: AsyncClient, idp: TestIdp, **fields: Any) -> dict[str, Any]:
    """Material mit freigegebener Rezeptur (Version 1) – Voraussetzung für Aufträge."""
    material = await create_material(api, idp, **fields)
    await release_new_recipe(api, idp, material)
    return material


async def release_new_recipe(
    api: AsyncClient, idp: TestIdp, material: dict[str, Any]
) -> dict[str, Any]:
    planer = as_role(idp, "planer")
    created = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": material["id"], "bezeichnung": "Standard"},
        headers=planer,
    )
    rezeptur = ok(created, 201)
    filled = await api.put(
        f"/api/v1/rezepturen/{rezeptur['id']}/inhalt",
        json={
            "schritte": [{"bezeichnung": "Mischen"}],
            "stueckliste": [{"material_id": material["id"], "rolle": "erzeugnis", "menge": "1"}],
        },
        headers={**planer, **if_match(created)},
    )
    ok(filled)
    return ok(
        await api.post(
            f"/api/v1/rezepturen/{rezeptur['id']}/freigeben",
            headers={**as_role(idp, "qualitaet"), **if_match(filled)},
        )
    )


async def create_linie(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    """Werk > Bereich > Linie mit eindeutigen Kennungen; gibt die Linie zurück."""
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


async def abweichungen_abschliessen(
    api: AsyncClient, idp: TestIdp, charge_id: str, ursache: str = "Untersucht"
) -> list[str]:
    """Alle offenen Abweichungen einer Charge (bzw. ihres Auftrags) abschließen."""
    qs = as_role(idp, "qualitaet")
    offen = ok(
        await api.get(
            "/api/v1/abweichungen",
            params={"charge_id": charge_id, "status": ["offen", "in_bearbeitung"]},
            headers=qs,
        )
    )
    for a in offen["items"]:
        ok(
            await api.post(
                f"/api/v1/abweichungen/{a['id']}/abschluss",
                json={"klasse": "gering", "ursache": ursache, "massnahme": "Nachgeprüft"},
                headers={**qs, "If-Match": f'"{a["version"]}"'},
            )
        )
    return [a["nummer"] for a in offen["items"]]
