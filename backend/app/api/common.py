# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsame API-Bausteine: Optimistic Locking per ETag/If-Match, Seiten, Mengen."""

from decimal import Decimal
from typing import Annotated

from fastapi import Depends, Header, Query, Response, status
from pydantic import BaseModel, Field, PlainSerializer

from app.api.errors import ProblemDetails, ProblemError

Menge = Annotated[
    Decimal,
    PlainSerializer(lambda v: format(v.normalize(), "f"), return_type=str, when_used="json"),
    Field(description='Dezimalzahl als String, z. B. "50.25" – ohne Rundungsfehler'),
]


def etag(version: int) -> str:
    return f'"{version}"'


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = etag(version)


async def if_match(
    if_match: Annotated[
        str | None,
        Header(description="ETag aus dem letzten Lesen – schützt vor Überschreiben"),
    ] = None,
) -> int:
    if if_match is None:
        raise ProblemError(
            status.HTTP_428_PRECONDITION_REQUIRED,
            "Vorbedingung erforderlich",
            "Header If-Match mit dem ETag des gelesenen Datensatzes fehlt",
        )
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        raise ProblemError(
            status.HTTP_412_PRECONDITION_FAILED, "Version passt nicht", "If-Match ist ungültig"
        )
    return int(value)


IfMatch = Annotated[int, Depends(if_match)]

WRITE_RESPONSES: dict[int | str, dict[str, object]] = {
    status.HTTP_401_UNAUTHORIZED: {"model": ProblemDetails, "description": "Nicht angemeldet"},
    status.HTTP_403_FORBIDDEN: {"model": ProblemDetails, "description": "Keine Berechtigung"},
    status.HTTP_404_NOT_FOUND: {"model": ProblemDetails, "description": "Nicht gefunden"},
    status.HTTP_409_CONFLICT: {"model": ProblemDetails, "description": "Konflikt"},
    status.HTTP_412_PRECONDITION_FAILED: {
        "model": ProblemDetails,
        "description": "Zwischenzeitlich geändert",
    },
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ProblemDetails, "description": "Ungültig"},
    status.HTTP_428_PRECONDITION_REQUIRED: {
        "model": ProblemDetails,
        "description": "If-Match fehlt",
    },
}
READ_RESPONSES: dict[int | str, dict[str, object]] = {
    k: v for k, v in WRITE_RESPONSES.items() if k in (401, 403, 404)
}


Limit = Annotated[int, Query(ge=1, le=200, description="Max. Anzahl Einträge")]
Offset = Annotated[int, Query(ge=0, description="Anzahl übersprungener Einträge")]


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int
