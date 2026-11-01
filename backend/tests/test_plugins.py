# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugins laden (ohne Datenbank)."""

import pytest

from app.plugins.api import EventDaten, Plugin, SchreibKontext
from app.plugins.registry import PluginLadefehler, PluginRegistry, hooks_von


class Leer(Plugin):
    name = "leer"


class Pruefer(Plugin):
    name = "pruefer"
    version = "1.2"

    async def before_write(self, ctx: SchreibKontext) -> None:
        pass

    async def on_event(self, event: EventDaten) -> None:
        pass


def fabrik() -> Plugin:
    return Pruefer()


instanz = Leer()


class OhneName(Plugin):
    pass


class FalscherName(Plugin):
    name = "Groß Geschrieben"


kein_plugin = object()


def test_hooks_are_only_the_overridden_ones() -> None:
    assert hooks_von(Leer()) == ()
    assert hooks_von(Pruefer()) == ("before_write", "on_event")


@pytest.mark.parametrize("objekt", ["Pruefer", "fabrik", "instanz"])
def test_load_class_factory_or_instance(objekt: str) -> None:
    registry = PluginRegistry.laden([f"{__name__}:{objekt}"], entry_points_laden=False)
    assert len(registry.plugins) == 1
    assert isinstance(registry.plugins[0], Plugin)


def test_load_keeps_configured_order() -> None:
    registry = PluginRegistry.laden(
        [f"{__name__}:Pruefer", f"{__name__}:Leer"], entry_points_laden=False
    )
    assert [p.name for p in registry.plugins] == ["pruefer", "leer"]
    assert [p.name for p in registry.mit_hook("on_event")] == ["pruefer"]


@pytest.mark.parametrize(
    ("pfad", "meldung"),
    [
        ("ohne_doppelpunkt", "modul:objekt"),
        ("gibt.es.nicht:x", "gibt"),
        (f"{__name__}:fehlt", "fehlt"),
        (f"{__name__}:kein_plugin", "kein Plugin"),
        (f"{__name__}:OhneName", "Plugin-Name"),
        (f"{__name__}:FalscherName", "Plugin-Name"),
    ],
)
def test_invalid_configuration_fails_fast(pfad: str, meldung: str) -> None:
    with pytest.raises(PluginLadefehler, match=meldung):
        PluginRegistry.laden([pfad], entry_points_laden=False)


def test_duplicate_names_are_rejected() -> None:
    with pytest.raises(PluginLadefehler, match="mehrfach: leer"):
        PluginRegistry([Leer(), Leer()])


def test_api_names_the_core_version() -> None:
    from app import __version__
    from app.plugins import api

    assert __version__ == api.CORE_VERSION
    assert "CORE_VERSION" in api.__all__
