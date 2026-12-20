# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Prüfungen über die API: Wareneingang, Fertigung, Freigabe nach Prüfung, Regelkarte."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import abweichungen_abschliessen, create_material, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_chargen import (
    beenden,
    gestarteter_auftrag,
    rezeptur,
    wareneingang,
)

CHARGEN = "/api/v1/chargen"
AUFTRAEGE = "/api/v1/auftraege"
PLAENE = "/api/v1/pruefplaene"

FEUCHTE: dict[str, Any] = {
    "name": "Feuchte",
    "art": "quantitativ",
    "einheit": "%",
    "sollwert": "5",
    "toleranz_min": "4",
    "toleranz_max": "6",
    "stichprobe": 3,
}
OPTIK: dict[str, Any] = {"name": "Optik", "art": "attributiv", "stichprobe": 5}


def pruefung(
    feuchte: list[str], fehlerhaft: int = 0, kommentar: str = "", id_: str | None = None
) -> dict[str, Any]:
    return {
        "id": id_ or str(uuid.uuid4()),
        "merkmale": [
            {"name": "Feuchte", "werte": feuchte},
            {"name": "Optik", "fehlerhaft": fehlerhaft},
        ],
        "kommentar": kommentar,
    }


async def plan(
    api: AsyncClient, idp: TestIdp, material: dict[str, Any], anlass: str, **felder: Any
) -> dict[str, Any]:
    return ok(
        await api.post(
            PLAENE,
            json={
                "material_id": material["id"],
                "anlass": anlass,
                "bezeichnung": f"{anlass} {material['nummer']}",
                "merkmale": [FEUCHTE, OPTIK],
                **felder,
            },
            headers=as_role(idp, "qualitaet"),
        ),
        201,
    )


async def charge(api: AsyncClient, idp: TestIdp, lot_id: str) -> dict[str, Any]:
    return ok(await api.get(f"{CHARGEN}/{lot_id}", headers=as_role(idp, "qualitaet")))


async def status(
    api: AsyncClient, idp: TestIdp, lot: dict[str, Any], neu: str, **felder: Any
) -> Any:
    return await api.post(
        f"{CHARGEN}/{lot['id']}/status",
        json={"status": neu, "kommentar": "QS-Entscheid", **felder},
        headers={**as_role(idp, "qualitaet"), "If-Match": f'"{lot["version"]}"'},
    )


async def test_incoming_inspection_gates_release(api: AsyncClient, idp: TestIdp) -> None:
    qs = as_role(idp, "qualitaet")
    zucker = await create_material(api, idp, chargenpflichtig=True)
    await plan(api, idp, zucker, "wareneingang")
    lot = await wareneingang(api, idp, zucker, "100")
    url = f"{CHARGEN}/{lot['id']}/pruefungen"

    stand = ok(await api.get(url, headers=qs))
    assert (stand["anlass"], stand["faellig"], stand["nio"]) == ("wareneingang", 1, False)
    assert [m["name"] for m in stand["plan"]["merkmale"]] == ["Feuchte", "Optik"]
    gesperrt = problem(await status(api, idp, lot, "frei"), 409)
    assert "fehlen noch 1" in gesperrt["detail"]

    problem(
        await api.post(url, json=pruefung(["5", "5", "5"]), headers=as_role(idp, "planer")), 403
    )
    zu_wenig = problem(await api.post(url, json=pruefung(["5"]), headers=qs), 422)
    assert "3 Einzelwert(e) erwartet" in zu_wenig["detail"]
    ohne_kommentar = problem(await api.post(url, json=pruefung(["7", "5", "5"]), headers=qs), 422)
    assert "Kommentar" in ohne_kommentar["detail"]

    # Idempotent: dieselbe ID noch einmal erfasst nicht doppelt.
    erste = pruefung(["4.9", "5.1", "5"])
    ok(await api.post(url, json=erste, headers=qs))
    stand = ok(await api.post(url, json=erste, headers=qs))
    assert (stand["faellig"], stand["nio"], len(stand["pruefungen"])) == (0, False, 1)
    p = stand["pruefungen"][0]
    assert (p["io"], p["chargennr"], p["benutzer"]) == (True, lot["chargennr"], "test-qualitaet")
    assert p["merkmale"][0]["werte"] == ["4.9", "5.1", "5"]
    assert p["merkmale"][0]["toleranz_max"] == "6"
    andere = await wareneingang(api, idp, zucker, "10")
    problem(await api.post(f"{CHARGEN}/{andere['id']}/pruefungen", json=erste, headers=qs), 409)

    nur_nach_nio = problem(await status(api, idp, lot, "frei", sonderfreigabe=True), 409)
    assert "nur nach einem n. i. O." in nur_nach_nio["detail"]
    frei = ok(await status(api, idp, lot, "frei"))
    assert frei["status"] == "frei"

    # n. i. O. sperrt die freie Charge; freigeben nur als Sonderfreigabe oder nach Nachprüfung.
    stand = ok(
        await api.post(url, json=pruefung(["5", "5", "5"], 2, "Fremdkörper gefunden"), headers=qs)
    )
    assert stand["nio"] is True
    lot = await charge(api, idp, lot["id"])
    assert lot["status"] == "gesperrt"
    problem(await status(api, idp, lot, "frei"), 409)
    nachpruefung = ok(await api.post(url, json=pruefung(["5", "5", "5"]), headers=qs))
    assert (nachpruefung["nio"], len(nachpruefung["pruefungen"])) == (False, 3)
    # Die automatische Abweichung zur n. i. O.-Prüfung sperrt bis zum Abschluss.
    offen = problem(await status(api, idp, lot, "frei"), 409)
    assert "Offene Abweichung" in offen["detail"]
    assert len(await abweichungen_abschliessen(api, idp, lot["id"])) == 1
    assert ok(await status(api, idp, lot, "frei"))["status"] == "frei"

    liste = ok(
        await api.get(
            "/api/v1/pruefungen", params={"material_id": zucker["id"], "nur_nio": True}, headers=qs
        )
    )
    assert liste["total"] == 1
    assert liste["items"][0]["kommentar"] == "Fremdkörper gefunden"


