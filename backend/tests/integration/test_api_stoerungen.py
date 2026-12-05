# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Störmeldungen: melden (mit offenem Stillstand), annehmen, beheben, Liste, Rechte, Events."""

import re
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, if_match, ok, problem
from tests.integration.conftest import as_role
from tests.integration.test_api_ausfuehrung import _grund
from tests.integration.test_api_leitstand import AUFTRAEGE, _auftrag, _material
from tests.integration.test_api_wartung import ih, maschine

URL = "/api/v1/stoermeldungen"


def meldung(equipment: dict[str, Any], **felder: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "equipment_id": equipment["id"],
        "titel": "Rührwerk blockiert",
        "beschreibung": "Motor brummt, Welle dreht nicht",
        **felder,
    }


async def test_report_during_downtime_then_accept_and_fix(api: AsyncClient, idp: TestIdp) -> None:
    linie = await create_linie(api, idp)
    mischer = await maschine(api, idp, linie)
    auftrag = await _auftrag(
        api, idp, await _material(api, idp), "100", linie=linie, freigeben=True
    )
    werker = as_role(idp, "werker", "max.muster")
    state = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={"equipment_id": linie["id"]},
            headers={**werker, "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    grund = await _grund(api, idp, "STOERUNG")
    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/unterbrechen",
            json={"grund_id": grund["id"]},
            headers={**werker, "If-Match": f'"{state["auftrag"]["version"]}"'},
        )
    )

    body = meldung(mischer)
    erste = await api.post(URL, json=body, headers=werker)
    m = ok(erste, 201)
    assert re.fullmatch(r"STM-\d{4}-\d{4,}", m["nummer"])
    assert (m["status"], m["equipment"], m["equipment_typ"], m["gemeldet_von"]) == (
        "offen",
        "Mischer",
        "maschine",
        "max.muster",
    )
    assert (m["erp_nr"], m["stillstand_grund"], m["stillstand_ende"]) == (
        auftrag["erp_nr"],
        grund["bezeichnung"],
        None,
    )
    assert m["stillstand_id"] is not None
    assert ok(await api.post(URL, json=body, headers=werker), 201)["nummer"] == m["nummer"]
    problem(await api.post(URL, json={**body, "titel": "Anders"}, headers=werker), 409)

    url = f"{URL}/{m['id']}"
    problem(await api.post(f"{url}/annahme", headers={**werker, **if_match(erste)}), 403)
    problem(await api.post(f"{url}/annahme", headers=ih(idp)), 428)
    angenommen = await api.post(f"{url}/annahme", headers={**ih(idp), **if_match(erste)})
    a = ok(angenommen)
    assert (a["status"], a["angenommen_von"], a["version"]) == ("in_arbeit", "anna.instand", 2)
    assert a["angenommen_am"] is not None
    doppelt = problem(
        await api.post(f"{url}/annahme", headers={**ih(idp), **if_match(angenommen)}), 409
    )
    assert "in arbeit" in doppelt["detail"]

    problem(
        await api.post(
            f"{url}/behebung", json={"massnahme": " "}, headers={**ih(idp), **if_match(angenommen)}
        ),
        422,
    )
    behoben = ok(
        await api.post(
            f"{url}/behebung",
            json={"massnahme": "Lager getauscht"},
            headers={**ih(idp), **if_match(angenommen)},
        )
    )
    assert (behoben["status"], behoben["massnahme"], behoben["behoben_von"]) == (
        "behoben",
        "Lager getauscht",
        "anna.instand",
    )
    problem(
        await api.post(
            f"{url}/behebung",
            json={"massnahme": "nochmal"},
            headers={**ih(idp), "If-Match": f'"{behoben["version"]}"'},
        ),
        409,
    )

    # Liste: Linie schließt die Maschine ein; offen blendet Behobenes aus.
    alle = ok(await api.get(URL, params={"equipment_id": linie["id"]}, headers=werker))
    assert [x["nummer"] for x in alle["items"]] == [m["nummer"]]
    offen = ok(
        await api.get(URL, params={"equipment_id": linie["id"], "offen": True}, headers=werker)
    )
    assert offen["total"] == 0


async def test_report_without_downtime_and_invalid_requests(
    api: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine
) -> None:
    linie = await create_linie(api, idp)
    planer = as_role(idp, "planer")
    m = ok(await api.post(URL, json=meldung(linie, beschreibung=""), headers=planer), 201)
    assert (m["stillstand_id"], m["job_order_id"], m["beschreibung"]) == (None, None, "")

    problem(await api.post(URL, json=meldung({"id": linie["parent_id"]}), headers=planer), 422)
    problem(await api.post(URL, json=meldung({"id": str(uuid.uuid4())}), headers=planer), 422)
    problem(await api.post(URL, json=meldung(linie, titel=" "), headers=planer), 422)
    problem(await api.post(URL, json=meldung(linie), headers=as_role(idp, "qualitaet")), 403)
    problem(await api.get(f"{URL}/{uuid.uuid4()}", headers=planer), 404)

    # Direkt beheben (ohne Annahme) geht auch.
    behoben = ok(
        await api.post(
            f"{URL}/{m['id']}/behebung",
            json={"massnahme": "Not-Aus quittiert"},
            headers={**ih(idp), "If-Match": '"1"'},
        )
    )
    assert (behoben["angenommen_am"], behoben["status"]) == (None, "behoben")

    async with owner_engine.connect() as conn:
        typen = (
            (
                await conn.execute(
                    text("SELECT typ FROM event WHERE payload->>'id' = :id ORDER BY nr"),
                    {"id": m["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert typen == ["stoerung.gemeldet", "stoerung.behoben"]
