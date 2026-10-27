# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liveness- und Readiness-Endpunkte für Docker-Healthchecks und Monitoring."""

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

Probe = Callable[[], Awaitable[None]]
"""Prüft eine Abhängigkeit; wirft bei Fehler eine Exception."""

CheckResult = Literal["ok", "error"]


class HealthStatus(BaseModel):
    status: CheckResult
    checks: dict[str, CheckResult] = Field(default_factory=dict)


router = APIRouter(prefix="/health", tags=["health"])


def get_probes(request: Request) -> dict[str, Probe]:
    probes: dict[str, Probe] = request.app.state.probes
    return probes


@router.get("/live", summary="Prozess läuft")
async def live() -> HealthStatus:
    return HealthStatus(status="ok")


@router.get(
    "/ready",
    summary="Abhängigkeiten (Datenbank, MQTT) erreichbar",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthStatus}},
)
async def ready(
    response: Response, probes: Annotated[dict[str, Probe], Depends(get_probes)]
) -> HealthStatus:
    checks: dict[str, CheckResult] = {}
    for name, probe in probes.items():
        try:
            await probe()
            checks[name] = "ok"
        except Exception:
            logger.warning("Readiness-Check %s fehlgeschlagen", name, exc_info=True)
            checks[name] = "error"

    if all(result == "ok" for result in checks.values()):
        return HealthStatus(status="ok", checks=checks)
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthStatus(status="error", checks=checks)
