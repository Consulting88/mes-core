# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wartungspläne: anlegen, Fälligkeit nach Tagen und Zählern, quittieren, Historie, Rechte."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, if_match, ok, problem
from tests.integration.conftest import as_role, unique
from tests.integration.test_api_leitstand import AUFTRAEGE, _auftrag, _material, ok_list

URL = "/api/v1/wartungsplaene"


def ih(idp: TestIdp) -> dict[str, str]:
    return as_role(idp, "instandhaltung", "anna.instand")


def plan(equipment: dict[str, Any], **felder: Any) -> dict[str, Any]:
    return {
        "equipment_id": equipment["id"],
        "bezeichnung": unique("Ölwechsel"),
        "anweisung": "Getriebeöl ablassen, Filter tauschen, 2 l auffüllen",
        "intervall_art": "tage",
        "intervall": "30",
        "vorwarnung": "3",
        **felder,
    }


async def maschine(api: AsyncClient, idp: TestIdp, linie: dict[str, Any]) -> dict[str, Any]:
    kennung = unique("m").lower()
    return ok(
        await api.post(
            "/api/v1/equipment",
            json={
                "typ": "maschine",
                "kennung": kennung,
                "bezeichnung": "Mischer",
                "parent_id": linie["id"],
            },
            headers=as_role(idp, "planer"),
        ),
        201,
    )


def vor(tage: float) -> str:
    return (datetime.now(UTC) - timedelta(days=tage)).isoformat()


async def test_time_based_plan_lifecycle(api: AsyncClient, idp: TestIdp) -> None:
    linie = await create_linie(api, idp)
    body = plan(linie, letzte_wartung=vor(28))
    erstellt = await api.post(URL, json=body, headers=ih(idp))
    p = ok(erstellt, 201)
    assert (p["faelligkeit"], p["equipment"], p["intervall"], p["vorwarnung"]) == (
        "bald",
        linie["bezeichnung"],
        "30",
        "3",
    )
    assert Decimal("27.99") < Decimal(p["stand"]) < Decimal("28.01")
    assert Decimal(p["rest"]) == Decimal(p["intervall"]) - Decimal(p["stand"])
    letzte = datetime.fromisoformat(p["letzte_wartung"])
    assert datetime.fromisoformat(p["faellig_am"]) == letzte + timedelta(days=30)

    # Gleiche Bezeichnung an derselben Linie, Zukunft, falsches Equipment, Rechte
    doppelt = problem(await api.post(URL, json=body, headers=ih(idp)), 409)
    assert "bereits einen Wartungsplan" in doppelt["detail"]
    problem(await api.post(URL, json=plan(linie, letzte_wartung=vor(-1)), headers=ih(idp)), 422)
    problem(await api.post(URL, json=plan(linie, vorwarnung="30"), headers=ih(idp)), 422)
    problem(await api.post(URL, json=plan({"id": linie["parent_id"]}), headers=ih(idp)), 422)
    for rolle in ("werker", "planer", "qualitaet"):
        problem(await api.post(URL, json=plan(linie), headers=as_role(idp, rolle)), 403)

    # Intervall verkürzen: jetzt fällig
    url = f"{URL}/{p['id']}"
    aenderung = {k: body[k] for k in ("bezeichnung", "anweisung", "intervall_art", "vorwarnung")}
    geaendert = await api.put(
        url, json={**aenderung, "intervall": "26"}, headers={**ih(idp), **if_match(erstellt)}
    )
    assert ok(geaendert)["faelligkeit"] == "faellig"
    problem(
        await api.put(
            url, json={**aenderung, "intervall": "26"}, headers={**ih(idp), **if_match(erstellt)}
        ),
        412,
    )

    # Quittieren: Stand und Fälligkeit werden festgehalten, das Intervall beginnt neu.
    wartung_id = str(uuid.uuid4())
    problem(
        await api.post(
            f"{url}/durchfuehrungen", json={"id": wartung_id}, headers=as_role(idp, "werker")
        ),
        403,
    )
    quittung = {"id": wartung_id, "kommentar": " Öl war dunkel "}
    d = ok(await api.post(f"{url}/durchfuehrungen", json=quittung, headers=ih(idp)), 201)
    assert (d["wartung"]["faelligkeit"], d["wartung"]["benutzer"], d["wartung"]["kommentar"]) == (
        "faellig",
        "anna.instand",
        "Öl war dunkel",
    )
    assert Decimal(d["wartung"]["stand"]) > 27
    assert (d["plan"]["faelligkeit"], Decimal(d["plan"]["stand"]) < Decimal("0.01")) == ("ok", True)
    nochmal = ok(await api.post(f"{url}/durchfuehrungen", json=quittung, headers=ih(idp)), 201)
    assert nochmal["wartung"]["zeitpunkt"] == d["wartung"]["zeitpunkt"]
    anderer = await api.post(URL, json=plan(linie), headers=ih(idp))
    problem(
        await api.post(
            f"{URL}/{ok(anderer, 201)['id']}/durchfuehrungen", json=quittung, headers=ih(idp)
        ),
        409,
    )
    historie = ok(await api.get(f"{url}/durchfuehrungen", headers=as_role(idp, "werker")))
    assert [w["id"] for w in historie["items"]] == [wartung_id]

    # Deaktivieren: aus der Liste, außer mit inaktive=true
    aktuell = await api.get(url, headers=ih(idp))
    ok(
        await api.put(
            url,
            json={**aenderung, "intervall": "26", "aktiv": False},
            headers={**ih(idp), **if_match(aktuell)},
        )
    )
    ids = [
        x["id"]
        for x in ok_list(await api.get(URL, params={"equipment_id": linie["id"]}, headers=ih(idp)))
    ]
    assert p["id"] not in ids
    alle = ok_list(
        await api.get(URL, params={"equipment_id": linie["id"], "inaktive": True}, headers=ih(idp))
    )
    assert p["id"] in [x["id"] for x in alle]


