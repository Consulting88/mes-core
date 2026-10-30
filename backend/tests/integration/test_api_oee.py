# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, create_material, if_match, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_ausfuehrung import _freigegebener_auftrag, _grund, _v, _werker

AUFTRAEGE = "/api/v1/auftraege"


async def _material_mit_takt(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    """Rezeptur mit Idealleistung 600 je Stunde und einem Schritt ohne Pflicht."""
    material = await create_material(api, idp)
    planer = as_role(idp, "planer")
    created = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": material["id"], "bezeichnung": "Takt", "ideal_leistung_je_h": "600"},
        headers=planer,
    )
    rezeptur = ok(created, 201)
    filled = await api.put(
        f"/api/v1/rezepturen/{rezeptur['id']}/inhalt",
        json={
            "schritte": [{"bezeichnung": "Mischen"}],
            "stueckliste": [{"material_id": material["id"], "rolle": "erzeugnis", "menge": "1"}],
        },
        headers={**planer, **if_match(created)},
    )
    ok(
        await api.post(
            f"/api/v1/rezepturen/{rezeptur['id']}/freigeben",
            headers={**as_role(idp, "qualitaet"), **if_match(filled)},
        )
    )
    return material


@pytest.fixture
async def gelaufen(api: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine) -> dict[str, Any]:
    """Ein beendeter Auftrag: 2 h belegt, davon 30 min Störung und 30 min Pause.

    Gebucht werden 180 gut und 20 Ausschuss; Start und Stillstände werden danach auf feste
    Abstände zu „jetzt“ zurückgesetzt, damit die Erwartungswerte feststehen.
    """
    material = await _material_mit_takt(api, idp)
    linie = await create_linie(api, idp)
    auftrag = await _freigegebener_auftrag(api, idp, material, linie)
    url = f"{AUFTRAEGE}/{auftrag['id']}"
    werker = _werker(idp)

    state = ok(
        await api.post(
            f"{url}/starten", json={}, headers={**werker, "If-Match": f'"{auftrag["version"]}"'}
        )
    )
    for menge, ausschuss in (("100", "0"), ("80", "20")):
        ok(
            await api.post(
                f"{url}/buchungen",
                json={"id": str(uuid.uuid4()), "menge": menge, "ausschuss": ausschuss},
                headers=werker,
            )
        )
    for code in ("STOERUNG", "PAUSE"):
        grund = await _grund(api, idp, code)
        state = ok(
            await api.post(
                f"{url}/unterbrechen",
                json={"grund_id": grund["id"], "kommentar": ""},
                headers={**werker, **_v(state)},
            )
        )
        state = ok(await api.post(f"{url}/fortsetzen", headers={**werker, **_v(state)}))
    ok(await api.post(f"{url}/beenden", headers={**werker, **_v(state)}))

    async with owner_engine.begin() as conn:
        jetzt = (await conn.execute(text("SELECT now()"))).scalar_one()
        await conn.execute(
            text("UPDATE job_response SET start = :start, ende = :ende WHERE job_order_id = :id"),
            {"start": jetzt - timedelta(hours=2), "ende": jetzt, "id": auftrag["id"]},
        )
        for code, beginn in (("STOERUNG", 90), ("PAUSE", 60)):
            await conn.execute(
                text(
                    "UPDATE stillstand SET beginn = :beginn, ende = :ende "
                    "FROM stillstandsgrund g WHERE g.id = grund_id AND g.code = :code "
                    "AND job_order_id = :id"
                ),
                {
                    "beginn": jetzt - timedelta(minutes=beginn),
                    "ende": jetzt - timedelta(minutes=beginn - 30),
                    "code": code,
                    "id": auftrag["id"],
                },
            )
    return {"linie": linie, "auftrag": auftrag, "jetzt": jetzt}


def _zeitraum(gelaufen: dict[str, Any]) -> dict[str, str]:
    jetzt: datetime = gelaufen["jetzt"]
    return {
        "von": (jetzt - timedelta(hours=3)).isoformat(),
        "bis": (jetzt + timedelta(minutes=5)).isoformat(),
        "equipment_id": gelaufen["linie"]["id"],
    }


async def test_oee_of_a_finished_order(
    api: AsyncClient, idp: TestIdp, gelaufen: dict[str, Any]
) -> None:
    body = ok(
        await api.get(
            "/api/v1/oee",
            params={**_zeitraum(gelaufen), "gruppierung": "tag"},
            headers=as_role(idp, "werker"),
        )
    )
    [linie] = body["linien"]
    assert linie["equipment_id"] == gelaufen["linie"]["id"]
    assert linie["status"]["status"] is None, "beendet – kein aktiver Auftrag"
    k = linie["gesamt"]
    assert k["belegt_s"] == pytest.approx(7200, abs=5)
    assert k["geplanter_stillstand_s"] == pytest.approx(1800, abs=1)
    assert k["ungeplanter_stillstand_s"] == pytest.approx(1800, abs=1)
    assert (k["gutmenge"], k["ausschuss"]) == ("180", "20")
    assert k["verfuegbarkeit"] == pytest.approx(3600 / 5400, abs=0.01)
    # 200 Stück bei 600/h = 20 min Idealzeit in 60 min Laufzeit.
    assert k["leistung"] == pytest.approx(1 / 3, abs=0.01)
    assert k["qualitaet"] == pytest.approx(0.9)
    assert k["oee"] == pytest.approx(2 / 3 * 1 / 3 * 0.9, abs=0.01)
    assert k["hinweise"] == []
    assert sum(f["belegt_s"] for f in linie["fenster"]) == pytest.approx(k["belegt_s"])


