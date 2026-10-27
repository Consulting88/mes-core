# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import FastAPI
from httpx import AsyncClient

from app.api.health import Probe, get_probes


async def _ok() -> None:
    return None


async def _down() -> None:
    raise ConnectionError("nicht erreichbar")


def _use_probes(app: FastAPI, probes: dict[str, Probe]) -> None:
    app.dependency_overrides[get_probes] = lambda: probes


async def test_live_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {}}


async def test_ready_when_all_dependencies_up(app: FastAPI, client: AsyncClient) -> None:
    _use_probes(app, {"database": _ok, "mqtt": _ok})

    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "mqtt": "ok"}}


async def test_ready_returns_503_when_database_down(app: FastAPI, client: AsyncClient) -> None:
    _use_probes(app, {"database": _down, "mqtt": _ok})

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "checks": {"database": "error", "mqtt": "ok"}}


async def test_ready_returns_503_when_all_dependencies_down(
    app: FastAPI, client: AsyncClient
) -> None:
    _use_probes(app, {"database": _down, "mqtt": _down})

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "error", "mqtt": "error"}


async def test_openapi_documents_health_endpoints(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    paths = response.json()["paths"]
    assert "/health/live" in paths
    assert "503" in paths["/health/ready"]["get"]["responses"]