async def test_counters_from_orders_and_machine_inherits_line(
    api: AsyncClient, idp: TestIdp
) -> None:
    linie = await create_linie(api, idp)
    mischer = await maschine(api, idp, linie)
    vorher = vor(1)
    stueck = ok(
        await api.post(
            URL,
            json=plan(
                mischer,
                intervall_art="stueckzahl",
                intervall="100",
                vorwarnung="10",
                letzte_wartung=vorher,
            ),
            headers=ih(idp),
        ),
        201,
    )
    stunden = ok(
        await api.post(
            URL,
            json=plan(
                linie,
                intervall_art="betriebsstunden",
                intervall="500",
                vorwarnung="50",
                letzte_wartung=vorher,
            ),
            headers=ih(idp),
        ),
        201,
    )
    assert (stueck["stand"], stueck["faellig_am"]) == ("0", None)

    material = await _material(api, idp)
    auftrag = await _auftrag(api, idp, material, "200", linie=linie, freigeben=True)
    werker = as_role(idp, "werker")
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={"equipment_id": linie["id"]},
            headers={**werker, "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "100", "ausschuss": "5"},
            headers=werker,
        )
    )

    liste = ok_list(await api.get(URL, params={"equipment_id": linie["id"]}, headers=werker))
    assert [x["id"] for x in liste] == [stueck["id"], stunden["id"]], "Dringendes zuerst"
    s, h = liste
    assert (s["stand"], s["faelligkeit"], s["rest"], s["equipment_typ"]) == (
        "105",
        "faellig",
        "-5",
        "maschine",
    )
    assert h["faelligkeit"] == "ok" and Decimal(h["stand"]) < 1

    faellig = ok_list(
        await api.get(URL, params={"equipment_id": mischer["id"], "faellig": True}, headers=werker)
    )
    assert [x["id"] for x in faellig] == [stueck["id"]]
    nur_ok = ok_list(
        await api.get(
            URL, params={"equipment_id": linie["id"], "faelligkeit": ["ok"]}, headers=werker
        )
    )
    assert [x["id"] for x in nur_ok] == [stunden["id"]]
    problem(await api.get(URL, params={"equipment_id": str(uuid.uuid4())}, headers=werker), 404)
