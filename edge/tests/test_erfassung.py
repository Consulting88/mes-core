# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from connector.config import EdgeConfig, TagConfig, load_config
from connector.erfassung import Erfassung, Filter
from connector.heartbeat import senden
from connector.main import KonfigurationsFehler, treiber_bauen
from connector.puffer import Puffer
from drivers.base import AddressError, DriverError, TagReading, Value

EDGE = Path(__file__).parent.parent


def tag(**kwargs: Any) -> TagConfig:
    data = {"name": "t", "driver": "d", "address": "a", "equipment": "werk1/m1", **kwargs}
    return TagConfig.model_validate(data)


def reading(value: Value, quality: str = "good") -> TagReading:
    return TagReading("a", value, quality, datetime(2026, 10, 30, 8, tzinfo=UTC))  # type: ignore[arg-type]


# --- Filter


def test_filter_deadband_and_max_interval() -> None:
    f = Filter()
    t = tag(deadband=0.5, max_interval_s=60)

    assert f.senden(t, reading(20.0), 0) is True
    assert f.senden(t, reading(20.4), 1) is False
    assert f.senden(t, reading(20.6), 2) is True
    assert f.senden(t, reading(20.6), 30) is False
    assert f.senden(t, reading(20.6), 62) is True


def test_filter_sends_quality_change_and_any_change_without_deadband() -> None:
    f = Filter()
    t = tag()

    assert f.senden(t, reading(1), 0) is True
    assert f.senden(t, reading(1), 1) is False
    assert f.senden(t, reading(2), 2) is True
    assert f.senden(t, reading(None, "bad"), 3) is True
    assert f.senden(t, reading(True), 4) is True


# --- Erfassung


class Liste:
    def __init__(self) -> None:
        self.werte: list[tuple[str, dict[str, Any]]] = []

    def anhaengen(self, topic: str, payload: bytes) -> None:
        self.werte.append((topic, json.loads(payload)))


class Wackelig:
    """Treiber, der beim zweiten Lesen ausfällt und danach wieder geht."""

    def __init__(self) -> None:
        self.lesen = 0
        self.verbinden = 0

    def validate(self, address: str) -> None:
        if address == "kaputt":
            raise AddressError("kaputt")

    async def connect(self) -> None:
        self.verbinden += 1

    async def close(self) -> None:
        return None

    async def read(self, addresses: Sequence[str]) -> list[TagReading]:
        self.lesen += 1
        if self.lesen == 2:
            raise DriverError("Kabel ab")
        return [reading(float(self.lesen)) for _ in addresses]


async def test_erfassung_reports_bad_and_reconnects() -> None:
    senke = Liste()
    driver = Wackelig()
    t = tag(unit="°C")
    erfassung = Erfassung("d", driver, [t], senke)

    assert await erfassung.einmal([t]) is True
    assert await erfassung.einmal([t]) is False
    assert await erfassung.einmal([t]) is True

    assert driver.verbinden == 2
    assert [(w["wert"], w["qualitaet"]) for _, w in senke.werte] == [
        (1.0, "good"),
        (None, "bad"),
        (3.0, "good"),
    ]
    topic, payload = senke.werte[0]
    assert topic == "werk1/m1/t"
    assert payload["einheit"] == "°C"
    assert payload["ts"] == "2026-10-30T08:00:00+00:00"


# --- Puffer


def test_puffer_keeps_order_and_survives_restart(tmp_path: Path) -> None:
    pfad = tmp_path / "puffer.sqlite"
    puffer = Puffer(pfad, max_eintraege=100)
    for i in range(5):
        puffer.anhaengen("t", str(i).encode())
    erste = puffer.naechste(2)
    puffer.bestaetigt(erste[-1].id)
    puffer.close()

    puffer = Puffer(pfad, max_eintraege=100)

    assert puffer.neu.is_set()
    assert [e.payload for e in puffer.naechste(10)] == [b"2", b"3", b"4"]
    puffer.close()


def test_puffer_drops_oldest_on_overflow(tmp_path: Path) -> None:
    puffer = Puffer(tmp_path / "p.sqlite", max_eintraege=3)
    for i in range(5):
        puffer.anhaengen("t", str(i).encode())

    assert [e.payload for e in puffer.naechste(10)] == [b"2", b"3", b"4"]
    assert puffer.verworfen == 2
    puffer.close()


class Client:
    def __init__(self, fehler_nach: int | None = None) -> None:
        self.gesendet: list[bytes] = []
        self.fehler_nach = fehler_nach

    async def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        if self.fehler_nach is not None and len(self.gesendet) >= self.fehler_nach:
            raise ConnectionError("Broker weg")
        self.gesendet.append(payload)


async def test_senden_deletes_only_after_ack(tmp_path: Path) -> None:
    puffer = Puffer(tmp_path / "p.sqlite", max_eintraege=100)
    for i in range(3):
        puffer.anhaengen("t", str(i).encode())

    with pytest.raises(ConnectionError):
        await senden(Client(fehler_nach=2), puffer)  # type: ignore[arg-type]

    # Nichts bestätigt: Beim nächsten Verbinden geht alles noch einmal raus (at least once).
    assert puffer.anzahl() == 3
    puffer.close()


# --- Konfiguration


def test_demo_and_example_configs_are_valid() -> None:
    for name in ("config.yaml", "config.demo.yaml"):
        treiber = treiber_bauen(load_config(EDGE / name))
        assert treiber


def test_treiber_bauen_collects_all_errors() -> None:
    config = EdgeConfig.model_validate(
        {
            "edge_id": "e",
            "uns_root": "werk1",
            "drivers": [
                {"id": "sim", "type": "simulator"},
                {"id": "mb", "type": "modbus", "params": {}},
            ],
            "tags": [
                {"name": "a", "driver": "sim", "address": "quatsch", "equipment": "werk1/m"},
                {"name": "b", "driver": "mb", "address": "hr:1", "equipment": "werk1/m"},
            ],
        }
    )

    with pytest.raises(KonfigurationsFehler) as exc:
        treiber_bauen(config)

    assert "Treiber mb" in str(exc.value)
    assert "Tag werk1/m/a" in str(exc.value)
