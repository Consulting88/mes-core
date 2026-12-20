# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signaturpflicht: ein Plugin verlangt eine Signatur (428), der Core prüft sie."""

import asyncio
import itertools
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from typing import Annotated, Any
from urllib.parse import quote

import pytest
from fastapi import APIRouter, Form, UploadFile
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.deps import get_sessionmaker
from app.api.security import get_token_verifier
from app.config import Settings
from app.db.session import create_sessionmaker
from app.main import create_app
from app.plugins.api import (
    Plugin,
    SchreibKontext,
    Signatur,
    SignaturErforderlich,
    aktuelle_signatur,
)
from tests.auth_helpers import ISSUER, TestIdp, verifier_for
from tests.integration.api_helpers import create_material, if_match, ok, problem
from tests.integration.conftest import IntegrationDatabase, as_role, unique

PFAD = "tests.integration.test_api_signatur:MaterialSignatur"
MATERIALIEN = "/api/v1/materialien"
HOCHLADEN = "/api/v1/plugins/material-signatur/hochladen"
CLIENT_ID = "mes-frontend"

_sekunden = itertools.count(1)
"""Je Anmeldung eine eigene Sekunde, ohne im Test zu warten."""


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

    def register_routes(self, router: APIRouter) -> None:
        @router.post("/hochladen")
        async def hochladen(datei: UploadFile, notiz: Annotated[str, Form()]) -> dict[str, str]:
            if aktuelle_signatur() is None:
                raise SignaturErforderlich("Anlage", "Dateien werden unterschrieben.")
            return {"inhalt": (await datei.read()).decode(), "notiz": notiz}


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


def anmeldezeit() -> int:
    return int(time.time()) + next(_sekunden)


def _signatur(
    idp: TestIdp,
    username: str,
    gefordert: dict[str, Any],
    *,
    auth_time: int | None = None,
    rolle: str = "qualitaet",
    **id_claims: Any,
) -> dict[str, str]:
    """Header einer Signatur: neue Anmeldung zur Anforderung aus der 428-Antwort."""
    anforderung = gefordert["signatur"]
    auth_time = anmeldezeit() if auth_time is None else auth_time
    person: dict[str, Any] = {
        "username": username,
        "sub": f"sub-{username}",
        "auth_time": auth_time,
    }
    ausweis = {"aud": CLIENT_ID, "nonce": anforderung["anforderung"], "acr": "1", **id_claims}
    return {
        "X-MES-Signatur": idp.token(roles=[rolle], azp=CLIENT_ID, **person),
        "X-MES-Signatur-Nachweis": idp.token(roles=[], **{**person, **ausweis}),
        "X-MES-Signatur-Anforderung": anforderung["anforderung"],
        "X-MES-Signatur-Bedeutung": quote(anforderung["bedeutung"]),
        "X-MES-Signatur-Kommentar": quote("Geprüft – passt"),
    }


def _material() -> dict[str, Any]:
    return {"nummer": unique("SIG"), "bezeichnung": "Signiert", "einheit": "kg"}


