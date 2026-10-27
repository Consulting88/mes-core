# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.api.security import get_token_verifier
from app.config import Settings
from app.main import create_app
from tests.auth_helpers import ISSUER, TestIdp, verifier_for


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=SecretStr("postgresql+asyncpg://test@localhost/test"), oidc_issuer=ISSUER
    )


@pytest.fixture
def idp() -> TestIdp:
    return TestIdp()


@pytest.fixture
def app(settings: Settings, idp: TestIdp) -> FastAPI:
    # ASGITransport startet keinen Lifespan – DB/MQTT werden in Unit-Tests nie kontaktiert.
    application = create_app(settings)
    application.dependency_overrides[get_token_verifier] = lambda: verifier_for(idp)
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
