# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import Settings
from app.events.mqtt import Bridge
from tests.auth_helpers import ISSUER, TestIdp
from tests.integration.api_helpers import create_linie, create_material, if_match, ok, problem
from tests.integration.conftest import as_role, unique

AUFTRAEGE = "/api/v1/auftraege"


async def _material_mit_rezeptur(
    api: AsyncClient, idp: TestIdp, quelle: str | None = None
) -> dict[str, Any]:
    """Schritt 1 mit Pflicht-Quittierung und Sollparameter, Schritt 2 optional."""
    material = await create_material(api, idp)
    planer = as_role(idp, "planer")
    created = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": material["id"], "bezeichnung": "Standard"},
        headers=planer,
    )
    rezeptur = ok(created, 201)
    filled = await api.put(
        f"/api/v1/rezepturen/{rezeptur['id']}/inhalt",
        json={
            "schritte": [
                {
                    "bezeichnung": "Einwiegen",
                    "quittierpflicht": True,
                    "sollparameter": [
                        {
                            "name": "Gewicht",
                            "sollwert": "50",
                            "einheit": "kg",
                            "toleranz_min": "49.5",
                            "toleranz_max": "50.5",
                            **({"quelle": quelle} if quelle else {}),
                        }
                    ],
                },
                {"bezeichnung": "Mischen"},
            ],
            "stueckliste": [{"material_id": material["id"], "rolle": "erzeugnis", "menge": "50"}],
        },
        headers={**planer, **if_match(created)},
    )
    ok(filled)
    ok(
        await api.post(
            f"/api/v1/rezepturen/{rezeptur['id']}/freigeben",
            headers={**as_role(idp, "qualitaet"), **if_match(filled)},
        )
    )
    return material


async def _freigegebener_auftrag(
    api: AsyncClient,
    idp: TestIdp,
    material: dict[str, Any],
    linie: dict[str, Any] | None,
) -> dict[str, Any]:
    erp_nr = unique("A")
    zeile: dict[str, Any] = {
        "erp_nr": erp_nr,
        "material": material["nummer"],
        "menge": "500",
        "einheit": "kg",
    }
    if linie:
        zeile["linie"] = linie["uns_pfad"]
    ok(
        await api.post(
            f"{AUFTRAEGE}/import", json={"zeilen": [zeile]}, headers=as_role(idp, "planer")
        )
    )
    page = ok(await api.get(AUFTRAEGE, params={"suche": erp_nr}, headers=as_role(idp, "planer")))
    auftrag = page["items"][0]
    return ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/freigeben",
            headers={**as_role(idp, "planer"), "If-Match": f'"{auftrag["version"]}"'},
        )
    )


@pytest.fixture
async def setup(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    material = await _material_mit_rezeptur(api, idp)
    linie = await create_linie(api, idp)
    auftrag = await _freigegebener_auftrag(api, idp, material, linie)
    return {"material": material, "linie": linie, "auftrag": auftrag}


def _werker(idp: TestIdp) -> dict[str, str]:
    return as_role(idp, "werker", "max.muster")


def _v(state: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'"{state["auftrag"]["version"]}"'}


async def _grund(api: AsyncClient, idp: TestIdp, code: str) -> dict[str, Any]:
    gruende = (await api.get("/api/v1/stillstandsgruende", headers=_werker(idp))).json()
    grund: dict[str, Any] = next(g for g in gruende if g["code"] == code)
    return grund


async def _starten(api: AsyncClient, idp: TestIdp, auftrag: dict[str, Any]) -> dict[str, Any]:
    return ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={},
            headers={**_werker(idp), "If-Match": f'"{auftrag["version"]}"'},
        )
    )


