# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eigener Mini-Identity-Provider für Tests: RSA-Schlüssel, JWKS, signierte Tokens."""

import time
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.auth.oidc import InvalidTokenError, TokenVerifier

ISSUER = "http://idp.test/realms/mes"
AUDIENCE = "mes-backend"


@dataclass
class TestIdp:
    __test__ = False  # keine Testklasse für pytest

    kid: str = "key-1"
    private_key: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )

    def jwk(self) -> dict[str, Any]:
        jwk: dict[str, Any] = RSAAlgorithm.to_jwk(self.private_key.public_key(), as_dict=True)
        return {**jwk, "kid": self.kid, "alg": "RS256", "use": "sig"}

    def jwks(self) -> dict[str, Any]:
        return {"keys": [self.jwk()]}

    def token(
        self,
        *,
        roles: list[str] | None = None,
        username: str = "anna",
        sub: str = "sub-anna",
        **overrides: Any,
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": sub,
            "iat": now,
            "exp": now + 300,
            "preferred_username": username,
            "name": username.capitalize(),
            "realm_access": {"roles": roles if roles is not None else ["werker"]},
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.private_key, algorithm="RS256", headers={"kid": self.kid})


class StaticKeys:
    def __init__(self, *idps: TestIdp) -> None:
        self._keys = {idp.kid: jwt.PyJWK(idp.jwk()) for idp in idps}

    async def get_key(self, kid: str) -> jwt.PyJWK:
        try:
            return self._keys[kid]
        except KeyError:
            raise InvalidTokenError(kid) from None


def verifier_for(*idps: TestIdp) -> TokenVerifier:
    return TokenVerifier(StaticKeys(*idps), issuer=ISSUER, audience=AUDIENCE, leeway_s=0)
