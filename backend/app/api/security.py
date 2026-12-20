# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authentifizierung und Autorisierung für Endpunkte.

Verwendung::

    @router.post("/material", dependencies=[Depends(require(Permission.STAMMDATEN_PFLEGEN))])
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request, status
from fastapi.security import OAuth2AuthorizationCodeBearer

from app.api.errors import ProblemError
from app.auth.oidc import InvalidTokenError, TokenVerifier
from app.domain.permissions import Permission, Principal

# Die URLs setzt create_app() aus der Konfiguration (für den Login in der Swagger UI).
oauth2_scheme = OAuth2AuthorizationCodeBearer(
    authorizationUrl="/oidc/auth",
    tokenUrl="/oidc/token",
    scheme_name="keycloak",
    auto_error=False,
)

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}


def configure_oauth2_urls(issuer: str) -> None:
    flows = oauth2_scheme.model.flows  # type: ignore[attr-defined]
    flows.authorizationCode.authorizationUrl = f"{issuer}/protocol/openid-connect/auth"
    flows.authorizationCode.tokenUrl = f"{issuer}/protocol/openid-connect/token"


def ungueltiges_token(exc: InvalidTokenError) -> ProblemError:
    return ProblemError(
        status.HTTP_401_UNAUTHORIZED,
        "Nicht angemeldet",
        str(exc),
        headers=_UNAUTHORIZED_HEADERS,
    )


def get_token_verifier(request: Request) -> TokenVerifier:
    verifier: TokenVerifier = request.app.state.token_verifier
    return verifier


async def current_principal(
    token: Annotated[str | None, Depends(oauth2_scheme)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
) -> Principal:
    if not token:
        raise ProblemError(
            status.HTTP_401_UNAUTHORIZED,
            "Nicht angemeldet",
            "Bearer-Token fehlt",
            headers=_UNAUTHORIZED_HEADERS,
        )
    try:
        return await verifier.verify(token)
    except InvalidTokenError as exc:
        raise ungueltiges_token(exc) from exc


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require(permission: Permission) -> Callable[[Principal], Awaitable[Principal]]:
    async def dependency(principal: CurrentPrincipal) -> Principal:
        if not principal.can(permission):
            raise ProblemError(
                status.HTTP_403_FORBIDDEN,
                "Keine Berechtigung",
                f"Berechtigung {permission.value!r} fehlt",
            )
        return principal

    return dependency
