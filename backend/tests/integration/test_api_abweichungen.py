# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abweichungen: melden, automatisch aus Prüfung und Sollwert, bewerten, abschließen, Sperre."""

import re
import uuid
from typing import Any

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import (
    abweichungen_abschliessen,
    create_linie,
    create_material,
    if_match,
    ok,
    problem,
)
from tests.integration.conftest import as_role, unique
from tests.integration.test_api_chargen import beenden, wareneingang

ABW = "/api/v1/abweichungen"
AUFTRAEGE = "/api/v1/auftraege"
CHARGEN = "/api/v1/chargen"


def meldung(**felder: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "titel": "Mischer verliert Öl",
        "beschreibung": "Tropfen an der Wellendichtung",
        **felder,
    }


async def _auftrag_mit_sollwert(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    """Gestarteter Auftrag eines chargenpflichtigen Erzeugnisses; Schritt 1: Temperatur 70–80."""
    planer = as_role(idp, "planer")
    erzeugnis = await create_material(api, idp, chargenpflichtig=True)
    created = await api.post(
        "/api/v1/rezepturen",
        json={"material_id": erzeugnis["id"], "bezeichnung": "Standard"},
        headers=planer,
    )
    rezeptur = ok(created, 201)
    filled = await api.put(
        f"/api/v1/rezepturen/{rezeptur['id']}/inhalt",
        json={
            "schritte": [
                {
                    "bezeichnung": "Aufheizen",
                    "quittierpflicht": True,
                    "sollparameter": [
                        {
                            "name": "Temperatur",
                            "sollwert": "75",
                            "einheit": "°C",
                            "toleranz_min": "70",
                            "toleranz_max": "80",
                        }
                    ],
                }
            ],
            "stueckliste": [{"material_id": erzeugnis["id"], "rolle": "erzeugnis", "menge": "50"}],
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
    linie = await create_linie(api, idp)
    erp_nr = unique("A")
    zeile = {"erp_nr": erp_nr, "material": erzeugnis["nummer"], "menge": "100", "einheit": "kg"}
    ok(await api.post(f"{AUFTRAEGE}/import", json={"zeilen": [zeile]}, headers=planer))
    auftrag = ok(await api.get(AUFTRAEGE, params={"suche": erp_nr}, headers=planer))["items"][0]
    auftrag = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/freigeben",
            headers={**planer, "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    state = ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/starten",
            json={"equipment_id": linie["id"]},
            headers={**as_role(idp, "werker"), "If-Match": f'"{auftrag["version"]}"'},
        )
    )
    return {**state, "linie": linie}


async def test_report_assess_and_close(api: AsyncClient, idp: TestIdp) -> None:
    werker = as_role(idp, "werker", "max.muster")
    qs = as_role(idp, "qualitaet")
    state = await _auftrag_mit_sollwert(api, idp)
    auftrag = state["auftrag"]

    body = meldung(job_order_id=auftrag["id"])
    erste = await api.post(ABW, json=body, headers=werker)
    a = ok(erste, 201)
    assert re.fullmatch(r"ABW-\d{4}-\d{4,}", a["nummer"])
    assert (a["status"], a["quelle"], a["klasse"]) == ("offen", "manuell", None)
    assert (a["erp_nr"], a["equipment_id"]) == (auftrag["erp_nr"], state["linie"]["id"])
    assert (a["gemeldet_von"], a["equipment"]) == ("max.muster", state["linie"]["bezeichnung"])
    assert erste.headers["ETag"] == '"1"'

    # Idempotent: dieselbe Meldung noch einmal legt nichts doppelt an.
    assert ok(await api.post(ABW, json=body, headers=werker), 201)["nummer"] == a["nummer"]
    anders = problem(await api.post(ABW, json={**body, "titel": "Anders"}, headers=werker), 409)
    assert "bereits" in anders["detail"]

    # Fortlaufende Nummer; Planer dürfen melden, Werker nicht bewerten.
    zweite = ok(await api.post(ABW, json=meldung(), headers=as_role(idp, "planer")), 201)
    assert int(zweite["nummer"].rsplit("-", 1)[1]) == int(a["nummer"].rsplit("-", 1)[1]) + 1
    url = f"{ABW}/{a['id']}"
    problem(
        await api.patch(url, json={"klasse": "gering"}, headers={**werker, "If-Match": '"1"'}),
        403,
    )
    problem(await api.patch(url, json={"klasse": "gering"}, headers=qs), 428)

    bewertet = await api.patch(
        url,
        json={"klasse": "bedeutend", "ursache": " Dichtung verschlissen "},
        headers={**qs, "If-Match": '"1"'},
    )
    b = ok(bewertet)
    assert (b["status"], b["klasse"], b["ursache"], b["version"]) == (
        "in_bearbeitung",
        "bedeutend",
        "Dichtung verschlissen",
        2,
    )
    problem(await api.patch(url, json={"massnahme": "x"}, headers={**qs, "If-Match": '"1"'}), 412)

    unvollstaendig = await api.post(
        f"{url}/abschluss",
        json={"klasse": "bedeutend", "ursache": "Dichtung", "massnahme": " "},
        headers={**qs, **if_match(bewertet)},
    )
    problem(unvollstaendig, 422)
    abgeschlossen = ok(
        await api.post(
            f"{url}/abschluss",
            json={"klasse": "gering", "ursache": "Dichtung", "massnahme": "Getauscht"},
            headers={**qs, **if_match(bewertet)},
        )
    )
    assert (abgeschlossen["status"], abgeschlossen["abgeschlossen_von"]) == (
        "abgeschlossen",
        "test-qualitaet",
    )
    assert abgeschlossen["abgeschlossen_am"] is not None
    nochmal = problem(
        await api.patch(url, json={"klasse": "kritisch"}, headers={**qs, "If-Match": '"3"'}), 409
    )
    assert nochmal["title"] == "Abweichung abgeschlossen"

    offen = ok(
        await api.get(
            ABW,
            params={"auftrag_id": auftrag["id"], "status": ["offen", "in_bearbeitung"]},
            headers=werker,
        )
    )
    assert offen["total"] == 0
    alle = ok(await api.get(ABW, params={"auftrag_id": auftrag["id"]}, headers=werker))
    assert [x["nummer"] for x in alle["items"]] == [a["nummer"]]
    assert ok(await api.get(ABW, params={"klasse": "gering"}, headers=werker))["total"] >= 1


async def test_invalid_references_and_input(api: AsyncClient, idp: TestIdp) -> None:
    werker = as_role(idp, "werker")
    problem(await api.post(ABW, json=meldung(lot_id=str(uuid.uuid4())), headers=werker), 422)
    problem(await api.post(ABW, json=meldung(job_order_id=str(uuid.uuid4())), headers=werker), 422)
    problem(await api.post(ABW, json=meldung(titel=" "), headers=werker), 422)
    problem(await api.get(f"{ABW}/{uuid.uuid4()}", headers=werker), 404)
    problem(await api.get(ABW, params={"charge_id": str(uuid.uuid4())}, headers=werker), 404)
    problem(await api.post(ABW, json=meldung(), headers=as_role(idp, "erp_import")), 403)


async def test_out_of_tolerance_step_blocks_product_lot(api: AsyncClient, idp: TestIdp) -> None:
    werker = as_role(idp, "werker", "max.muster")
    state = await _auftrag_mit_sollwert(api, idp)
    auftrag = state["auftrag"]
    erzeugnis = state["chargen"]["erzeugnis"]

    ok(
        await api.post(
            f"{AUFTRAEGE}/{auftrag['id']}/schritte/1/quittieren",
            json={"istwerte": {"Temperatur": "85.0"}, "kommentar": "Heizung überschwingt"},
            headers=werker,
        )
    )
    liste = ok(await api.get(ABW, params={"charge_id": erzeugnis["id"]}, headers=werker))
    assert liste["total"] == 1
    a = liste["items"][0]
    assert (a["quelle"], a["schritt"], a["erp_nr"], a["lot_id"]) == (
        "sollwert",
        1,
        auftrag["erp_nr"],
        None,
    )
    assert a["titel"] == "Schritt 1 außerhalb der Toleranz: Temperatur"
    assert a["beschreibung"] == "Heizung überschwingt\n\nTemperatur: 85 (Toleranz 70 – 80 °C)"

    await beenden(api, idp, state)
    lot = ok(await api.get(f"{CHARGEN}/{erzeugnis['id']}", headers=werker))
    assert lot["offene_abweichungen"] == 1
    qs = {**as_role(idp, "qualitaet"), "If-Match": f'"{lot["version"]}"'}
    freigabe = {"status": "frei", "kommentar": "QS-Entscheid"}
    gesperrt = problem(
        await api.post(f"{CHARGEN}/{erzeugnis['id']}/status", json=freigabe, headers=qs), 409
    )
    assert a["nummer"] in gesperrt["detail"]
    assert await abweichungen_abschliessen(api, idp, erzeugnis["id"]) == [a["nummer"]]
    frei = ok(await api.post(f"{CHARGEN}/{erzeugnis['id']}/status", json=freigabe, headers=qs))
    assert (frei["status"], frei["offene_abweichungen"]) == ("frei", 0)


async def test_failed_inspection_reports_deviation(api: AsyncClient, idp: TestIdp) -> None:
    qs = as_role(idp, "qualitaet")
    zucker = await create_material(api, idp, chargenpflichtig=True)
    ok(
        await api.post(
            "/api/v1/pruefplaene",
            json={
                "material_id": zucker["id"],
                "anlass": "wareneingang",
                "bezeichnung": "WE",
                "merkmale": [
                    {"name": "Feuchte", "art": "quantitativ", "einheit": "%", "toleranz_max": "6"},
                    {"name": "Optik", "art": "attributiv", "stichprobe": 10},
                ],
            },
            headers=qs,
        ),
        201,
    )
    lot = await wareneingang(api, idp, zucker, "100")
    pruefung = {
        "id": str(uuid.uuid4()),
        "merkmale": [
            {"name": "Feuchte", "werte": ["6.5"]},
            {"name": "Optik", "fehlerhaft": 3},
        ],
        "kommentar": "Sack beschädigt",
    }
    ok(await api.post(f"{CHARGEN}/{lot['id']}/pruefungen", json=pruefung, headers=qs))
    liste = ok(await api.get(ABW, params={"charge_id": lot["id"]}, headers=qs))
    assert liste["total"] == 1
    a = liste["items"][0]
    assert (a["quelle"], a["pruefung_id"], a["chargennr"], a["job_order_id"]) == (
        "pruefung",
        pruefung["id"],
        lot["chargennr"],
        None,
    )
    assert a["titel"] == f"Prüfung n. i. O. ({zucker['nummer']}): Feuchte, Optik"
    assert a["beschreibung"] == (
        "Sack beschädigt\n\nFeuchte: 6.5 (Toleranz ≤ 6 %)\nOptik: 3 von 10 fehlerhaft"
    )
    # Wiederholte Übermittlung derselben Prüfung meldet nicht doppelt.
    ok(await api.post(f"{CHARGEN}/{lot['id']}/pruefungen", json=pruefung, headers=qs))
    assert ok(await api.get(ABW, params={"charge_id": lot["id"]}, headers=qs))["total"] == 1


async def test_events_and_change_log(
    api: AsyncClient, idp: TestIdp, owner_engine: AsyncEngine
) -> None:
    qs = as_role(idp, "qualitaet")
    a = ok(await api.post(ABW, json=meldung(), headers=qs), 201)
    ok(
        await api.post(
            f"{ABW}/{a['id']}/abschluss",
            json={"klasse": "kritisch", "ursache": "U", "massnahme": "M"},
            headers={**qs, "If-Match": '"1"'},
        )
    )
    async with owner_engine.connect() as conn:
        typen = (
            (
                await conn.execute(
                    text("SELECT typ FROM event WHERE payload->>'id' = :id ORDER BY nr"),
                    {"id": a["id"]},
                )
            )
            .scalars()
            .all()
        )
        log = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM change_log WHERE tabelle = 'abweichung' "
                    "AND datensatz_id = :id"
                ),
                {"id": a["id"]},
            )
        ).scalar_one()
    assert typen == ["abweichung.gemeldet", "abweichung.abgeschlossen"]
    assert log == 2
