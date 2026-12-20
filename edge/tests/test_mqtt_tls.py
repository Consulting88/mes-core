# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT über TLS gegen einen Ersatz-Broker, der nur Anmeldung und ersten Status annimmt."""

import asyncio
import contextlib
import logging
import ssl
from pathlib import Path

import pytest

from connector import heartbeat
from connector.config import EdgeConfig, EdgeSettings
from connector.puffer import Puffer
from tests.tls_helpers import ca_und_server

CONNACK = b"\x20\x02\x00\x00"


async def _verbinden(tmp_path: Path, zertifikat: Path, ca: Path, dauer_s: float) -> list[bytes]:
    """Lässt den Konnektor laufen und liefert, was beim Broker entschlüsselt ankam."""
    empfangen: list[bytes] = []
    gesendet = asyncio.Event()

    async def annehmen(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        daten = await reader.read(1024)
        if daten:
            empfangen.append(daten)
            writer.write(CONNACK)
            await writer.drain()
            empfangen.append(await reader.read(1024))
            gesendet.set()
        writer.close()

    kontext = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    kontext.load_cert_chain(zertifikat)
    server = await asyncio.start_server(annehmen, "127.0.0.1", 0, ssl=kontext)
    settings = EdgeSettings(
        mqtt_host="localhost",
        mqtt_port=server.sockets[0].getsockname()[1],
        mqtt_tls=True,
        mqtt_ca_file=ca,
        health_file=tmp_path / "hb",
    )
    puffer = Puffer(tmp_path / "puffer.sqlite", 10)
    async with server:
        lauf = asyncio.create_task(
            heartbeat.run(EdgeConfig(edge_id="edge01", uns_root="werk1"), settings, puffer)
        )
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(gesendet.wait(), dauer_s)
        lauf.cancel()
        await asyncio.gather(lauf, return_exceptions=True)
    puffer.close()
    return empfangen


async def test_verbindet_ueber_tls_mit_eigener_ca(tmp_path: Path) -> None:
    ca, zertifikat = ca_und_server(tmp_path, "localhost")

    empfangen = await _verbinden(tmp_path, zertifikat, ca, 10)

    assert b"mes-edge-edge01" in empfangen[0]
    assert b"werk1/edge/edge01/status" in empfangen[1]


async def test_lehnt_fremde_ca_ab(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    _, zertifikat = ca_und_server(tmp_path, "localhost")
    (tmp_path / "fremd").mkdir()
    fremde_ca, _ = ca_und_server(tmp_path / "fremd", "localhost")

    with caplog.at_level(logging.WARNING):
        empfangen = await _verbinden(tmp_path, zertifikat, fremde_ca, 1)

    assert not empfangen
    assert "certificate verify failed" in caplog.text
