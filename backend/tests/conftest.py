# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


@pytest.fixture
def app() -> FastAPI:
    # ASGITransport startet keinen Lifespan – DB/MQTT werden in Unit-Tests nie kontaktiert.
    return create_app(Settings(database_url=SecretStr("postgresql+asyncpg://test@localhost/test")))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
