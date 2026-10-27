# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from typing import Any

import httpx
import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from app.api.security import require
from app.auth.oidc import InvalidTokenError, JwksCache, TokenVerifier, principal_from_claims
from app.domain.enums import Role
from app.domain.permissions import Permission
from tests.auth_helpers import AUDIENCE, ISSUER, TestIdp, verifier_for

PROTECTED = "/test/stammdaten"


@pytest.fixture(autouse=True)
def _protected_route(app: FastAPI) -> None:
    @app.get(PROTECTED, dependencies=[Depends(require(Permission.STAMMDATEN_PFLEGEN))])
    async def protected() -> dict[str, str]:
        return {"ok": "ja"}


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class TestEndpointProtection:
    async def test_without_token_401_problem_json(self, client: AsyncClient) -> None:
        response = await client.get(PROTECTED)

        assert response.status_code == 401
        assert response.headers["content-type"] == "application/problem+json"
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json()["title"] == "Nicht angemeldet"

    async def test_permitted_role_200(self, client: AsyncClient, idp: TestIdp) -> None:
        response = await client.get(PROTECTED, headers=_bearer(idp.token(roles=["planer"])))

        assert response.status_code == 200

    async def test_missing_permission_403(self, client: AsyncClient, idp: TestIdp) -> None:
        response = await client.get(PROTECTED, headers=_bearer(idp.token(roles=["werker"])))

        assert response.status_code == 403
        assert response.json()["title"] == "Keine Berechtigung"
        assert "stammdaten.pflegen" in response.json()["detail"]

    @pytest.mark.parametrize(
        "claims",
        [
            {"exp": int(time.time()) - 60},
            {"aud": "anderer-client"},
            {"iss": "http://boese.test/realms/mes"},
            {"sub": None},
        ],
        ids=["abgelaufen", "falsche-audience", "falscher-aussteller", "ohne-subject"],
    )
    async def test_invalid_claims_401(
        self, client: AsyncClient, idp: TestIdp, claims: dict[str, Any]
    ) -> None:
        response = await client.get(
            PROTECTED, headers=_bearer(idp.token(roles=["admin"], **claims))
        )

        assert response.status_code == 401

    async def test_foreign_signature_401(self, client: AsyncClient) -> None:
        forger = TestIdp()  # gleiche Key-ID, anderer Schlüssel

        response = await client.get(PROTECTED, headers=_bearer(forger.token(roles=["admin"])))

        assert response.status_code == 401

    async def test_garbage_token_401(self, client: AsyncClient) -> None:
        response = await client.get(PROTECTED, headers=_bearer("kein.jwt"))

        assert response.status_code == 401

    async def test_health_stays_public(self, client: AsyncClient) -> None:
        assert (await client.get("/health/live")).status_code == 200


class TestClaims:
    def test_unknown_roles_are_ignored(self) -> None:
        principal = principal_from_claims(
            {
                "sub": "s",
                "preferred_username": "bernd",
                "realm_access": {"roles": ["planer", "offline_access", "default-roles-mes"]},
            }
        )

        assert principal.roles == frozenset({Role.PLANER})
        assert principal.name == "bernd"

    def test_missing_realm_access_means_no_roles(self) -> None:
        assert principal_from_claims({"sub": "s"}).roles == frozenset()


async def test_rs256_only(idp: TestIdp) -> None:
    import jwt

    token = jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": "s", "iat": 1, "exp": 2**40},
        "geheim-geheim-geheim-geheim-geheim!",
        algorithm="HS256",
        headers={"kid": idp.kid},
    )
    with pytest.raises(InvalidTokenError):
        await verifier_for(idp).verify(token)


class TestJwksCache:
    @staticmethod
    def _cache(jwks: list[dict[str, object]], calls: list[str], clock: list[float]) -> JwksCache:
        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(str(request.url))
            return httpx.Response(200, json={"keys": jwks})

        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return JwksCache(
            "http://idp.test/certs",
            http,
            ttl_s=600,
            min_refresh_interval_s=10,
            clock=lambda: clock[0],
        )

    async def test_keys_are_cached(self, idp: TestIdp) -> None:
        calls: list[str] = []
        cache = self._cache([idp.jwk()], calls, [0.0])

        await cache.get_key(idp.kid)
        await cache.get_key(idp.kid)

        assert len(calls) == 1

    async def test_key_rotation_triggers_reload(self) -> None:
        old, new = TestIdp(kid="alt"), TestIdp(kid="neu")
        keys: list[dict[str, object]] = [old.jwk()]
        calls: list[str] = []
        clock = [0.0]
        cache = self._cache(keys, calls, clock)
        await cache.get_key("alt")

        keys[:] = [new.jwk()]  # Keycloak rotiert
        clock[0] = 60.0
        verifier = TokenVerifier(cache, issuer=ISSUER, audience=AUDIENCE)
        principal = await verifier.verify(new.token(roles=["werker"]))

        assert principal.roles == frozenset({Role.WERKER})
        assert len(calls) == 2

    async def test_unknown_kid_reload_is_rate_limited(self, idp: TestIdp) -> None:
        calls: list[str] = []
        cache = self._cache([idp.jwk()], calls, [0.0])
        await cache.get_key(idp.kid)

        for _ in range(5):
            with pytest.raises(InvalidTokenError):
                await cache.get_key("erfunden")

        assert len(calls) == 1

    async def test_cache_expires_after_ttl(self, idp: TestIdp) -> None:
        calls: list[str] = []
        clock = [0.0]
        cache = self._cache([idp.jwk()], calls, clock)
        await cache.get_key(idp.kid)

        clock[0] = 601.0
        await cache.get_key(idp.kid)

        assert len(calls) == 2

    async def test_unreachable_idp_without_keys_raises(self) -> None:
        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(503)

        cache = JwksCache(
            "http://idp.test/certs", httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        with pytest.raises(InvalidTokenError, match="nicht verfügbar"):
            await cache.get_key("key-1")