async def test_shift_grouping_and_pareto(
    api: AsyncClient, idp: TestIdp, gelaufen: dict[str, Any]
) -> None:
    leser = as_role(idp, "qualitaet")
    body = ok(await api.get("/api/v1/oee", params=_zeitraum(gelaufen), headers=leser))
    fenster = body["linien"][0]["fenster"]
    assert fenster, "mindestens eine Schicht"
    assert {f["name"] for f in fenster} <= {"Früh", "Spät", "Nacht"}

    pareto = ok(await api.get("/api/v1/oee/pareto", params=_zeitraum(gelaufen), headers=leser))
    [eintrag] = pareto["eintraege"]  # die Pause ist geplant und zählt nicht
    assert (eintrag["grund_code"], eintrag["anzahl"]) == ("STOERUNG", 1)
    assert eintrag["dauer_s"] == pytest.approx(1800, abs=1)
    assert eintrag["kumuliert"] == pytest.approx(1.0)


async def test_running_order_shows_in_status(api: AsyncClient, idp: TestIdp) -> None:
    material = await _material_mit_takt(api, idp)
    linie = await create_linie(api, idp)
    auftrag = await _freigegebener_auftrag(api, idp, material, linie)
    state = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={},
            headers={**_werker(idp), "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    grund = await _grund(api, idp, "MATERIAL")
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/unterbrechen",
            json={"grund_id": grund["id"], "kommentar": ""},
            headers={**_werker(idp), **_v(state)},
        )
    )

    body = ok(
        await api.get(
            "/api/v1/oee",
            params={"zeitraum": "heute", "equipment_id": linie["id"]},
            headers=as_role(idp, "werker"),
        )
    )
    status = body["linien"][0]["status"]
    assert (status["erp_nr"], status["status"]) == (auftrag["erp_nr"], "unterbrochen")
    assert status["stillstand_grund"] == grund["bezeichnung"]
    assert status["stillstand_seit"] is not None


async def test_all_lines_listed_with_default_range(api: AsyncClient, idp: TestIdp) -> None:
    linie = await create_linie(api, idp)
    body = ok(await api.get("/api/v1/oee", headers=as_role(idp, "werker")))
    assert datetime.fromisoformat(body["von"]) <= datetime.fromisoformat(body["jetzt"])
    eintrag = next(li for li in body["linien"] if li["equipment_id"] == linie["id"])
    assert eintrag["gesamt"]["oee"] is None
    assert eintrag["gesamt"]["ohne_auftrag_s"] > 0


async def test_shift_model(api: AsyncClient, idp: TestIdp) -> None:
    body = ok(await api.get("/api/v1/schichten", headers=as_role(idp, "werker")))
    assert body["zeitzone"] == "Europe/Berlin"
    assert [s["name"] for s in body["schichten"]] == ["Früh", "Spät", "Nacht"]
    assert body["aktuell"]["name"] in {"Früh", "Spät", "Nacht"}


@pytest.mark.parametrize(
    ("params", "meldung"),
    [
        ({"von": "2026-10-02T00:00:00Z", "bis": "2026-10-01T00:00:00Z"}, "nach von"),
        ({"von": "2026-09-01T00:00:00Z", "bis": "2026-10-15T00:00:00Z"}, "31 Tage"),
        ({"von": "2026-10-01T00:00:00Z"}, "gemeinsam"),
    ],
)
async def test_invalid_range_422(
    api: AsyncClient, idp: TestIdp, params: dict[str, str], meldung: str
) -> None:
    for url in ("/api/v1/oee", "/api/v1/oee/pareto"):
        response = await api.get(url, params=params, headers=as_role(idp, "werker"))
        assert meldung in problem(response, 422)["detail"]


async def test_naive_timestamps_422(api: AsyncClient, idp: TestIdp) -> None:
    params = {"von": "2026-10-01T00:00:00", "bis": "2026-10-02T00:00:00"}
    problem(await api.get("/api/v1/oee", params=params, headers=as_role(idp, "werker")), 422)


async def test_unknown_or_wrong_equipment(api: AsyncClient, idp: TestIdp) -> None:
    leser = as_role(idp, "werker")
    problem(
        await api.get("/api/v1/oee", params={"equipment_id": str(uuid.uuid4())}, headers=leser), 404
    )
    linie = await create_linie(api, idp)
    response = await api.get(
        "/api/v1/oee", params={"equipment_id": linie["parent_id"]}, headers=leser
    )
    assert "keine Linie" in problem(response, 422)["detail"]


async def test_requires_login(api: AsyncClient) -> None:
    for url in ("/api/v1/oee", "/api/v1/oee/pareto", "/api/v1/schichten"):
        problem(await api.get(url), 401)
