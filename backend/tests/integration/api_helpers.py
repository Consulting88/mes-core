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