async def test_full_shift_at_the_terminal(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}"
    werker = _werker(idp)

    liste = ok_list(
        await api.get(f"/api/v1/terminal/linien/{setup['linie']['id']}/auftraege", headers=werker)
    )
    # Die Testdatenbank ist geteilt: freigegebene Aufträge ohne Linie aus anderen Tests
    # erscheinen hier ebenfalls – geprüft wird nur der eigene.
    assert setup["auftrag"]["id"] in [a["id"] for a in liste]

    state = await _starten(api, idp, setup["auftrag"])
    assert (state["auftrag"]["status"], state["istmenge"]) == ("laufend", "0")
    assert state["start"] is not None
    assert state["offene_pflichtschritte"] == [1]
    assert state["schritte"][0]["sollparameter"][0]["toleranz_max"] == "50.5"

    state = ok(
        await api.post(
            f"{url}/schritte/1/quittieren",
            json={"istwerte": {"Gewicht": "50.2"}},
            headers=werker,
        )
    )
    quittung = state["schritte"][0]["quittung"]
    assert (quittung["benutzer"], quittung["abweichung"]) == ("max.muster", False)
    assert state["offene_pflichtschritte"] == []

    state = ok(
        await api.post(
            f"{url}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "250", "ausschuss": "2.5"},
            headers=werker,
        )
    )
    assert (state["istmenge"], state["ausschuss"]) == ("250", "2.5")

    grund = await _grund(api, idp, "MATERIAL")
    state = ok(
        await api.post(
            f"{url}/unterbrechen",
            json={"grund_id": grund["id"], "kommentar": "Paprika fehlt"},
            headers={**werker, **_v(state)},
        )
    )
    assert state["auftrag"]["status"] == "unterbrochen"
    [stillstand] = state["stillstaende"]
    assert (stillstand["grund_code"], stillstand["ende"]) == ("MATERIAL", None)

    state = ok(await api.post(f"{url}/fortsetzen", headers={**werker, **_v(state)}))
    assert state["auftrag"]["status"] == "laufend"
    assert state["stillstaende"][0]["ende"] is not None

    state = ok(await api.post(f"{url}/beenden", headers={**werker, **_v(state)}))
    assert state["auftrag"]["status"] == "beendet"
    assert state["ende"] is not None

    # Beendete Aufträge verschwinden vom Terminal.
    liste = ok_list(
        await api.get(f"/api/v1/terminal/linien/{setup['linie']['id']}/auftraege", headers=werker)
    )
    assert setup["auftrag"]["id"] not in [a["id"] for a in liste]