async def test_plugin_requires_and_receives_a_fresh_signature(
    client: AsyncClient, idp: TestIdp
) -> None:
    planer = as_role(idp, "planer", "paula.planer")
    material = _material()

    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    anforderung = uuid.UUID(gefordert["signatur"].pop("anforderung"))
    assert gefordert["signatur"] == {
        "bedeutung": "Anlage",
        "hinweis": "Neue Materialien werden unterschrieben.",
        "plugin": "material-signatur",
    }
    gefordert["signatur"]["anforderung"] = str(anforderung)

    # Anmeldung zu alt, falsches oder fremdes Token, fehlende Angaben: abgelehnt.
    gut = _signatur(idp, "quinn.qs", gefordert)
    alt = _signatur(idp, "quinn.qs", gefordert, auth_time=int(time.time()) - 300)
    fremd = _signatur(idp, "willi.werker", gefordert)["X-MES-Signatur-Nachweis"]
    for kopf, grund in (
        (alt, "älter als 60 s"),
        ({**gut, "X-MES-Signatur": "kaputt"}, "nicht lesbar"),
        ({**gut, "X-MES-Signatur-Bedeutung": ""}, "Bedeutung fehlt"),
        ({**gut, "X-MES-Signatur-Anforderung": ""}, "Anforderung fehlt"),
        ({**gut, "X-MES-Signatur-Nachweis": ""}, "Nachweis fehlt"),
        ({**gut, "X-MES-Signatur-Nachweis": fremd}, "gehören nicht zusammen"),
        ({**gut, "X-MES-Signatur-Nachweis": gut["X-MES-Signatur"]}, "Audience"),
    ):
        body = problem(
            await client.post(MATERIALIEN, json=material, headers={**planer, **kopf}), 403
        )
        assert grund in body["detail"], body

    # Zweite Person unterschreibt (Vier-Augen) – das Plugin sieht Unterzeichner und Kommentar.
    # Die Fehlversuche haben die Anforderung nicht verbraucht.
    ok(await client.post(MATERIALIEN, json=material, headers={**planer, **gut}), 201)
    signatur = MaterialSignatur.letzte
    assert signatur is not None
    assert signatur.unterzeichner.username == "quinn.qs"
    assert signatur.kommentar == "Geprüft – passt"
    assert signatur.anforderung_id == anforderung


async def test_login_of_the_running_session_is_no_signature(
    client: AsyncClient, idp: TestIdp
) -> None:
    """Gerade erst normal angemeldet: Das ersetzt die Passworteingabe zur Unterschrift nicht."""
    jetzt = int(time.time())
    person: dict[str, Any] = {"username": "paula.planer", "sub": "sub-paula.planer"}
    sitzung = idp.token(roles=["planer"], azp=CLIENT_ID, auth_time=jetzt, **person)
    planer = {"Authorization": f"Bearer {sitzung}"}
    material = _material()
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)

    def still(**claims: Any) -> dict[str, str]:
        """Anmeldung über die laufende Sitzung, ohne ``prompt=login``."""
        return _signatur(idp, "paula.planer", gefordert, auth_time=jetzt, rolle="planer", **claims)

    nur_sitzungstoken = {"X-MES-Signatur": sitzung, "X-MES-Signatur-Bedeutung": "Anlage"}
    for kopf, grund in (
        (nur_sitzungstoken, "Nachweis fehlt"),
        (still(nonce=None), "gehört nicht"),
        (still(nonce="normale-anmeldung"), "gehört nicht"),
        (still(acr="0"), "kein Passwort"),
        (still(acr=None), "liegt vor"),  # auch wenn der Identity Provider kein acr liefert
    ):
        body = problem(
            await client.post(MATERIALIEN, json=material, headers={**planer, **kopf}), 403
        )
        assert grund in body["detail"], body

    # Mit neuer Anmeldung darf dieselbe Person unterschreiben (das Plugin verbietet es nicht).
    neu = _signatur(idp, "paula.planer", gefordert, rolle="planer")
    ok(await client.post(MATERIALIEN, json=material, headers={**planer, **neu}), 201)


async def test_one_login_signs_only_once(client: AsyncClient, idp: TestIdp) -> None:
    planer = as_role(idp, "planer", "paula.planer")
    material, zweites = _material(), _material()
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    auth_time = anmeldezeit()
    erste = _signatur(idp, "quinn.qs", gefordert, auth_time=auth_time)
    ok(await client.post(MATERIALIEN, json=material, headers={**planer, **erste}), 201)

    nochmal = await client.post(MATERIALIEN, json=material, headers={**planer, **erste})
    assert "verbraucht" in problem(nochmal, 403)["detail"]

    # Neue Anforderung, alte Anmeldung – auch mit still geholtem, sonst passendem ID-Token.
    weitere = problem(await client.post(MATERIALIEN, json=zweites, headers=planer), 428)
    umgehaengt = {**erste, "X-MES-Signatur-Anforderung": weitere["signatur"]["anforderung"]}
    still = _signatur(idp, "quinn.qs", weitere, auth_time=auth_time)
    for kopf, grund in ((umgehaengt, "gehört nicht"), (still, "schon für eine andere")):
        antwort = await client.post(MATERIALIEN, json=zweites, headers={**planer, **kopf})
        assert grund in problem(antwort, 403)["detail"]


