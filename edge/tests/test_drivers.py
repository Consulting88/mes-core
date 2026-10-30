# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest

from drivers import create_driver
from drivers.base import AddressError, DriverError
from drivers.modbus import parse as parse_modbus
from drivers.scales import ScaleDriver, ScaleParams
from drivers.scales.mettler_sics import MettlerSics
from drivers.scales.sartorius_sbi import SartoriusSbi
from drivers.serial import SerialDriver, SerialParams, parse_number
from drivers.simulator import SimulatorDriver

# --- Simulator


class Uhr:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


async def test_simulator_values() -> None:
    uhr = Uhr()
    sim = SimulatorDriver(clock=uhr)
    uhr.t = 15.0
    werte = await sim.read(
        [
            "konstant?wert=42",
            "sinus?min=0&max=10&periode_s=60",
            "rampe?min=0&max=100&dauer_s=60",
            "zaehler?rate=2",
            "wechsel?periode_s=60",
        ]
    )

    assert [w.value for w in werte] == [42.0, 10.0, 25.0, 30, True]
    assert {w.quality for w in werte} == {"good"}


async def test_simulator_scale_cycle() -> None:
    uhr = Uhr()
    sim = SimulatorDriver(clock=uhr)
    address = "waage?ziel=50&dauer_s=20&halten_s=10"

    uhr.t = 10.0
    (fuellen,) = await sim.read([address])
    uhr.t = 25.0
    (stabil,) = await sim.read([address])
    uhr.t = 35.0
    (leer,) = await sim.read([address])

    assert (fuellen.value, fuellen.quality) == (25.0, "uncertain")
    assert (stabil.value, stabil.quality) == (50.0, "good")
    assert (leer.value, leer.quality) == (0.0, "good")


@pytest.mark.parametrize("address", ["gibtsnicht", "sinus?min=abc", "sinus?min"])
def test_simulator_rejects_invalid_address(address: str) -> None:
    with pytest.raises(AddressError):
        SimulatorDriver().validate(address)


# --- Modbus-Adressen


def test_modbus_address() -> None:
    a = parse_modbus("ir:5:int16*0.1")

    assert (a.bereich, a.register, a.typ, a.faktor) == ("ir", 5, "int16", 0.1)
    assert parse_modbus("hr:100").typ == "uint16"


@pytest.mark.parametrize("address", ["hr", "xx:1", "hr:1:int8", "coil:1:float32", "di:2*2"])
def test_modbus_rejects_invalid_address(address: str) -> None:
    with pytest.raises(AddressError):
        parse_modbus(address)


# --- Waagenprotokolle


@pytest.mark.parametrize(
    ("raw", "erwartet"),
    [
        (b"S S      100.00 kg", (100.0, "kg", "good")),
        (b"S D       99.80 kg", (99.8, "kg", "uncertain")),
        (b"S S     -0.12 g", (-0.12, "g", "good")),
        (b"S I", (None, "", "bad")),
        (b"S +", (None, "", "bad")),
        (b"ES", (None, "", "bad")),
    ],
)
def test_mettler_sics(raw: bytes, erwartet: tuple[float | None, str, str]) -> None:
    w = MettlerSics().parse(raw)

    assert (w.value, w.unit, w.quality) == erwartet


@pytest.mark.parametrize(
    ("raw", "erwartet"),
    [
        (b"+    123.45 g  ", (123.45, "g", "good")),
        (b"N     +    123.45 kg ", (123.45, "kg", "good")),
        (b"-      0.50 kg ", (-0.5, "kg", "good")),
        (b"+    120.10    ", (120.1, "", "uncertain")),
        (b"     High      ", (None, "", "bad")),
    ],
)
def test_sartorius_sbi(raw: bytes, erwartet: tuple[float | None, str, str]) -> None:
    w = SartoriusSbi().parse(raw)

    assert (w.value, w.unit, w.quality) == erwartet


def test_parse_number() -> None:
    assert parse_number(b"T=  23,5 C") == 23.5
    assert parse_number(b"ERR") is None


# --- Serielle Geräte über einen Seriell-Ethernet-Wandler (tcp://), hier ein Fake-Gerät

Antwort = Callable[[bytes], bytes | None]


@pytest.fixture
async def geraet() -> AsyncIterator[Callable[[Antwort], asyncio.Future[str]]]:
    servers: list[asyncio.Server] = []

    def starten(antwort: Antwort) -> asyncio.Future[str]:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            while line := await reader.readline():
                reply = antwort(line.rstrip(b"\r\n"))
                if reply is not None:
                    writer.write(reply + b"\r\n")
                    await writer.drain()
            writer.close()

        async def start() -> str:
            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            servers.append(server)
            port = server.sockets[0].getsockname()[1]
            return f"tcp://127.0.0.1:{port}"

        return asyncio.ensure_future(start())

    yield starten
    for server in servers:
        server.close()


async def test_mettler_scale_over_tcp(
    geraet: Callable[[Antwort], asyncio.Future[str]],
) -> None:
    port = await geraet(lambda cmd: b"S S      50.02 kg" if cmd == b"S" else b"S D  49.10 kg")
    waage = ScaleDriver(ScaleParams(port=port, unit="kg"), MettlerSics())
    await waage.connect()

    stabil, sofort = await waage.read(["S", "SI"])
    await waage.close()

    assert (stabil.value, stabil.quality) == (50.02, "good")
    assert (sofort.value, sofort.quality) == (49.1, "uncertain")


async def test_scale_rejects_wrong_unit(geraet: Callable[[Antwort], asyncio.Future[str]]) -> None:
    port = await geraet(lambda _: b"S S   50020 g")
    waage = ScaleDriver(ScaleParams(port=port, unit="kg"), MettlerSics())
    await waage.connect()

    (wert,) = await waage.read(["SI"])
    await waage.close()

    assert (wert.value, wert.quality) == (None, "bad")


async def test_serial_timeout_raises_driver_error(
    geraet: Callable[[Antwort], asyncio.Future[str]],
) -> None:
    port = await geraet(lambda _: None)
    driver = SerialDriver(SerialParams(port=port, timeout_s=0.2))
    await driver.connect()

    with pytest.raises(DriverError):
        await driver.read(["READ"])


async def test_serial_unreachable_raises_driver_error() -> None:
    driver = SerialDriver(SerialParams(port="tcp://127.0.0.1:1", timeout_s=0.5))

    with pytest.raises(DriverError):
        await driver.connect()


# --- Fabrik


def test_create_driver_validates_params() -> None:
    with pytest.raises(ValueError, match="endpoint"):
        create_driver("opcua", {"endpoint": "http://falsch"})
    with pytest.raises(ValueError, match="nicht unterstützt"):
        create_driver("mqtt", {})
