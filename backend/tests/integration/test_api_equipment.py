# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Any

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import ok, problem
from tests.integration.conftest import as_role, unique

URL = "/api/v1/equipment"


async def _create(
    api: AsyncClient, idp: TestIdp, typ: str, kennung: str, parent: dict[str, Any] | None = None
) -> dict[str, Any]:
    return ok(
        await api.post(
            URL,
            json={
                "typ": typ,
                "kennung": kennung,
                "bezeichnung": kennung.title(),
                "parent_id": parent["id"] if parent else None,
            },
            headers=as_role(idp, "planer"),
        ),
        201,
    )


async def _werk(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    return await _create(api, idp, "werk", unique("werk").lower())


async def test_hierarchy_builds_uns_path(api: AsyncClient, idp: TestIdp) -> None:
    werk = await _werk(api, idp)
    bereich = await _create(api, idp, "bereich", "mischerei", werk)
    linie = await _create(api, idp, "linie", "linie1", bereich)
    maschine = await _create(api, idp, "maschine", "mischer1", linie)

    assert maschine["uns_pfad"] == f"{werk['kennung']}/mischerei/linie1/mischer1"

    response = await api.get(URL, headers=as_role(idp, "werker"))
    assert response.status_code == 200
    paths = [e["uns_pfad"] for e in response.json() if e["uns_pfad"].startswith(werk["kennung"])]
    assert paths == sorted(paths)
    assert len(paths) == 4


async def test_wrong_level_rejected_422(api: AsyncClient, idp: TestIdp) -> None:
    werk = await _werk(api, idp)

    response = await api.post(
        URL,
        json={"typ": "linie", "kennung": "linie1", "bezeichnung": "L", "parent_id": werk["id"]},
        headers=as_role(idp, "planer"),
    )

    problem(response, 422)


async def test_unknown_parent_422(api: AsyncClient, idp: TestIdp) -> None:
    response = await api.post(
        URL,
        json={"typ": "bereich", "kennung": "b", "bezeichnung": "B", "parent_id": str(uuid.uuid4())},
        headers=as_role(idp, "planer"),
    )

    problem(response, 422)


async def test_invalid_kennung_422(api: AsyncClient, idp: TestIdp) -> None:
    response = await api.post(
        URL,
        json={"typ": "werk", "kennung": "Werk 1", "bezeichnung": "Werk"},
        headers=as_role(idp, "planer"),
    )

    assert problem(response, 422)["errors"][0]["feld"] == "kennung"


async def test_duplicate_kennung_under_same_parent_409(api: AsyncClient, idp: TestIdp) -> None:
    werk = await _werk(api, idp)
    await _create(api, idp, "bereich", "lager", werk)

    response = await api.post(
        URL,
        json={"typ": "bereich", "kennung": "lager", "bezeichnung": "B", "parent_id": werk["id"]},
        headers=as_role(idp, "planer"),
    )

    problem(response, 409)


async def test_parent_with_active_children_cannot_be_deactivated(
    api: AsyncClient, idp: TestIdp
) -> None:
    werk = await _werk(api, idp)
    bereich = await _create(api, idp, "bereich", "montage", werk)
    planer = as_role(idp, "planer")

    response = await api.patch(
        f"{URL}/{werk['id']}", json={"aktiv": False}, headers={**planer, "If-Match": '"1"'}
    )
    problem(response, 409)

    ok(
        await api.patch(
            f"{URL}/{bereich['id']}", json={"aktiv": False}, headers={**planer, "If-Match": '"1"'}
        )
    )
    ok(
        await api.patch(
            f"{URL}/{werk['id']}", json={"aktiv": False}, headers={**planer, "If-Match": '"1"'}
        )
    )


async def test_kennung_cannot_be_changed(api: AsyncClient, idp: TestIdp) -> None:
    werk = await _werk(api, idp)

    response = await api.patch(
        f"{URL}/{werk['id']}",
        json={"kennung": "anders"},
        headers={**as_role(idp, "planer"), "If-Match": '"1"'},
    )

    problem(response, 422)
