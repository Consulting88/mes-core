# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einheitliche Fehlerantworten nach RFC 9457 (``application/problem+json``)."""

import uuid

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm.exc import StaleDataError

from app.domain.abweichung import (
    AbweichungAbgeschlossenError,
    OffeneAbweichungError,
    UngueltigeAbweichungError,
)
from app.domain.ausfuehrung import (
    AbweichungOhneKommentarError,
    MengenkorrekturError,
    OffenePflichtschritteError,
    UebernahmeError,
    UngueltigeIstwerteError,
)
from app.domain.chargen import (
    ChargeNichtVerwendbarError,
    OffeneChargenpositionenError,
    StatuswechselError,
    VerbrauchError,
)
from app.domain.feinplanung import ReihenfolgeError
from app.domain.oee import ZeitraumError
from app.domain.qm import (
    FreigabeNachPruefungError,
    UngueltigerPruefplanError,
    UngueltigesPruefergebnisError,
)
from app.domain.rezeptur import InvalidRecipeError, ReleaseNotPossibleError
from app.domain.rules import DomainError, InvalidHierarchy, InvalidQuantity
from app.domain.signatur import SignaturUngueltigError
from app.domain.stoerung import StoerungStatusError, UngueltigeStoermeldungError
from app.domain.wartung import UngueltigerWartungsplanError
from app.services.errors import (
    ConflictError,
    InvalidReferenceError,
    NotFoundError,
    PluginAbgelehnt,
    SignaturErforderlich,
    VersionConflictError,
)
from app.services.maschinendaten import UngueltigerZeitraumError

PROBLEM_JSON = "application/problem+json"


class FieldError(BaseModel):
    feld: str
    meldung: str


class SignaturAnforderung(BaseModel):
    bedeutung: str = Field(description="Wofür unterschrieben wird, z. B. „Freigabe“")
    hinweis: str
    plugin: str | None = None
    anforderung: uuid.UUID | None = Field(
        None, description="Einmalige ID dieser Anforderung, zugleich die nonce der Anmeldung"
    )


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    errors: list[FieldError] | None = None
    signatur: SignaturAnforderung | None = Field(
        None, description="Nur bei 428: die verlangte Signatur"
    )


class ProblemError(Exception):
    def __init__(
        self,
        status: int,
        title: str,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
        errors: list[FieldError] | None = None,
        signatur: SignaturAnforderung | None = None,
    ) -> None:
        super().__init__(title)
        self.problem = ProblemDetails(
            title=title, status=status, detail=detail, errors=errors, signatur=signatur
        )
        self.headers = headers


def problem_response(status: int, title: str) -> dict[int | str, dict[str, object]]:
    """Eintrag für ``responses=`` in Routen-Dekoratoren (OpenAPI-Doku)."""
    return {status: {"model": ProblemDetails, "description": title}}


def _response(problem: ProblemDetails, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        problem.model_dump(mode="json", exclude_none=True),
        status_code=problem.status,
        media_type=PROBLEM_JSON,
        headers=headers,
    )


