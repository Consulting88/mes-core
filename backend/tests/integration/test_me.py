# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_sessionmaker
from app.api.security import get_token_verifier
from app.config import Settings
from app.db.models import ChangeLog, Personnel
from app.domain.enums import Role
from app.main import create_app
from tests.auth_helpers import ISSUER, TestIdp, verifier_for
from tests.integration.conftest import IntegrationDatabase, unique


@pytest.fixture
def idp() -> TestIdp:
    return TestIdp()


@pytest.fixture
async def client(
    migrated_db: IntegrationDatabase,
    sessionmaker: async_sessionmaker[AsyncSession],
    idp: TestIdp,
) -> AsyncIterator[AsyncClient]:
    app = create_app(Settings(database_url=SecretStr(migrated_db.app_url), oidc_issuer=ISSUER))
    app.dependency_overrides[get_token_verifier] = lambda: verifier_for(idp)
    app.dependency_overrides[get_sessionmaker] = lambda: sessionmaker
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _personnel(sessionmaker: async_sessionmaker[AsyncSession], sub: str) -> Personnel:
    async with sessionmaker() as session:
        return (await session.scalars(select(Personnel).where(Personnel.keycloak_sub == sub))).one()


async def _log(
    sessionmaker: async_sessionmaker[AsyncSession], personnel: Personnel
) -> list[ChangeLog]:
    async with sessionmaker() as session:
        result = await session.scalars(
            select(ChangeLog).where(ChangeLog.datensatz_id == personnel.id).order_by(ChangeLog.id)
        )
        return list(result)


async def test_first_login_creates_personnel(
    client: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    sub, username = unique("sub"), unique("anna")
    token = idp.token(roles=["planer", "qualitaet"], sub=sub, username=username)

    response = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    body = response.json()
    assert body["roles"] == ["planer", "qualitaet"]
    assert "rezeptur.freigeben" in body["permissions"]
    assert "auftrag.ausfuehren" not in body["permissions"]

    personnel = await _personnel(sessionmaker, sub)
    assert str(personnel.id) == body["personnel_id"]
    assert personnel.rollen == ["planer", "qualitaet"]

    [entry] = await _log(sessionmaker, personnel)
    assert (entry.aktion, entry.benutzer) == ("INSERT", username)


async def test_repeat_login_without_changes_writes_nothing(
    client: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    sub, username = unique("sub"), unique("bernd")
    headers = {"Authorization": f"Bearer {idp.token(sub=sub, username=username)}"}

    first = (await client.get("/api/v1/me", headers=headers)).json()
    second = (await client.get("/api/v1/me", headers=headers)).json()

    assert first["personnel_id"] == second["personnel_id"]
    assert len(await _log(sessionmaker, await _personnel(sessionmaker, sub))) == 1


async def test_role_change_in_keycloak_is_mirrored(
    client: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    sub, username = unique("sub"), unique("carla")

    await client.get(
        "/api/v1/me",
        headers={
            "Authorization": f"Bearer {idp.token(roles=['werker'], sub=sub, username=username)}"
        },
    )
    await client.get(
        "/api/v1/me",
        headers={
            "Authorization": f"Bearer {idp.token(roles=['admin'], sub=sub, username=username)}"
        },
    )

    personnel = await _personnel(sessionmaker, sub)
    assert personnel.rollen == ["admin"]
    assert personnel.version == 2
    _insert, update = await _log(sessionmaker, personnel)
    assert update.aktion == "UPDATE"
    assert update.alt is not None
    assert update.alt["rollen"] == ["werker"]


async def test_me_requires_token(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/me")).status_code == 401


@pytest.mark.parametrize("rolle", [r.value for r in Role])
async def test_every_role_can_sign_in(
    client: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession], rolle: str
) -> None:
    """Jede Rolle der Anwendung passt zur Prüfung der Rollen in ``personnel`` (Migrationen)."""
    sub = unique("sub")
    token = idp.token(roles=[rolle], sub=sub, username=unique(rolle))
    response = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    assert (await _personnel(sessionmaker, sub)).rollen == [rolle]