async def test_finish_blocked_by_open_mandatory_step(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    state = await _starten(api, idp, setup["auftrag"])

    response = await api.post(
        f"{AUFTRAEGE}/{setup['auftrag']['id']}/beenden", headers={**_werker(idp), **_v(state)}
    )

    body = problem(response, 409)
    assert body["title"] == "Pflichtschritte offen"
    assert body["errors"][0]["feld"] == "schritte.1"


async def test_deviation_requires_comment(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    await _starten(api, idp, setup["auftrag"])
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}/schritte/1/quittieren"

    body = problem(
        await api.post(url, json={"istwerte": {"Gewicht": "51"}}, headers=_werker(idp)), 422
    )
    assert body["errors"][0]["feld"] == "kommentar"

    state = ok(
        await api.post(
            url,
            json={"istwerte": {"Gewicht": "51"}, "kommentar": "Waage nachjustiert, QS informiert"},
            headers=_werker(idp),
        )
    )
    assert state["schritte"][0]["quittung"]["abweichung"] is True

    problem(await api.post(url, json={"istwerte": {"Gewicht": "50"}}, headers=_werker(idp)), 409)


async def test_missing_actual_value_422(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    await _starten(api, idp, setup["auftrag"])

    response = await api.post(
        f"{AUFTRAEGE}/{setup['auftrag']['id']}/schritte/1/quittieren",
        json={"istwerte": {}},
        headers=_werker(idp),
    )

    assert "Istwert fehlt: Gewicht" in problem(response, 422)["detail"]


async def test_booking_is_idempotent(api: AsyncClient, idp: TestIdp, setup: dict[str, Any]) -> None:
    await _starten(api, idp, setup["auftrag"])
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}/buchungen"
    buchung = {"id": str(uuid.uuid4()), "menge": "10"}

    ok(await api.post(url, json=buchung, headers=_werker(idp)))
    state = ok(await api.post(url, json=buchung, headers=_werker(idp)))

    assert state["istmenge"] == "10"
    assert len(state["buchungen"]) == 1
    problem(await api.post(url, json={**buchung, "menge": "11"}, headers=_werker(idp)), 409)


async def test_corrections_need_comment_and_cannot_go_negative(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    await _starten(api, idp, setup["auftrag"])
    url = f"{AUFTRAEGE}/{setup['auftrag']['id']}/buchungen"
    ok(await api.post(url, json={"id": str(uuid.uuid4()), "menge": "5"}, headers=_werker(idp)))

    def neu(**werte: str) -> dict[str, str]:
        return {"id": str(uuid.uuid4()), **werte}

    problem(await api.post(url, json=neu(menge="-1"), headers=_werker(idp)), 422)
    problem(
        await api.post(url, json=neu(menge="-6", kommentar="Fehlbuchung"), headers=_werker(idp)),
        422,
    )
    state = ok(
        await api.post(url, json=neu(menge="-2", kommentar="Fehlbuchung"), headers=_werker(idp))
    )
    assert state["istmenge"] == "3"


async def test_only_one_active_order_per_line(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    zweiter = await _freigegebener_auftrag(api, idp, setup["material"], setup["linie"])
    await _starten(api, idp, setup["auftrag"])

    response = await api.post(
        f"{AUFTRAEGE}/{zweiter['id']}/starten",
        json={},
        headers={**_werker(idp), "If-Match": f'"{zweiter["version"]}"'},
    )

    assert setup["auftrag"]["erp_nr"] in problem(response, 409)["detail"]


async def test_order_without_line_is_assigned_on_start(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any]
) -> None:
    ohne_linie = await _freigegebener_auftrag(api, idp, setup["material"], None)
    andere_linie = await create_linie(api, idp)
    url = f"{AUFTRAEGE}/{ohne_linie['id']}/starten"
    headers = {**_werker(idp), "If-Match": f'"{ohne_linie["version"]}"'}

    liste = ok_list(
        await api.get(
            f"/api/v1/terminal/linien/{andere_linie['id']}/auftraege", headers=_werker(idp)
        )
    )
    assert ohne_linie["id"] in [a["id"] for a in liste]

    problem(await api.post(url, json={}, headers=headers), 422)
    state = ok(await api.post(url, json={"equipment_id": andere_linie["id"]}, headers=headers))
    assert state["auftrag"]["linie"] == andere_linie["uns_pfad"]


async def test_roles(api: AsyncClient, idp: TestIdp, setup: dict[str, Any]) -> None:
    auftrag = setup["auftrag"]
    planer_start = await api.post(
        f"{AUFTRAEGE}/{auftrag['id']}/starten",
        json={},
        headers={**as_role(idp, "planer"), "If-Match": f'"{auftrag["version"]}"'},
    )
    problem(planer_start, 403)

    # Lesen dürfen alle Rollen mit LESEN – auch die Planung.
    ok(await api.get(f"{AUFTRAEGE}/{auftrag['id']}/ausfuehrung", headers=as_role(idp, "planer")))


async def test_downtime_reasons(api: AsyncClient, idp: TestIdp) -> None:
    url = "/api/v1/stillstandsgruende"
    codes = {g["code"]: g for g in ok_list(await api.get(url, headers=_werker(idp)))}
    assert {"MATERIAL", "RUESTEN", "STOERUNG", "PAUSE"} <= set(codes)
    assert codes["PAUSE"]["geplant"] is True
    assert codes["STOERUNG"]["geplant"] is False

    code = unique("TEST").upper().replace("-", "_")
    payload = {"code": code, "bezeichnung": "Testgrund"}
    problem(await api.post(url, json=payload, headers=_werker(idp)), 403)
    ok(await api.post(url, json=payload, headers=as_role(idp, "planer")), 201)
    problem(await api.post(url, json=payload, headers=as_role(idp, "planer")), 409)


def ok_list(response: Any) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body


async def test_value_taken_from_scale_is_verified_and_recorded(
    api: AsyncClient, idp: TestIdp, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    linie = await create_linie(api, idp)
    waage = ok(
        await api.post(
            "/api/v1/equipment",
            json={
                "typ": "maschine",
                "kennung": "waage1",
                "bezeichnung": "Waage 1",
                "parent_id": linie["id"],
            },
            headers=as_role(idp, "planer"),
        ),
        201,
    )
    quelle = f"{waage['uns_pfad']}/gewicht"
    material = await _material_mit_rezeptur(api, idp, quelle=quelle)
    auftrag = await _freigegebener_auftrag(api, idp, material, linie)
    stand = await _starten(api, idp, auftrag)
    assert stand["schritte"][0]["sollparameter"][0]["quelle"] == quelle

    settings = Settings(
        database_url=SecretStr("postgresql+asyncpg://unbenutzt@localhost/x"),
        oidc_issuer=ISSUER,
        mqtt_uns_root=waage["uns_pfad"].split("/")[0],
    )
    bridge = Bridge(sessionmaker, settings)

    async def messwert(wert: float, qualitaet: str) -> None:
        payload = {
            "wert": wert,
            "einheit": "kg",
            "qualitaet": qualitaet,
            "ts": datetime.now(UTC).isoformat(),
        }
        await bridge.verarbeiten(quelle, json.dumps(payload).encode())
        await bridge.schreiben()

    url = f"{AUFTRAEGE}/{auftrag['id']}/schritte/1/quittieren"

    def quittung(wert: str) -> dict[str, Any]:
        return {"istwerte": {"Gewicht": wert}, "uebernommen": ["Gewicht"]}

    await messwert(50.02, "uncertain")
    instabil = problem(await api.post(url, json=quittung("50.02"), headers=_werker(idp)), 422)
    assert "nicht stabil" in instabil["detail"]

    await messwert(50.02, "good")
    abgetippt = problem(await api.post(url, json=quittung("50.2"), headers=_werker(idp)), 422)
    assert abgetippt["errors"][0]["feld"] == "uebernommen"

    live = ok(await api.get("/api/v1/tags/aktuell", params={"pfad": quelle}, headers=_werker(idp)))
    assert (live["wert"], live["qualitaet"], live["einheit"]) == (50.02, "good", "kg")

    fertig = ok(await api.post(url, json=quittung("50.02"), headers=_werker(idp)))
    q = fertig["schritte"][0]["quittung"]
    assert q["istwerte"] == {"Gewicht": "50.02"}
    assert q["herkunft"]["Gewicht"]["quelle"] == quelle

    problem(
        await api.get("/api/v1/tags/aktuell", params={"pfad": f"{quelle}x"}, headers=_werker(idp)),
        404,
    )


async def test_cancelling_an_interrupted_order_frees_the_line(
    api: AsyncClient, idp: TestIdp, setup: dict[str, Any], owner_engine: AsyncEngine
) -> None:
    state = await _starten(api, idp, setup["auftrag"])
    auftrag_id = state["auftrag"]["id"]
    grund = {"grund_id": (await _grund(api, idp, "STOERUNG"))["id"]}
    state = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag_id}/unterbrechen",
            json=grund,
            headers={**_werker(idp), **_v(state)},
        )
    )
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag_id}/abbrechen",
            headers={**as_role(idp, "planer"), **_v(state)},
        )
    )

    state = ok(await api.get(f"{AUFTRAEGE}/{auftrag_id}/ausfuehrung", headers=_werker(idp)))
    assert state["auftrag"]["status"] == "abgebrochen"
    assert state["ende"] is not None
    assert [s["ende"] for s in state["stillstaende"]] == [state["ende"]]
    async with owner_engine.connect() as conn:
        arten = await conn.scalars(
            text("SELECT art FROM erp_rueckmeldung WHERE job_order_id = :id"), {"id": auftrag_id}
        )
        assert "abschluss" not in list(arten)  # kein Endabschluss im ERP

    # Die Linie ist frei: der nächste Auftrag läuft und lässt sich unterbrechen.
    naechster = await _freigegebener_auftrag(api, idp, setup["material"], setup["linie"])
    state = await _starten(api, idp, naechster)
    state = ok(
        await api.post(
            f"{AUFTRAEGE}/{naechster['id']}/unterbrechen",
            json=grund,
            headers={**_werker(idp), **_v(state)},
        )
    )
    assert state["auftrag"]["status"] == "unterbrochen"
