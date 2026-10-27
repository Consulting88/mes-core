# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einheitliche Fehlerantworten nach RFC 9457 (``application/problem+json``)."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

PROBLEM_JSON = "application/problem+json"


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None


class ProblemError(Exception):
    def __init__(
        self,
        status: int,
        title: str,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(title)
        self.problem = ProblemDetails(title=title, status=status, detail=detail)
        self.headers = headers


def problem_response(status: int, title: str) -> dict[int | str, dict[str, object]]:
    """Eintrag für ``responses=`` in Routen-Dekoratoren (OpenAPI-Doku)."""
    return {status: {"model": ProblemDetails, "description": title}}


async def _handle_problem(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ProblemError):  # pragma: no cover – nur für ProblemError registriert
        raise exc
    return JSONResponse(
        exc.problem.model_dump(exclude_none=True),
        status_code=exc.problem.status,
        media_type=PROBLEM_JSON,
        headers=exc.headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ProblemError, _handle_problem)
