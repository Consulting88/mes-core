# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import ok, problem
from tests.integration.conftest import as_role, unique

URL = "/api/v1/personal"


async def _login(api: AsyncClient, idp: TestIdp, role: str) -> str:
    username = unique(role)
    me = ok(await api.get("/api/v1/me", headers=as_role(idp, role, username)))
    return str(me["personnel_id"])


async def test_admin_maintains_qualifications(api: AsyncClient, idp: TestIdp) -> None:
    person_id = await _login(api, idp, "werker")

    response = await api.patch(
        f"{URL}/{person_id}",
        json={"qualifikationen": ["Waage", "Stapler", "Waage"]},
        headers={**as_role(idp, "admin"), "If-Match": '"1"'},
    )

    body = ok(response)
    assert body["qualifikationen"] == ["Stapler", "Waage"]
    assert body["rollen"] == ["werker"]
    assert response.headers["ETag"] == '"2"'

    listed = await api.get(URL, headers=as_role(idp, "werker"))
    assert any(p["id"] == person_id for p in listed.json())


async def test_roles_are_not_editable_here(api: AsyncClient, idp: TestIdp) -> None:
    person_id = await _login(api, idp, "werker")

    response = await api.patch(
        f"{URL}/{person_id}",
        json={"rollen": ["admin"]},
        headers={**as_role(idp, "admin"), "If-Match": '"1"'},
    )

    problem(response, 422)


async def test_planer_may_not_manage_personnel(api: AsyncClient, idp: TestIdp) -> None:
    person_id = await _login(api, idp, "werker")

    response = await api.patch(
        f"{URL}/{person_id}",
        json={"qualifikationen": ["x"]},
        headers={**as_role(idp, "planer"), "If-Match": '"1"'},
    )

    problem(response, 403)
