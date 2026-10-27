# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ChangeLog, Event
from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_material, if_match, ok, problem
from tests.integration.conftest import as_role, unique

URL = "/api/v1/materialien"


async def test_create_returns_201_with_etag_and_location(api: AsyncClient, idp: TestIdp) -> None:
    nummer = unique("M")
    response = await api.post(
        URL,
        json={
            "nummer": nummer,
            "bezeichnung": " Paprika ",
            "einheit": "kg",
            "chargenpflichtig": True,
        },
        headers=as_role(idp, "planer", "julia"),
    )

    body = ok(response, 201)
    assert body["bezeichnung"] == "Paprika"
    assert body["chargenpflichtig"] is True
    assert response.headers["ETag"] == '"1"'
    assert response.headers["Location"] == f"{URL}/{body['id']}"


async def test_create_writes_event_and_change_log_with_user(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    body = ok(
        await api.post(
            URL,
            json={"nummer": unique("M"), "bezeichnung": "Salz", "einheit": "kg"},
            headers=as_role(idp, "planer", "julia"),
        ),
        201,
    )

    async with sessionmaker() as session:
        event = await session.scalar(
            select(Event).where(
                Event.typ == "material.angelegt", Event.payload["id"].astext == body["id"]
            )
        )
        log = await session.scalar(
            select(ChangeLog).where(ChangeLog.datensatz_id == uuid.UUID(body["id"]))
        )
    assert event is not None
    assert event.payload["benutzer"] == "julia"
    assert log is not None
    assert log.benutzer == "julia"


async def test_duplicate_number_409(api: AsyncClient, idp: TestIdp) -> None:
    existing = await create_material(api, idp)

    response = await api.post(
        URL,
        json={"nummer": existing["nummer"], "bezeichnung": "Doppelt", "einheit": "kg"},
        headers=as_role(idp, "planer"),
    )

    assert problem(response, 409)["detail"] == "Diese Materialnummer existiert bereits"


async def test_werker_may_read_but_not_write(api: AsyncClient, idp: TestIdp) -> None:
    assert (await api.get(URL, headers=as_role(idp, "werker"))).status_code == 200

    response = await api.post(
        URL,
        json={"nummer": unique("M"), "bezeichnung": "x", "einheit": "kg"},
        headers=as_role(idp, "werker"),
    )
    problem(response, 403)


async def test_validation_errors_as_problem_json(api: AsyncClient, idp: TestIdp) -> None:
    response = await api.post(
        URL, json={"bezeichnung": "", "einheit": "kg"}, headers=as_role(idp, "planer")
    )

    body = problem(response, 422)
    assert {e["feld"] for e in body["errors"]} == {"nummer", "bezeichnung"}


async def test_unknown_id_404(api: AsyncClient, idp: TestIdp) -> None:
    problem(await api.get(f"{URL}/{uuid.uuid4()}", headers=as_role(idp, "werker")), 404)


async def test_update_requires_if_match_428(api: AsyncClient, idp: TestIdp) -> None:
    material = await create_material(api, idp)

    response = await api.patch(
        f"{URL}/{material['id']}", json={"bezeichnung": "Neu"}, headers=as_role(idp, "planer")
    )

    problem(response, 428)


async def test_update_with_current_etag_increments_version(api: AsyncClient, idp: TestIdp) -> None:
    material = await create_material(api, idp)
    read = await api.get(f"{URL}/{material['id']}", headers=as_role(idp, "planer"))

    response = await api.patch(
        f"{URL}/{material['id']}",
        json={"bezeichnung": "Neu", "aktiv": False},
        headers={**as_role(idp, "planer"), **if_match(read)},
    )

    body = ok(response)
    assert (body["bezeichnung"], body["aktiv"], body["version"]) == ("Neu", False, 2)
    assert response.headers["ETag"] == '"2"'


async def test_stale_etag_412(api: AsyncClient, idp: TestIdp) -> None:
    material = await create_material(api, idp)
    headers = {**as_role(idp, "planer"), "If-Match": '"1"'}
    ok(await api.patch(f"{URL}/{material['id']}", json={"bezeichnung": "A"}, headers=headers))

    response = await api.patch(
        f"{URL}/{material['id']}", json={"bezeichnung": "B"}, headers=headers
    )

    assert "zwischenzeitlich geändert" in problem(response, 412)["detail"]


async def test_number_is_immutable(api: AsyncClient, idp: TestIdp) -> None:
    material = await create_material(api, idp)

    response = await api.patch(
        f"{URL}/{material['id']}",
        json={"nummer": "neu"},
        headers={**as_role(idp, "planer"), "If-Match": '"1"'},
    )

    problem(response, 422)


async def test_search_filter_and_paging(api: AsyncClient, idp: TestIdp) -> None:
    marker = unique("Suchtest")
    for i in range(3):
        await create_material(api, idp, bezeichnung=f"{marker} {i}")
    inactive = await create_material(api, idp, bezeichnung=f"{marker} inaktiv")
    await api.patch(
        f"{URL}/{inactive['id']}",
        json={"aktiv": False},
        headers={**as_role(idp, "planer"), "If-Match": '"1"'},
    )

    page = ok(
        await api.get(
            URL,
            params={"suche": marker, "aktiv": "true", "limit": 2},
            headers=as_role(idp, "werker"),
        )
    )

    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert all(item["aktiv"] for item in page["items"])
