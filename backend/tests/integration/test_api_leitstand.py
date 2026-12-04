# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitstand: einplanen, umsortieren, verschieben, ausplanen, Terminierung, Terminal-Reihenfolge."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient

from tests.auth_helpers import TestIdp
from tests.integration.api_helpers import create_linie, create_material, if_match, ok, problem
from tests.integration.conftest import as_role, unique

LEITSTAND = "/api/v1/leitstand"
AUFTRAEGE = "/api/v1/auftraege"


async def _material(api: AsyncClient, idp: TestIdp, leistung: str | None = "100") -> dict[str, Any]:
    """Material mit freigegebener Rezeptur und Ideal-Leistung (Einheiten je Stunde)."""
    planer = as_role(idp, "planer")
    material = await create_material(api, idp)
    created = await api.post(
        "/api/v1/rezepturen",
        json={
            "material_id": material["id"],
            "bezeichnung": "Standard",
            **({"ideal_leistung_je_h": leistung} if leistung else {}),
        },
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
    ok(filled)
    ok(
        await api.post(
            f"/api/v1/rezepturen/{rezeptur['id']}/freigeben",
            headers={**as_role(idp, "qualitaet"), **if_match(filled)},
        )
    )
    return material


async def _auftrag(
    api: AsyncClient,
    idp: TestIdp,
    material: dict[str, Any],
    menge: str,
    *,
    linie: dict[str, Any] | None = None,
    termin: datetime | None = None,
    freigeben: bool = False,
) -> dict[str, Any]:
    planer = as_role(idp, "planer")
    erp_nr = unique("L")
    zeile: dict[str, Any] = {
        "erp_nr": erp_nr,
        "material": material["nummer"],
        "menge": menge,
        "einheit": "kg",
    }
    if linie:
        zeile["linie"] = linie["uns_pfad"]
    if termin:
        zeile["termin"] = termin.isoformat()
    ok(await api.post(f"{AUFTRAEGE}/import", json={"zeilen": [zeile]}, headers=planer))
    auftrag: dict[str, Any] = ok(
        await api.get(AUFTRAEGE, params={"suche": erp_nr}, headers=planer)
    )["items"][0]
    if freigeben:
        auftrag = ok(
            await api.post(
                f"{AUFTRAEGE}/{auftrag['id']}/freigeben",
                headers={**planer, "If-Match": f'"{auftrag["version"]}"'},
            )
        )
    return auftrag


async def _leitstand(api: AsyncClient, idp: TestIdp) -> dict[str, Any]:
    return ok(await api.get(LEITSTAND, headers=as_role(idp, "planer")))


def _linie(stand: dict[str, Any], linie: dict[str, Any]) -> dict[str, Any]:
    gefunden: dict[str, Any] = next(
        li for li in stand["linien"] if li["equipment_id"] == linie["id"]
    )
    return gefunden


def _nummern(karten: list[dict[str, Any]]) -> list[str]:
    return [k["auftrag"]["erp_nr"] for k in karten]


def _zeit(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


async def _reihenfolge(
    api: AsyncClient,
    idp: TestIdp,
    linie: dict[str, Any],
    *karten: dict[str, Any],
    rolle: str = "planer",
) -> Any:
    return await api.post(
        f"{LEITSTAND}/linien/{linie['id']}/reihenfolge",
        json={"auftraege": [{"id": k["id"], "version": k["version"]} for k in karten]},
        headers=as_role(idp, rolle),
    )


def _auftraege(stand: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Alle Aufträge des Leitstands nach ID (aktuelle Versionen)."""
    alle = [k for li in stand["linien"] for k in li["warteschlange"]] + stand["nicht_eingeplant"]
    return {k["auftrag"]["id"]: k["auftrag"] for k in alle}


async def test_plan_reorder_move_and_schedule(api: AsyncClient, idp: TestIdp) -> None:
    a, b = await create_linie(api, idp), await create_linie(api, idp)
    material = await _material(api, idp)
    vorbei = datetime.now(UTC) - timedelta(days=1)
    o1 = await _auftrag(api, idp, material, "300", linie=a)
    o2 = await _auftrag(api, idp, material, "100")
    o3 = await _auftrag(api, idp, material, "200", linie=a, termin=vorbei, freigeben=True)

    stand = await _leitstand(api, idp)
    assert _nummern(_linie(stand, a)["warteschlange"]) == [o3["erp_nr"], o1["erp_nr"]]
    assert o2["erp_nr"] in _nummern(stand["nicht_eingeplant"])
    assert _linie(stand, b)["warteschlange"] == []

    # Umsortieren und o2 dazuholen.
    stand = ok(await _reihenfolge(api, idp, a, o3, o2, o1))
    schlange = _linie(stand, a)["warteschlange"]
    assert _nummern(schlange) == [o3["erp_nr"], o2["erp_nr"], o1["erp_nr"]]
    assert o2["erp_nr"] not in _nummern(stand["nicht_eingeplant"])
    # 24/7-Schichtmodell (Standard): 200, 100, 300 kg bei 100 kg/h = 2 h, 1 h, 3 h am Stück.
    dauern = [_zeit(k["plan_ende"]) - _zeit(k["plan_start"]) for k in schlange]
    assert dauern == [timedelta(hours=2), timedelta(hours=1), timedelta(hours=3)]
    assert [k["plan_start"] for k in schlange[1:]] == [k["plan_ende"] for k in schlange[:-1]]
    assert abs(_zeit(schlange[0]["plan_start"]) - _zeit(stand["jetzt"])) < timedelta(seconds=1)
    assert [k["gefaehrdet"] for k in schlange] == [True, False, False]
    assert all(k["terminiert"] for k in schlange)

    # Veraltete Ansicht: Version oder fehlender Auftrag.
    problem(await _reihenfolge(api, idp, a, o3, o2, o1), 412)
    aktuell = _auftraege(stand)
    fehlt = problem(await _reihenfolge(api, idp, a, aktuell[o1["id"]]), 409)
    assert o3["erp_nr"] in fehlt["detail"]

    # o1 auf Linie B verschieben; die Lücke auf A ist egal.
    stand = ok(await _reihenfolge(api, idp, b, aktuell[o1["id"]]))
    assert _nummern(_linie(stand, a)["warteschlange"]) == [o3["erp_nr"], o2["erp_nr"]]
    assert _nummern(_linie(stand, b)["warteschlange"]) == [o1["erp_nr"]]
    assert _linie(stand, b)["warteschlange"][0]["auftrag"]["linie"] == b["uns_pfad"]

    # Ausplanen
    o2_neu = _auftraege(stand)[o2["id"]]
    stand = ok(
        await api.post(
            f"{LEITSTAND}/auftraege/{o2['id']}/ausplanen",
            headers={**as_role(idp, "planer"), "If-Match": f'"{o2_neu["version"]}"'},
        )
    )
    assert _nummern(_linie(stand, a)["warteschlange"]) == [o3["erp_nr"]]
    karte = next(k for k in stand["nicht_eingeplant"] if k["auftrag"]["id"] == o2["id"])
    assert (karte["auftrag"]["linie"], karte["plan_start"]) == (None, None)


async def test_invalid_requests(api: AsyncClient, idp: TestIdp) -> None:
    linie = await create_linie(api, idp)
    material = await _material(api, idp)
    o = await _auftrag(api, idp, material, "10")

    problem(await _reihenfolge(api, idp, linie, o, rolle="werker"), 403)
    problem(await _reihenfolge(api, idp, linie, o, o), 422)
    werk = ok(
        await api.get(f"/api/v1/equipment/{linie['parent_id']}", headers=as_role(idp, "planer"))
    )
    problem(await _reihenfolge(api, idp, werk, o), 422)
    problem(await _reihenfolge(api, idp, {"id": str(uuid.uuid4())}, o), 422)
    unbekannt = {"id": str(uuid.uuid4()), "version": 1}
    problem(await _reihenfolge(api, idp, linie, unbekannt), 404)
    problem(
        await api.post(
            f"{LEITSTAND}/auftraege/{o['id']}/ausplanen", headers=as_role(idp, "planer")
        ),
        428,
    )


async def test_running_order_stays_first_and_counts_remaining(
    api: AsyncClient, idp: TestIdp
) -> None:
    linie = await create_linie(api, idp)
    material = await _material(api, idp)
    laeuft = await _auftrag(api, idp, material, "100", linie=linie, freigeben=True)
    danach = await _auftrag(api, idp, material, "100", linie=linie)
    werker = as_role(idp, "werker")
    ok(
        await api.post(
            f"{AUFTRAEGE}/{laeuft['id']}/starten",
            json={"equipment_id": linie["id"]},
            headers={**werker, "If-Match": f'"{laeuft["version"]}"'},
        )
    )
    ok(
        await api.post(
            f"{AUFTRAEGE}/{laeuft['id']}/buchungen",
            json={"id": str(uuid.uuid4()), "menge": "50"},
            headers=werker,
        )
    )

    li = _linie(await _leitstand(api, idp), linie)
    aktiv = li["aktiv"]
    assert (aktiv["auftrag"]["erp_nr"], aktiv["istmenge"]) == (laeuft["erp_nr"], "50")
    assert _zeit(aktiv["plan_ende"]) - _zeit(aktiv["plan_start"]) == timedelta(minutes=30)
    assert _nummern(li["warteschlange"]) == [danach["erp_nr"]]
    assert li["warteschlange"][0]["plan_start"] == aktiv["plan_ende"]

    gestartet = ok(await api.get(f"{AUFTRAEGE}/{laeuft['id']}", headers=werker))
    nicht = problem(await _reihenfolge(api, idp, linie, gestartet, danach), 422)
    assert "laufend" in nicht["detail"]


async def test_without_ideal_rate_nothing_after_is_scheduled(
    api: AsyncClient, idp: TestIdp
) -> None:
    linie = await create_linie(api, idp)
    ohne = await _auftrag(api, idp, await _material(api, idp, None), "10", linie=linie)
    mit = await _auftrag(api, idp, await _material(api, idp), "10", linie=linie)
    stand = ok(await _reihenfolge(api, idp, linie, ohne, mit))
    karten = _linie(stand, linie)["warteschlange"]
    assert [(k["terminiert"], k["plan_ende"]) for k in karten] == [(False, None), (False, None)]


async def test_terminal_shows_released_orders_in_planned_sequence(
    api: AsyncClient, idp: TestIdp
) -> None:
    linie = await create_linie(api, idp)
    material = await _material(api, idp)
    frueh = datetime.now(UTC) + timedelta(days=1)
    erster = await _auftrag(api, idp, material, "10", linie=linie, termin=frueh, freigeben=True)
    zweiter = await _auftrag(
        api, idp, material, "10", linie=linie, termin=frueh + timedelta(days=1), freigeben=True
    )
    terminal = f"/api/v1/terminal/linien/{linie['id']}/auftraege"
    werker = as_role(idp, "werker")
    eigene = [
        a["erp_nr"]
        for a in ok_list(await api.get(terminal, headers=werker))
        if a["equipment_id"] == linie["id"]
    ]
    assert eigene == [erster["erp_nr"], zweiter["erp_nr"]]

    ok(await _reihenfolge(api, idp, linie, zweiter, erster))
    eigene = [
        a["erp_nr"]
        for a in ok_list(await api.get(terminal, headers=werker))
        if a["equipment_id"] == linie["id"]
    ]
    assert eigene == [zweiter["erp_nr"], erster["erp_nr"]]


async def test_erp_import_keeps_the_planned_line(api: AsyncClient, idp: TestIdp) -> None:
    a, b = await create_linie(api, idp), await create_linie(api, idp)
    material = await _material(api, idp)
    auftrag = await _auftrag(api, idp, material, "10", linie=a)
    ok(await _reihenfolge(api, idp, b, auftrag))

    zeile = {
        "erp_nr": auftrag["erp_nr"],
        "material": material["nummer"],
        "menge": "20",
        "einheit": "kg",
        "linie": a["uns_pfad"],
    }
    bericht = ok(
        await api.post(
            f"{AUFTRAEGE}/import", json={"zeilen": [zeile]}, headers=as_role(idp, "planer")
        )
    )
    assert bericht["zeilen"][0]["meldung"] == "geändert: sollmenge"
    nachher = ok(await api.get(f"{AUFTRAEGE}/{auftrag['id']}", headers=as_role(idp, "planer")))
    assert (nachher["sollmenge"], nachher["equipment_id"]) == ("20", b["id"])


def ok_list(response: Any) -> list[dict[str, Any]]:
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body