async def test_without_plan_nothing_changes(api: AsyncClient, idp: TestIdp) -> None:
    qs = as_role(idp, "qualitaet")
    salz = await create_material(api, idp, chargenpflichtig=True)
    lot = await wareneingang(api, idp, salz, "5")
    stand = ok(await api.get(f"{CHARGEN}/{lot['id']}/pruefungen", headers=qs))
    assert (stand["plan"], stand["faellig"], stand["pruefungen"]) == (None, 0, [])
    keiner = problem(
        await api.post(f"{CHARGEN}/{lot['id']}/pruefungen", json=pruefung(["5"]), headers=qs), 409
    )
    assert "keinen aktiven Prüfplan" in keiner["detail"]
    assert ok(await status(api, idp, lot, "frei"))["status"] == "frei"


async def test_in_process_inspection_and_control_chart(api: AsyncClient, idp: TestIdp) -> None:
    werker = as_role(idp, "werker")
    rohstoff = await create_material(api, idp)
    gebaeck = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, gebaeck, rohstoff)
    await plan(api, idp, gebaeck, "fertigung", intervall_menge="50")
    a = await gestarteter_auftrag(api, idp, gebaeck, "100")
    auftrag_id = a["auftrag"]["id"]
    url = f"{AUFTRAEGE}/{auftrag_id}/pruefungen"

    stand = ok(await api.get(url, headers=werker))
    erzeugnis = a["chargen"]["erzeugnis"]
    assert (stand["anlass"], stand["faellig"], stand["lot_id"]) == (
        "fertigung",
        1,
        erzeugnis["id"],
    )
    ok(await api.post(url, json=pruefung(["5", "5.2", "4.8"]), headers=werker))
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag_id}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "120"},
            headers=werker,
        )
    )
    stand = ok(await api.get(url, headers=werker))
    assert stand["faellig"] == 2  # 120 / 50 → 3 Prüfungen, eine vorhanden

    ok(
        await api.post(
            url, json=pruefung(["7", "5", "5"], kommentar="Ofen zu feucht"), headers=werker
        )
    )
    stand = ok(await api.post(url, json=pruefung(["5.1", "5", "4.9"]), headers=werker))
    assert (stand["faellig"], stand["nio"]) == (0, True)
    assert stand["pruefungen"][1]["erp_nr"] == a["auftrag"]["erp_nr"]

    # Die Erzeugnis-Charge wird über den Auftrag geprüft, nicht über die Charge.
    problem(
        await api.post(
            f"{CHARGEN}/{erzeugnis['id']}/pruefungen",
            json=pruefung(["5", "5", "5"]),
            headers=werker,
        ),
        409,
    )
    await beenden(api, idp, a)
    lot = await charge(api, idp, erzeugnis["id"])
    assert ok(await api.get(f"{CHARGEN}/{lot['id']}/pruefungen", headers=werker))["nio"] is True
    offen = problem(await status(api, idp, lot, "frei"), 409)
    assert "Offene Abweichung" in offen["detail"]
    assert len(await abweichungen_abschliessen(api, idp, lot["id"])) == 1
    nio = problem(await status(api, idp, lot, "frei"), 409)
    assert "Sonderfreigabe" in nio["detail"]
    frei = ok(await status(api, idp, lot, "frei", sonderfreigabe=True))
    assert frei["status"] == "frei"

    # Nach der Freigabe sperrt ein weiteres n. i. O. die Erzeugnis-Charge wieder.
    ok(await api.post(url, json=pruefung(["5", "5", "5"], 1, "Bruch"), headers=werker))
    assert (await charge(api, idp, lot["id"]))["status"] == "gesperrt"

    karte = ok(
        await api.get(
            "/api/v1/regelkarte",
            params={"material_id": gebaeck["id"], "anlass": "fertigung", "merkmal": "Feuchte"},
            headers=werker,
        )
    )
    assert [p["wert"] for p in karte["punkte"]] == ["5", "5.666667", "5", "5"]
    assert (karte["usg"], karte["osg"], karte["sollwert"], karte["einheit"]) == ("4", "6", "5", "%")
    assert karte["mittelwert"] == pytest.approx(5.1666667)
    assert karte["punkte"][1]["io"] is False
    leer = ok(
        await api.get(
            "/api/v1/regelkarte",
            params={"material_id": gebaeck["id"], "anlass": "fertigung", "merkmal": "Optik"},
            headers=werker,
        )
    )
    assert (leer["punkte"], leer["mittelwert"]) == ([], None)


@pytest.mark.parametrize("tabelle", ["pruefung", "pruefung_merkmal"])
async def test_inspections_are_append_only(
    app_engine: AsyncEngine, owner_engine: AsyncEngine, tabelle: str
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text(f"DELETE FROM {tabelle}"))
    with pytest.raises(DBAPIError, match="append-only"):
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {tabelle} CASCADE"))
