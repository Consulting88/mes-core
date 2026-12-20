# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chargen Ende-zu-Ende: Wareneingang → Freigabe → Verbrauch → Genealogie über zwei Stufen."""

import uuid
from typing import Any

from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, create_material, if_match, ok, problem
from tests.integration.conftest import as_role, unique

CHARGEN = "/api/v1/chargen"
AUFTRAEGE = "/api/v1/auftraege"


def liste(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body


async def rezeptur(
    api: AsyncClient, idp: TestIdp, erzeugnis: dict[str, Any], rohstoff: dict[str, Any]
) -> None:
    """50 kg Erzeugnis aus 10 kg Rohstoff, freigegeben."""
    planer = as_role(idp, "planer")
    created = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": erzeugnis["id"], "bezeichnung": "Standard"},
        headers=planer,
    )
    r = ok(created, 201)
    filled = await api.put(
        f"/api/v1/rezepturen/{r['id']}/inhalt",
        json={
            "schritte": [{"bezeichnung": "Mischen"}],
            "stueckliste": [
                {"material_id": rohstoff["id"], "rolle": "verbrauch", "menge": "10"},
                {"material_id": erzeugnis["id"], "rolle": "erzeugnis", "menge": "50"},
            ],
        },
        headers={**planer, **if_match(created)},
    )
    ok(filled)
    ok(
        await api.post(
            f"/api/v1/rezepturen/{r['id']}/freigeben",
            headers={**as_role(idp, "qualitaet"), **if_match(filled)},
        )
    )


async def gestarteter_auftrag(
    api: AsyncClient, idp: TestIdp, material: dict[str, Any], menge: str
) -> dict[str, Any]:
    linie = await create_linie(api, idp)
    erp_nr = unique("A")
    zeile = {"erp_nr": erp_nr, "material": material["nummer"], "menge": menge, "einheit": "kg"}
    planer = as_role(idp, "planer")
    ok(await api.post(f"{AUFTRAEGE}/import", json={"zeilen": [zeile]}, headers=planer))
    auftrag = ok(await api.get(AUFTRAEGE, params={"suche": erp_nr}, headers=planer))["items"][0]
    auftrag = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/freigeben",
            headers={**planer, "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    return ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={"equipment_id": linie["id"]},
            headers={**as_role(idp, "werker"), "If-Match": f'"{auftrag["version"]}"'},
        )
    )


async def wareneingang(
    api: AsyncClient, idp: TestIdp, material: dict[str, Any], menge: str
) -> dict[str, Any]:
    return ok(
        await api.post(
            CHARGEN,
            json={
                "material_id": material["id"],
                "chargennr": unique("CH"),
                "menge": menge,
                "verfall": "2099-12-31",
            },
            headers=as_role(idp, "planer"),
        ),
        201,
    )


async def freigeben(api: AsyncClient, idp: TestIdp, charge: dict[str, Any]) -> dict[str, Any]:
    return ok(
        await api.post(
            f"{CHARGEN}/{charge['id']}/status",
            json={"status": "frei", "kommentar": "Wareneingangsprüfung bestanden"},
            headers={**as_role(idp, "qualitaet"), "If-Match": f'"{charge["version"]}"'},
        )
    )


def verbrauch(
    lot_id: str, menge: str, kommentar: str = "", id_: str | None = None
) -> dict[str, Any]:
    return {
        "id": id_ or str(uuid.uuid4()),
        "lot_id": lot_id,
        "menge": menge,
        "kommentar": kommentar,
    }


