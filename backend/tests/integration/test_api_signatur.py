# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signaturpflicht: ein Plugin verlangt eine Signatur (428), der Core prüft sie."""

import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import get_sessionmaker
from app.api.security import get_token_verifier
from app.config import Settings
from app.db.session import create_sessionmaker
from app.main import create_app
from app.plugins.api import Plugin, SchreibKontext, Signatur, SignaturErforderlich
from tests.auth_helpers import ISSUER, TestIdp, verifier_for
from tests.integration.api_helpers import create_material, if_match, ok, problem
from tests.integration.conftest import IntegrationDatabase, as_role, unique

PFAD = "tests.integration.test_api_signatur:MaterialSignatur"


class MaterialSignatur(Plugin):
    """Neue Materialien brauchen die Signatur „Anlage“; merkt sich die letzte."""

    name = "material-signatur"
    letzte: Signatur | None = None

    async def before_write(self, ctx: SchreibKontext) -> None:
        if not any(e.typ == "material.angelegt" for e in ctx.events):
            return
        if ctx.signatur is None or ctx.signatur.bedeutung != "Anlage":
            raise SignaturErforderlich("Anlage", "Neue Materialien werden unterschrieben.")
        MaterialSignatur.letzte = ctx.signatur


async def _client_mit(
    pfad: str, migrated_db: IntegrationDatabase, app_engine: AsyncEngine, idp: TestIdp
) -> AsyncIterator[AsyncClient]:
    app = create_app(
        Settings(
            database_url=SecretStr(migrated_db.app_url),
            oidc_issuer=ISSUER,
            plugins=[pfad],
            plugins_entry_points=False,
            signatur_max_alter_s=60,
        )
    )
    sessionmaker = create_sessionmaker(app_engine)
    app.state.plugins.binden(sessionmaker)
    app.dependency_overrides[get_token_verifier] = lambda: verifier_for(idp)
    app.dependency_overrides[get_sessionmaker] = lambda: sessionmaker
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def client(
    migrated_db: IntegrationDatabase, app_engine: AsyncEngine, idp: TestIdp
) -> AsyncIterator[AsyncClient]:
    async for c in _client_mit(PFAD, migrated_db, app_engine, idp):
        yield c


@pytest.fixture
async def freigabe_client(
    migrated_db: IntegrationDatabase, app_engine: AsyncEngine, idp: TestIdp
) -> AsyncIterator[AsyncClient]:
    pfad = "app.plugins.beispiele.signatur_freigabe:erstellen"
    async for c in _client_mit(pfad, migrated_db, app_engine, idp):
        yield c


def _signatur(
    idp: TestIdp,
    username: str,
    *,
    alter_s: int = 5,
    bedeutung: str = "Anlage",
    rolle: str = "qualitaet",
) -> dict[str, str]:
    token = idp.token(
        roles=[rolle],
        username=username,
        sub=f"sub-{username}",
        auth_time=int(time.time()) - alter_s,
    )
    return {
        "X-MES-Signatur": token,
        "X-MES-Signatur-Bedeutung": quote(bedeutung),
        "X-MES-Signatur-Kommentar": quote("Geprüft – passt"),
    }


async def test_plugin_requires_and_receives_a_fresh_signature(
    client: AsyncClient, idp: TestIdp
) -> None:
    planer = as_role(idp, "planer", "paula.planer")

    def material() -> dict[str, Any]:
        return {"nummer": unique("SIG"), "bezeichnung": "Signiert", "einheit": "kg"}

    gefordert = problem(
        await client.post("/api/v1/materialien", json=material(), headers=planer), 428
    )
    assert gefordert["signatur"] == {
        "bedeutung": "Anlage",
        "hinweis": "Neue Materialien werden unterschrieben.",
        "plugin": "material-signatur",
    }

    # Anmeldung zu alt, falsches Token, fehlende Bedeutung: abgelehnt, nichts angelegt.
    for kopf, grund in (
        (_signatur(idp, "quinn.qs", alter_s=300), "älter als 60 s"),
        ({**_signatur(idp, "quinn.qs"), "X-MES-Signatur": "kaputt"}, "nicht lesbar"),
        ({**_signatur(idp, "quinn.qs"), "X-MES-Signatur-Bedeutung": ""}, "Bedeutung fehlt"),
    ):
        body = problem(
            await client.post("/api/v1/materialien", json=material(), headers={**planer, **kopf}),
            403,
        )
        assert grund in body["detail"], body

    # Signatur mit anderer Bedeutung: das Plugin fordert erneut.
    problem(
        await client.post(
            "/api/v1/materialien",
            json=material(),
            headers={**planer, **_signatur(idp, "quinn.qs", bedeutung="Freigabe")},
        ),
        428,
    )

    # Zweite Person unterschreibt (Vier-Augen) – das Plugin sieht Unterzeichner und Kommentar.
    ok(
        await client.post(
            "/api/v1/materialien", json=material(), headers={**planer, **_signatur(idp, "quinn.qs")}
        ),
        201,
    )
    signatur = MaterialSignatur.letzte
    assert signatur is not None
    assert signatur.unterzeichner.username == "quinn.qs"
    assert signatur.kommentar == "Geprüft – passt"
    assert 0 <= (signatur.zeitpunkt - signatur.angemeldet_um).total_seconds() < 60


async def test_without_plugin_the_signature_header_is_ignored(
    api: AsyncClient, idp: TestIdp
) -> None:
    # Ohne Plugin wird nichts verlangt; ein (gültiger) Header stört nicht.
    ok(
        await api.post(
            "/api/v1/materialien",
            json={"nummer": unique("SIG"), "bezeichnung": "Ohne", "einheit": "kg"},
            headers={**as_role(idp, "planer"), **_signatur(idp, "quinn.qs")},
        ),
        201,
    )


async def test_example_plugin_requires_a_signature_for_recipe_release(
    api: AsyncClient, freigabe_client: AsyncClient, idp: TestIdp
) -> None:
    material = await create_material(api, idp)
    planer = as_role(idp, "planer")
    angelegt = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": material["id"], "bezeichnung": "Signiert"},
        headers=planer,
    )
    rezeptur = ok(angelegt, 201)
    gefuellt = await api.put(
        f"/api/v1/rezepturen/{rezeptur['id']}/inhalt",
        json={
            "schritte": [{"bezeichnung": "Mischen"}],
            "stueckliste": [{"material_id": material["id"], "rolle": "erzeugnis", "menge": "1"}],
        },
        headers={**planer, **if_match(angelegt)},
    )
    ok(gefuellt)
    url = f"/api/v1/rezepturen/{rezeptur['id']}/freigeben"
    qs = {**as_role(idp, "qualitaet"), **if_match(gefuellt)}

    gefordert = problem(await freigabe_client.post(url, headers=qs), 428)
    assert gefordert["signatur"]["bedeutung"] == "Freigabe"
    werker = _signatur(idp, "willi.werker", bedeutung="Freigabe", rolle="werker")
    abgelehnt = problem(await freigabe_client.post(url, headers={**qs, **werker}), 422)
    assert "darf keine Rezepturen freigeben" in abgelehnt["detail"]

    qualitaet = _signatur(idp, "quinn.qs", bedeutung="Freigabe")
    freigegeben = ok(await freigabe_client.post(url, headers={**qs, **qualitaet}))
    assert freigegeben["status"] == "freigegeben"
