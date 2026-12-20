# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prüfung von OIDC-Access-Tokens (RS256) gegen die Schlüssel des Identity Providers."""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx
import jwt

from app.domain.enums import Role
from app.domain.permissions import Principal

logger = logging.getLogger(__name__)

ALGORITHMS = ["RS256"]


class InvalidTokenError(Exception):
    """Token fehlt, ist abgelaufen, gefälscht oder nicht für uns ausgestellt."""


class KeyProvider(Protocol):
    async def get_key(self, kid: str) -> jwt.PyJWK: ...


class JwksCache:
    """Lädt und cacht den JWKS. Unbekannte Key-ID → einmal nachladen (Schlüsselwechsel)."""

    def __init__(
        self,
        url: str,
        http: httpx.AsyncClient,
        ttl_s: float = 600.0,
        min_refresh_interval_s: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._http = http
        self._ttl_s = ttl_s
        self._min_refresh_interval_s = min_refresh_interval_s
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def get_key(self, kid: str) -> jwt.PyJWK:
        if self._is_stale() or kid not in self._keys:
            await self._refresh(force=kid not in self._keys)
        try:
            return self._keys[kid]
        except KeyError:
            raise InvalidTokenError(f"Unbekannter Signaturschlüssel {kid!r}") from None

    def _is_stale(self) -> bool:
        return self._fetched_at is None or self._clock() - self._fetched_at > self._ttl_s

    async def _refresh(self, *, force: bool) -> None:
        async with self._lock:
            now = self._clock()
            recently = (
                self._fetched_at is not None
                and now - self._fetched_at < self._min_refresh_interval_s
            )
            # Schutz vor Lastspitzen durch Tokens mit erfundenen Key-IDs.
            if recently or (not force and not self._is_stale()):
                return
            try:
                response = await self._http.get(self._url)
                response.raise_for_status()
                key_set = jwt.PyJWKSet.from_dict(response.json())
            except (httpx.HTTPError, jwt.PyJWKSetError, ValueError) as exc:
                logger.warning("JWKS von %s nicht ladbar: %s", self._url, exc)
                if not self._keys:
                    raise InvalidTokenError("Signaturschlüssel nicht verfügbar") from exc
                return
            self._keys = {k.key_id: k for k in key_set.keys if k.key_id}
            self._fetched_at = now


class TokenVerifier:
    def __init__(self, keys: KeyProvider, issuer: str, audience: str, leeway_s: int = 30) -> None:
        self._keys = keys
        self._issuer = issuer
        self._audience = audience
        self._leeway_s = leeway_s

    async def verify(self, token: str) -> Principal:
        return principal_from_claims(await self.claims(token))

    async def claims(self, token: str, audience: str | None = None) -> dict[str, Any]:
        """Geprüfte Claims (Signatur, Aussteller, Audience, Ablauf).

        ``audience``: abweichender Empfänger, beim ID-Token der anmeldende Client.
        """
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Token nicht lesbar") from exc
        kid = header.get("kid")
        if not isinstance(kid, str) or header.get("alg") not in ALGORITHMS:
            raise InvalidTokenError("Token-Header ungültig")

        key = await self._keys.get_key(kid)
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=ALGORITHMS,
                audience=audience or self._audience,
                issuer=self._issuer,
                leeway=self._leeway_s,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError(str(exc)) from exc
        return claims


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    raw_roles = claims.get("realm_access", {}).get("roles", [])
    known = {r.value for r in Role}
    roles = frozenset(Role(r) for r in raw_roles if isinstance(r, str) and r in known)
    username = str(claims.get("preferred_username") or claims["sub"])
    return Principal(
        subject=str(claims["sub"]),
        username=username,
        name=str(claims.get("name") or username),
        roles=roles,
    )