async def test_lot_lifecycle_consumption_and_two_level_genealogy(
    api: AsyncClient, idp: TestIdp
) -> None:
    werker = as_role(idp, "werker")
    paprika = await create_material(api, idp, chargenpflichtig=True)
    mischung = await create_material(api, idp, chargenpflichtig=True)
    fertig = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, mischung, paprika)
    await rezeptur(api, idp, fertig, mischung)

    # Wareneingang: gesperrt; nur die Qualität gibt frei, und nur mit Begründung
    roh = await wareneingang(api, idp, paprika, "250")
    assert (roh["status"], roh["menge"]) == ("gesperrt", "250")
    problem(
        await api.post(
            f"{CHARGEN}/{roh['id']}/status",
            json={"status": "frei", "kommentar": "ok"},
            headers={**werker, "If-Match": f'"{roh["version"]}"'},
        ),
        403,
    )
    problem(
        await api.post(
            f"{CHARGEN}/{roh['id']}/status",
            json={"status": "frei", "kommentar": " "},
            headers={**as_role(idp, "qualitaet"), "If-Match": f'"{roh["version"]}"'},
        ),
        422,
    )

    # Stufe 1: Mischung aus Paprika; Erzeugnis-Charge entsteht beim Start
    a1 = await gestarteter_auftrag(api, idp, mischung, "500")
    url1 = f"{AUFTRAEGE}/{a1['auftrag']['id']}"
    assert a1["chargen"]["erzeugnis"]["chargennr"] == a1["auftrag"]["erp_nr"]
    assert a1["chargen"]["positionen"][0]["soll"] == "100"
    assert a1["offene_chargenpositionen"] == [paprika["nummer"]]

    gesperrt = problem(
        await api.post(f"{url1}/verbrauch", json=verbrauch(roh["id"], "60"), headers=werker), 409
    )
    assert "gesperrt" in gesperrt["detail"]
    roh = await freigeben(api, idp, roh)

    buchung = verbrauch(roh["id"], "60")
    stand = ok(await api.post(f"{url1}/verbrauch", json=buchung, headers=werker))
    wiederholt = ok(await api.post(f"{url1}/verbrauch", json=buchung, headers=werker))
    assert wiederholt["chargen"]["positionen"][0]["verbraucht"] == "60"
    assert stand["offene_chargenpositionen"] == []
    problem(
        await api.post(f"{url1}/verbrauch", json=verbrauch(roh["id"], "500"), headers=werker), 409
    )
    problem(
        await api.post(f"{url1}/verbrauch", json=verbrauch(roh["id"], "-10"), headers=werker), 422
    )
    ok(
        await api.post(
            f"{url1}/verbrauch", json=verbrauch(roh["id"], "-10", "Rest zurück"), headers=werker
        )
    )
    roh_jetzt = ok(await api.get(f"{CHARGEN}/{roh['id']}", headers=werker))
    assert roh_jetzt["menge"] == "200"

    # Gutmenge erhöht den Bestand der Erzeugnis-Charge; dann beenden
    nach_buchung = ok(
        await api.post(
            f"{url1}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "480", "ausschuss": "0"},
            headers=werker,
        )
    )
    misch_lot = nach_buchung["chargen"]["erzeugnis"]
    assert misch_lot["menge"] == "480"
    ok(
        await api.post(
            f"{url1}/beenden",
            headers={**werker, "If-Match": f'"{nach_buchung["auftrag"]["version"]}"'},
        )
    )

    # Stufe 2: Fertigprodukt aus der Mischung
    misch = await freigeben(
        api, idp, ok(await api.get(f"{CHARGEN}/{misch_lot['id']}", headers=werker))
    )
    a2 = await gestarteter_auftrag(api, idp, fertig, "100")
    url2 = f"{AUFTRAEGE}/{a2['auftrag']['id']}"
    ok(await api.post(f"{url2}/verbrauch", json=verbrauch(misch["id"], "20"), headers=werker))
    fertig_lot = a2["chargen"]["erzeugnis"]

    # Rückwärts vom Fertigprodukt: Mischung (Ebene 1) und Paprika (Ebene 2)
    rueck = liste(await api.get(f"{CHARGEN}/{fertig_lot['id']}/rueckwaerts", headers=werker))
    ebenen = {k["charge"]["chargennr"]: (k["ebene"], k["menge"]) for k in rueck}
    assert ebenen[fertig_lot["chargennr"]] == (0, None)
    assert ebenen[misch["chargennr"]] == (1, "20")
    assert ebenen[roh["chargennr"]] == (2, "50")

    # Vorwärts von der Paprika-Charge: Mischung und Fertigprodukt
    vor = liste(await api.get(f"{CHARGEN}/{roh['id']}/vorwaerts", headers=werker))
    assert {k["charge"]["chargennr"] for k in vor} == {
        roh["chargennr"],
        misch["chargennr"],
        fertig_lot["chargennr"],
    }

    # Rückruf: Paprika-Charge und alle freien Folgechargen werden gesperrt
    problem(
        await api.post(f"{CHARGEN}/{roh['id']}/rueckruf", json={"kommentar": "x"}, headers=werker),
        403,
    )
    gesperrt_liste = liste(
        await api.post(
            f"{CHARGEN}/{roh['id']}/rueckruf",
            json={"kommentar": "Lieferant meldet Salmonellen"},
            headers=as_role(idp, "qualitaet"),
        )
    )
    # Die Fertigprodukt-Charge war noch gesperrt (nicht freigegeben) und bleibt es.
    assert {c["chargennr"] for c in gesperrt_liste} == {roh["chargennr"], misch["chargennr"]}
    assert {c["status"] for c in gesperrt_liste} == {"gesperrt"}


async def test_lot_search_and_scanner_lookup(api: AsyncClient, idp: TestIdp) -> None:
    paprika = await create_material(api, idp, chargenpflichtig=True)
    charge = await wareneingang(api, idp, paprika, "10")
    leser = as_role(idp, "werker")

    gefunden = ok(await api.get(CHARGEN, params={"nummer": charge["chargennr"]}, headers=leser))
    assert [c["id"] for c in gefunden["items"]] == [charge["id"]]
    gesucht = ok(
        await api.get(
            CHARGEN, params={"suche": paprika["nummer"], "status": "gesperrt"}, headers=leser
        )
    )
    assert gesucht["total"] == 1

    doppelt = problem(
        await api.post(
            CHARGEN,
            json={"material_id": paprika["id"], "chargennr": charge["chargennr"], "menge": "1"},
            headers=as_role(idp, "planer"),
        ),
        409,
    )
    assert "Chargennummer" in doppelt["detail"]

    ohne_pflicht = await create_material(api, idp)
    problem(
        await api.post(
            CHARGEN,
            json={"material_id": ohne_pflicht["id"], "chargennr": "X", "menge": "1"},
            headers=as_role(idp, "planer"),
        ),
        409,
    )


