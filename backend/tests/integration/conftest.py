# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Integrationstests gegen eine echte TimescaleDB.

``MES_TEST_DATABASE_URL`` zeigt auf einen **Superuser**. Je Testlauf wird eine frische Datenbank
angelegt, die der Rolle ``mes_it_owner`` gehört; die Anwendung läuft als ``mes_it_app`` –
also mit denselben Rechten wie in Produktion.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import NullPool, make_url, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.deps import get_sessionmaker
from app.api.security import get_token_verifier
from app.config import Settings
from app.db.session import create_sessionmaker
from app.main import create_app
from tests.auth_helpers import ISSUER, TestIdp, verifier_for

ADMIN_URL = os.environ.get("MES_TEST_DATABASE_URL")
OWNER_ROLE = "mes_it_owner"
APP_ROLE = "mes_it_app"
ROLE_PASSWORD = "mes-it-nur-fuer-tests"
BACKEND_DIR = Path(__file__).resolve().parents[2]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if Path(str(item.path)).is_relative_to(Path(__file__).parent):
            item.add_marker(pytest.mark.integration)
            if not ADMIN_URL:
                item.add_marker(pytest.mark.skip(reason="MES_TEST_DATABASE_URL nicht gesetzt"))


@dataclass(frozen=True)
class IntegrationDatabase:
    name: str
    owner_url: str
    app_url: str


def _url(database: str, user: str | None = None, password: str | None = None) -> str:
    assert ADMIN_URL is not None
    url = make_url(ADMIN_URL).set(database=database)
    if user is not None:
        url = url.set(username=user, password=password)
    return url.render_as_string(hide_password=False)


async def _execute_autocommit(url: str, statements: list[str]) -> None:
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            for statement in statements:
                await conn.execute(text(statement))
    finally:
        await engine.dispose()


def _ensure_role(role: str) -> str:
    return (
        f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') "
        f"THEN CREATE ROLE {role} LOGIN PASSWORD '{ROLE_PASSWORD}'; END IF; END $$"
    )


def create_test_database() -> IntegrationDatabase:
    assert ADMIN_URL is not None
    name = f"mes_it_{uuid4().hex[:10]}"
    admin_db = make_url(ADMIN_URL).database or "postgres"
    asyncio.run(
        _execute_autocommit(
            _url(admin_db),
            [
                _ensure_role(OWNER_ROLE),
                _ensure_role(APP_ROLE),
                f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}',
                f'REVOKE ALL ON DATABASE "{name}" FROM PUBLIC',
                f'GRANT CONNECT ON DATABASE "{name}" TO {OWNER_ROLE}, {APP_ROLE}',
            ],
        )
    )
    asyncio.run(_execute_autocommit(_url(name), ["CREATE EXTENSION IF NOT EXISTS timescaledb"]))
    return IntegrationDatabase(
        name=name,
        owner_url=_url(name, OWNER_ROLE, ROLE_PASSWORD),
        app_url=_url(name, APP_ROLE, ROLE_PASSWORD),
    )


def drop_test_database(db: IntegrationDatabase) -> None:
    admin_db = make_url(ADMIN_URL).database if ADMIN_URL else None
    asyncio.run(
        _execute_autocommit(
            _url(admin_db or "postgres"), [f'DROP DATABASE IF EXISTS "{db.name}" WITH (FORCE)']
        )
    )


def alembic_config(db: IntegrationDatabase) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["database_url"] = db.owner_url
    cfg.attributes["app_role"] = APP_ROLE
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_db() -> Iterator[IntegrationDatabase]:
    db = create_test_database()
    try:
        command.upgrade(alembic_config(db), "head")
        yield db
    finally:
        drop_test_database(db)


@pytest.fixture
async def app_engine(migrated_db: IntegrationDatabase) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_db.app_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
async def owner_engine(migrated_db: IntegrationDatabase) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_db.owner_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessionmaker(app_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(app_engine)


@pytest.fixture
def idp() -> TestIdp:
    return TestIdp()


@pytest.fixture
async def api(
    migrated_db: IntegrationDatabase,
    sessionmaker: async_sessionmaker[AsyncSession],
    idp: TestIdp,
) -> AsyncIterator[AsyncClient]:
    """API-Client gegen die Testdatenbank; Tokens stellt ``idp`` aus (siehe ``as_role``)."""
    app = create_app(Settings(database_url=SecretStr(migrated_db.app_url), oidc_issuer=ISSUER))
    app.dependency_overrides[get_token_verifier] = lambda: verifier_for(idp)
    app.dependency_overrides[get_sessionmaker] = lambda: sessionmaker
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


def as_role(idp: TestIdp, role: str, username: str | None = None) -> dict[str, str]:
    name = username or f"test-{role}"
    token = idp.token(roles=[role], username=name, sub=f"sub-{name}")
    return {"Authorization": f"Bearer {token}"}


def unique(prefix: str) -> str:
    """Eindeutiger fachlicher Schlüssel – alle Tests teilen sich eine Datenbank."""
    return f"{prefix}-{uuid4().hex[:8]}"
