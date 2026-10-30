# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OPC UA und Modbus gegen echte Server der jeweiligen Bibliothek (im Testprozess)."""

import asyncio
import socket
import struct
from collections.abc import AsyncIterator

import pytest
from asyncua.server.server import Server
from pymodbus.datastore import (
    ModbusDeviceContext,
    ModbusSequentialDataBlock,
    ModbusServerContext,
)
from pymodbus.server import ModbusTcpServer

from drivers.base import DriverError
from drivers.modbus import ModbusDriver, ModbusParams
from drivers.opcua import OpcUaDriver, OpcUaParams


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# --- OPC UA


@pytest.fixture
async def opcua_server() -> AsyncIterator[str]:
    endpoint = f"opc.tcp://127.0.0.1:{freier_port()}/mes/"
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    ns = await server.register_namespace("urn:mes:test")
    mischer = await server.nodes.objects.add_object(f"ns={ns};s=Mischer1", "Mischer1")
    await mischer.add_variable(f"ns={ns};s=Mischer1.Temperatur", "Temperatur", 23.5)
    await mischer.add_variable(f"ns={ns};s=Mischer1.Laeuft", "Laeuft", True)
    async with server:
        yield endpoint


async def test_opcua_reads_values(opcua_server: str) -> None:
    driver = OpcUaDriver(OpcUaParams(endpoint=opcua_server))
    await driver.connect()

    temperatur, laeuft, fehlt = await driver.read(
        ["ns=2;s=Mischer1.Temperatur", "ns=2;s=Mischer1.Laeuft", "ns=2;s=GibtEsNicht"]
    )
    await driver.close()

    assert (temperatur.value, temperatur.quality) == (23.5, "good")
    assert temperatur.timestamp.tzinfo is not None
    assert laeuft.value is True
    assert (fehlt.value, fehlt.quality) == (None, "bad")


async def test_opcua_unreachable() -> None:
    driver = OpcUaDriver(OpcUaParams(endpoint=f"opc.tcp://127.0.0.1:{freier_port()}", timeout_s=1))

    with pytest.raises(DriverError):
        await driver.connect()


# --- Modbus TCP


@pytest.fixture
async def modbus_server() -> AsyncIterator[int]:
    port = freier_port()
    hi, lo = struct.unpack(">HH", struct.pack(">f", 61.25))
    register = [0] * 200
    register[100:102] = [hi, lo]
    register[10] = struct.unpack(">H", struct.pack(">h", -235))[0]
    # Datenblöcke beginnen bei 1: Register n liegt im Block an Adresse n + 1 (pymodbus-Konvention).
    holding = ModbusSequentialDataBlock(1, register)
    device = ModbusDeviceContext(
        hr=holding,
        ir=ModbusSequentialDataBlock(1, [7] * 20),
        co=ModbusSequentialDataBlock(1, [True] * 20),
        di=ModbusSequentialDataBlock(1, [False] * 20),
    )
    server = ModbusTcpServer(
        ModbusServerContext(devices=device, single=True), address=("127.0.0.1", port)
    )
    task = asyncio.create_task(server.serve_forever())
    await asyncio.sleep(0.2)
    yield port
    await server.shutdown()
    task.cancel()


async def test_modbus_reads_types(modbus_server: int) -> None:
    driver = ModbusDriver(ModbusParams(host="127.0.0.1", port=modbus_server))
    await driver.connect()

    werte = await driver.read(["hr:100:float32", "hr:10:int16*0.1", "ir:3", "coil:1", "di:1"])
    driver.client.close()

    assert [w.value for w in werte] == [61.25, pytest.approx(-23.5), 7, True, False]
    assert {w.quality for w in werte} == {"good"}


async def test_modbus_unreachable() -> None:
    driver = ModbusDriver(ModbusParams(host="127.0.0.1", port=freier_port(), timeout_s=0.5))

    with pytest.raises(DriverError):
        await driver.connect()