async def status_setzen(
    api: AsyncClient, idp: TestIdp, lot_id: str, status: str, **felder: Any
) -> Response:
    qs = as_role(idp, "qualitaet")
    lot = ok(await api.get(f"{CHARGEN}/{lot_id}", headers=qs))
    return await api.post(
        f"{CHARGEN}/{lot_id}/status",
        json={"status": status, "kommentar": "QS-Entscheid", **felder},
        headers={**qs, "If-Match": f'"{lot["version"]}"'},
    )


async def produzieren(
    api: AsyncClient, idp: TestIdp, erzeugnis: dict[str, Any], lot_id: str
) -> dict[str, Any]:
    """Auftrag starten, aus ``lot_id`` verbrauchen, 100 kg buchen; noch nicht beendet."""
    werker = as_role(idp, "werker")
    a = await gestarteter_auftrag(api, idp, erzeugnis, "100")
    url = f"{AUFTRAEGE}/{a['auftrag']['id']}"
    ok(await api.post(f"{url}/verbrauch", json=verbrauch(lot_id, "20"), headers=werker))
    buchung = {"id": str(uuid.uuid4()), "menge": "100", "ausschuss": "0"}
    return ok(await api.post(f"{url}/buchungen", json=buchung, headers=werker))


async def beenden(api: AsyncClient, idp: TestIdp, stand: dict[str, Any]) -> None:
    ok(
        await api.post(
            f"{AUFTRAEGE}/{stand['auftrag']['id']}/beenden",
            headers={
                **as_role(idp, "werker"),
                "If-Match": f'"{stand["auftrag"]["version"]}"',
            },
        )
    )


async def test_product_lot_is_released_only_after_the_order(api: AsyncClient, idp: TestIdp) -> None:
    roh = await create_material(api, idp, chargenpflichtig=True)
    mischung = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, mischung, roh)
    lot = await freigeben(api, idp, await wareneingang(api, idp, roh, "100"))
    stand = await produzieren(api, idp, mischung, lot["id"])
    erzeugnis = stand["chargen"]["erzeugnis"]["id"]

    for felder in ({}, {"sonderfreigabe": True}):
        abgelehnt = problem(await status_setzen(api, idp, erzeugnis, "frei", **felder), 409)
        assert f"{stand['auftrag']['erp_nr']} ist noch nicht beendet" in abgelehnt["detail"]

    await beenden(api, idp, stand)
    assert ok(await status_setzen(api, idp, erzeugnis, "frei"))["status"] == "frei"


async def test_blocked_raw_lot_blocks_products_over_all_stages(
    api: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine
) -> None:
    roh = await create_material(api, idp, chargenpflichtig=True)
    mischung = await create_material(api, idp, chargenpflichtig=True)
    fertig = await create_material(api, idp, chargenpflichtig=True)
    await rezeptur(api, idp, mischung, roh)
    await rezeptur(api, idp, fertig, mischung)
    lot = await freigeben(api, idp, await wareneingang(api, idp, roh, "100"))
    eins = await produzieren(api, idp, mischung, lot["id"])
    await beenden(api, idp, eins)
    misch_lot = eins["chargen"]["erzeugnis"]["id"]
    ok(await status_setzen(api, idp, misch_lot, "frei"))
    zwei = await produzieren(api, idp, fertig, misch_lot)
    await beenden(api, idp, zwei)
    fertig_lot = zwei["chargen"]["erzeugnis"]["id"]

    # Nachträglich gesperrter Rohstoff: steckt über zwei Stufen im Fertigprodukt.
    ok(await status_setzen(api, idp, lot["id"], "gesperrt"))
    abgelehnt = problem(await status_setzen(api, idp, fertig_lot, "frei"), 409)
    assert lot["chargennr"] in abgelehnt["detail"]
    assert "Sonderfreigabe" in abgelehnt["detail"]

    ok(await status_setzen(api, idp, fertig_lot, "frei", sonderfreigabe=True))
    async with owner_engine.connect() as conn:
        payload = await conn.scalar(
            text(
                "SELECT payload FROM event WHERE typ = 'charge.freigegeben' "
                "AND payload->>'id' = :id"
            ),
            {"id": fertig_lot},
        )
    assert (payload["sonderfreigabe"], payload["vorstufen"]) == (True, [lot["chargennr"]])

    # Rohstoff wieder frei: normale Freigabe, und eine Sonderfreigabe hat keinen Anlass mehr.
    ok(await status_setzen(api, idp, lot["id"], "frei"))
    ok(await status_setzen(api, idp, fertig_lot, "gesperrt"))
    problem(await status_setzen(api, idp, fertig_lot, "frei", sonderfreigabe=True), 409)
    ok(await status_setzen(api, idp, fertig_lot, "frei"))
