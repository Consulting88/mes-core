# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MQTT über TLS gegen einen Ersatz-Broker, der nur die Anmeldung beantwortet."""

import asyncio
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiomqtt
import pytest

from app.config import Settings
from app.events.mqtt import mqtt_probe
from tests.tls_helpers import ca_und_server

CONNACK = b"\x20\x02\x00\x00"


@asynccontextmanager
async def broker(zertifikat: Path) -> AsyncIterator[int]:
    """TLS-Server auf 127.0.0.1; liefert den Port."""

    async def annehmen(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if await reader.read(1024):
            writer.write(CONNACK)
            await writer.drain()
            await reader.read()
        writer.close()

    kontext = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    kontext.load_cert_chain(zertifikat)
    server = await asyncio.start_server(annehmen, "127.0.0.1", 0, ssl=kontext)
    async with server:
        yield server.sockets[0].getsockname()[1]


def _settings(settings: Settings, port: int, **werte: object) -> Settings:
    return settings.model_copy(update={"mqtt_host": "localhost", "mqtt_port": port, **werte})


async def test_verbindet_ueber_tls_mit_eigener_ca(settings: Settings, tmp_path: Path) -> None:
    ca, zertifikat = ca_und_server(tmp_path, "localhost")
    async with broker(zertifikat) as port:
        await mqtt_probe(_settings(settings, port, mqtt_tls=True, mqtt_ca_datei=ca))()


async def test_lehnt_fremde_ca_ab(settings: Settings, tmp_path: Path) -> None:
    _, zertifikat = ca_und_server(tmp_path, "localhost")
    (tmp_path / "fremd").mkdir()
    fremde_ca, _ = ca_und_server(tmp_path / "fremd", "localhost")
    async with broker(zertifikat) as port:
        with pytest.raises(aiomqtt.MqttError, match="certificate verify failed"):
            await mqtt_probe(_settings(settings, port, mqtt_tls=True, mqtt_ca_datei=fremde_ca))()


async def test_lehnt_falschen_hostnamen_ab(settings: Settings, tmp_path: Path) -> None:
    ca, zertifikat = ca_und_server(tmp_path, "anderer-server.example")
    async with broker(zertifikat) as port:
        with pytest.raises(aiomqtt.MqttError, match="Hostname mismatch"):
            await mqtt_probe(_settings(settings, port, mqtt_tls=True, mqtt_ca_datei=ca))()