async def test_signature_is_bound_to_request_meaning_and_user(
    client: AsyncClient, idp: TestIdp
) -> None:
    planer = as_role(idp, "planer", "paula.planer")
    material = _material()
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    kopf = {**planer, **_signatur(idp, "quinn.qs", gefordert)}

    anderer_inhalt = {**material, "bezeichnung": "Etwas anderes"}
    andere_bedeutung = {**kopf, "X-MES-Signatur-Bedeutung": "Freigabe"}
    anderer_benutzer = {**kopf, **as_role(idp, "planer", "peter.planer")}
    for antwort, grund in (
        (await client.post(MATERIALIEN, json=anderer_inhalt, headers=kopf), "andere Anfrage"),
        (await client.post(f"{MATERIALIEN}?x=1", json=material, headers=kopf), "andere Anfrage"),
        (
            await client.post(MATERIALIEN, json=material, headers={**kopf, "If-Match": '"2"'}),
            "andere Anfrage",
        ),
        (await client.post("/api/v1/equipment", json=material, headers=kopf), "andere Anfrage"),
        (
            await client.post(MATERIALIEN, json=material, headers=andere_bedeutung),
            "Bedeutung „Anlage“",
        ),
        (
            await client.post(MATERIALIEN, json=material, headers=anderer_benutzer),
            "anderen Benutzer",
        ),
    ):
        assert grund in problem(antwort, 403)["detail"]
    ok(await client.post(MATERIALIEN, json=material, headers=kopf), 201)


async def test_only_one_of_several_parallel_attempts_wins(
    client: AsyncClient, idp: TestIdp
) -> None:
    """In einer Plugin-Route ohne eigene Sperre: Nur das Einlösen trennt die Versuche."""
    anfrage: dict[str, Any] = {"files": {"datei": b"abc"}, "data": {"notiz": "x"}}
    gefordert = problem(await client.post(HOCHLADEN, **anfrage), 428)
    kopf = _signatur(idp, "quinn.qs", gefordert)
    antworten = await asyncio.gather(
        *(client.post(HOCHLADEN, headers=kopf, **anfrage) for _ in range(6))
    )
    assert Counter(a.status_code for a in antworten) == {200: 1, 403: 5}


async def test_form_uploads_are_bound_to_their_content(client: AsyncClient, idp: TestIdp) -> None:
    def senden(datei: bytes, notiz: str, trenner: str, kopf: dict[str, str]) -> Any:
        # Browser wählen den Trenner bei jedem Senden neu.
        inhalt = {"Content-Type": f"multipart/form-data; boundary={trenner}"}
        return client.post(
            HOCHLADEN, files={"datei": datei}, data={"notiz": notiz}, headers={**kopf, **inhalt}
        )

    gefordert = problem(await senden(b"abc", "n", "trenner-1", {}), 428)
    kopf = _signatur(idp, "quinn.qs", gefordert)
    for datei, notiz in ((b"abd", "n"), (b"abc", "m")):
        antwort = problem(await senden(datei, notiz, "trenner-2", kopf), 403)
        assert "andere Anfrage" in antwort["detail"]
    assert ok(await senden(b"abc", "n", "trenner-3", kopf)) == {"inhalt": "abc", "notiz": "n"}