def _to_problem(exc: Exception) -> ProblemError:
    """Service- und Domänenfehler → HTTP-Problem."""
    match exc:
        case ProblemError():
            return exc
        case NotFoundError():
            return ProblemError(status.HTTP_404_NOT_FOUND, "Nicht gefunden", str(exc))
        case VersionConflictError() | StaleDataError():
            return ProblemError(
                status.HTTP_412_PRECONDITION_FAILED,
                "Zwischenzeitlich geändert",
                str(VersionConflictError()),
            )
        case OffeneChargenpositionenError():
            return ProblemError(
                status.HTTP_409_CONFLICT,
                "Chargen fehlen",
                str(exc),
                errors=[
                    FieldError(feld=f"chargen.{nr}", meldung="kein Verbrauch gebucht")
                    for nr in exc.materialien
                ],
            )
        case ChargeNichtVerwendbarError():
            return ProblemError(status.HTTP_409_CONFLICT, "Charge nicht verwendbar", str(exc))
        case VerbrauchError() | StatuswechselError():
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Ungültige Eingabe", str(exc)
            )
        case OffenePflichtschritteError():
            return ProblemError(
                status.HTTP_409_CONFLICT,
                "Pflichtschritte offen",
                str(exc),
                errors=[
                    FieldError(feld=f"schritte.{nr}", meldung="nicht quittiert")
                    for nr in exc.schritte
                ],
            )
        case AbweichungOhneKommentarError():
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Abweichung begründen",
                str(exc),
                errors=[FieldError(feld="kommentar", meldung=str(exc))],
            )
        case SignaturErforderlich():
            return ProblemError(
                status.HTTP_428_PRECONDITION_REQUIRED,
                "Signatur erforderlich",
                str(exc),
                signatur=SignaturAnforderung(
                    bedeutung=exc.bedeutung,
                    hinweis=str(exc),
                    plugin=exc.plugin,
                    anforderung=exc.anforderung_id,
                ),
            )
        case SignaturUngueltigError():
            return ProblemError(status.HTTP_403_FORBIDDEN, "Signatur ungültig", str(exc))
        case PluginAbgelehnt():
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Abgelehnt von Plugin {exc.plugin}" if exc.plugin else "Abgelehnt",
                str(exc),
                errors=[FieldError(feld=exc.feld, meldung=str(exc))] if exc.feld else None,
            )
        case UebernahmeError():
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Messwert passt nicht",
                str(exc),
                errors=[FieldError(feld="uebernommen", meldung=str(exc))],
            )
        case (
            UngueltigeIstwerteError()
            | MengenkorrekturError()
            | UngueltigerZeitraumError()
            | ZeitraumError()
        ):
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Ungültige Eingabe", str(exc)
            )
        case OffeneAbweichungError():
            return ProblemError(status.HTTP_409_CONFLICT, "Freigabe nicht möglich", str(exc))
        case StoerungStatusError():
            return ProblemError(status.HTTP_409_CONFLICT, "Status passt nicht", str(exc))
        case AbweichungAbgeschlossenError():
            return ProblemError(status.HTTP_409_CONFLICT, "Abweichung abgeschlossen", str(exc))
        case FreigabeNachPruefungError():
            return ProblemError(status.HTTP_409_CONFLICT, "Freigabe nicht möglich", str(exc))
        case ReleaseNotPossibleError():
            return ProblemError(
                status.HTTP_409_CONFLICT,
                "Freigabe nicht möglich",
                "; ".join(exc.issues),
                errors=[FieldError(feld="inhalt", meldung=i) for i in exc.issues],
            )
        case (
            InvalidReferenceError()
            | InvalidHierarchy()
            | InvalidQuantity()
            | InvalidRecipeError()
            | UngueltigerPruefplanError()
            | UngueltigesPruefergebnisError()
            | UngueltigeAbweichungError()
            | ReihenfolgeError()
            | UngueltigerWartungsplanError()
            | UngueltigeStoermeldungError()
        ):
            return ProblemError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Ungültige Eingabe", str(exc)
            )
        case ConflictError() | DomainError():
            return ProblemError(status.HTTP_409_CONFLICT, "Konflikt", str(exc))
    raise exc


async def _handle(_: Request, exc: Exception) -> JSONResponse:
    error = _to_problem(exc)
    return _response(error.problem, error.headers)


async def _handle_validation(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # pragma: no cover
        raise exc
    errors = [
        FieldError(
            feld=".".join(str(part) for part in err["loc"] if part != "body"),
            meldung=str(err["msg"]),
        )
        for err in exc.errors()
    ]
    return _response(
        ProblemDetails(
            title="Ungültige Eingabe",
            status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{len(errors)} Feld(er) ungültig",
            errors=errors,
        )
    )


def register_error_handlers(app: FastAPI) -> None:
    for exc_type in (
        ProblemError,
        NotFoundError,
        InvalidReferenceError,
        ConflictError,
        VersionConflictError,
        PluginAbgelehnt,
        StaleDataError,
        DomainError,
        UngueltigerZeitraumError,
    ):
        app.add_exception_handler(exc_type, _handle)
    app.add_exception_handler(RequestValidationError, _handle_validation)