async def test_expired_request_is_asked_for_again(
    client: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine
) -> None:
    planer = as_role(idp, "planer", "paula.planer")
    material = _material()
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE signatur_anforderung SET ausgestellt_am = now() - interval '16 minutes' "
                "WHERE id = :id"
            ),
            {"id": gefordert["signatur"]["anforderung"]},
        )
    kopf = {**planer, **_signatur(idp, "quinn.qs", gefordert)}
    neu = problem(await client.post(MATERIALIEN, json=material, headers=kopf), 428)
    assert neu["signatur"]["anforderung"] != gefordert["signatur"]["anforderung"]
    kopf = {**planer, **_signatur(idp, "quinn.qs", neu)}
    ok(await client.post(MATERIALIEN, json=material, headers=kopf), 201)


async def test_failed_change_can_be_tried_again_with_a_new_signature(
    client: AsyncClient, api: AsyncClient, idp: TestIdp
) -> None:
    planer = as_role(idp, "planer", "paula.planer")
    material = _material()
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    kopf = {**planer, **_signatur(idp, "quinn.qs", gefordert)}
    # Während der Unterschrift legt jemand dieselbe Nummer an.
    ok(await api.post(MATERIALIEN, json=material, headers=planer), 201)
    assert (
        "existiert bereits"
        in problem(await client.post(MATERIALIEN, json=material, headers=kopf), 409)["detail"]
    )
    # Die Unterschrift ist verbraucht; korrigiert und neu unterschrieben geht es.
    problem(await client.post(MATERIALIEN, json=material, headers=kopf), 403)
    material["nummer"] = unique("SIG")
    gefordert = problem(await client.post(MATERIALIEN, json=material, headers=planer), 428)
    kopf = {**planer, **_signatur(idp, "quinn.qs", gefordert)}
    ok(await client.post(MATERIALIEN, json=material, headers=kopf), 201)


async def test_old_requests_are_cleaned_up_and_cannot_be_rewritten(
    client: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    planer = as_role(idp, "planer", "paula.planer")

    async def ausgeben() -> str:
        body = problem(await client.post(MATERIALIEN, json=_material(), headers=planer), 428)
        return str(body["signatur"]["anforderung"])

    alt, jung = await ausgeben(), await ausgeben()
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE signatur_anforderung SET ausgestellt_am = now() - interval '25 hours' "
                "WHERE id = :id"
            ),
            {"id": alt},
        )
    neu = await ausgeben()
    async with app_engine.connect() as conn:
        da = set((await conn.scalars(text("SELECT id::text FROM signatur_anforderung"))).all())
    assert alt not in da
    assert {jung, neu} <= da

    # Zurückdatieren oder umwidmen darf die Anwendung nicht, nur einlösen.
    async with app_engine.begin() as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("UPDATE signatur_anforderung SET anfrage_hash = 'x'"))


async def test_without_plugin_the_signature_header_is_ignored(
    api: AsyncClient, idp: TestIdp
) -> None:
    # Ohne Plugin wird nichts verlangt; eine Signatur zu einer unbekannten Anforderung stört nicht.
    unbekannt = {"signatur": {"bedeutung": "Anlage", "anforderung": str(uuid.uuid4())}}
    ok(
        await api.post(
            MATERIALIEN,
            json=_material(),
            headers={**as_role(idp, "planer"), **_signatur(idp, "quinn.qs", unbekannt)},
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
    werker = _signatur(idp, "willi.werker", gefordert, rolle="werker")
    abgelehnt = problem(await freigabe_client.post(url, headers={**qs, **werker}), 422)
    assert "darf keine Rezepturen freigeben" in abgelehnt["detail"]

    gefordert = problem(await freigabe_client.post(url, headers=qs), 428)
    qualitaet = _signatur(idp, "quinn.qs", gefordert)
    freigegeben = ok(await freigabe_client.post(url, headers={**qs, **qualitaet}))
    assert freigegeben["status"] == "freigegeben"
