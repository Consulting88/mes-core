# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugins laden und die Schreib-Hooks in der Unit of Work ausführen."""

import importlib
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.db.models import Event
from app.domain.permissions import Principal
from app.plugins.typen import (
    AKTUELLE_SIGNATUR,
    NAME,
    SEITEN_PFAD,
    Aenderung,
    EventDaten,
    NachSchreibKontext,
    Plugin,
    SchreibKontext,
)
from app.services.errors import PluginAbgelehnt

logger = logging.getLogger(__name__)

ENTRY_POINT_GRUPPE = "mes_core.plugins"
INFO_SCHLUESSEL = "mes_plugins"

HOOKS = ("before_write", "after_write", "on_event", "register_routes")


def routen_praefix(plugin: Plugin) -> str:
    return f"/api/v1/plugins/{plugin.name}"


class PluginLadefehler(Exception):
    pass


def hooks_von(plugin: Plugin) -> tuple[str, ...]:
    """Die Hooks, die das Plugin tatsächlich überschreibt."""
    return tuple(h for h in HOOKS if getattr(type(plugin), h) is not getattr(Plugin, h))


def _instanz(objekt: Any, herkunft: str) -> Plugin:
    if not isinstance(objekt, Plugin) and callable(objekt):  # Klasse oder Fabrikfunktion
        objekt = objekt()
    if not isinstance(objekt, Plugin):
        raise PluginLadefehler(f"{herkunft}: liefert kein Plugin, sondern {type(objekt).__name__}")
    name = getattr(objekt, "name", None)
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise PluginLadefehler(f"{herkunft}: ungültiger Plugin-Name {name!r}")
    if objekt.seiten and not (objekt.oberflaeche and Path(objekt.oberflaeche).is_file()):
        raise PluginLadefehler(f"{herkunft}: Seiten ohne Skript ({objekt.oberflaeche!r})")
    for seite in objekt.seiten:
        if not SEITEN_PFAD.fullmatch(seite.pfad) or "de" not in seite.titel:
            raise PluginLadefehler(f"{herkunft}: Seite {seite.pfad!r} ungültig (Pfad, Titel de)")
    return objekt


def _aus_pfad(pfad: str) -> Plugin:
    modul, _, attribut = pfad.partition(":")
    if not modul or not attribut:
        raise PluginLadefehler(f"{pfad}: erwartet 'modul:objekt'")
    try:
        objekt = getattr(importlib.import_module(modul), attribut)
    except (ImportError, AttributeError) as exc:
        raise PluginLadefehler(f"{pfad}: {exc}") from exc
    return _instanz(objekt, pfad)


class PluginRegistry:
    """Die geladenen Plugins in fester Reihenfolge (Konfiguration, dann Entry Points)."""

    def __init__(self, plugins: Iterable[Plugin] = ()) -> None:
        self.plugins: tuple[Plugin, ...] = tuple(plugins)
        namen = [p.name for p in self.plugins]
        doppelt = sorted({n for n in namen if namen.count(n) > 1})
        if doppelt:
            raise PluginLadefehler(f"Plugin-Namen mehrfach: {', '.join(doppelt)}")
        self._vorher = [p for p in self.plugins if "before_write" in hooks_von(p)]
        self._nachher = [p for p in self.plugins if "after_write" in hooks_von(p)]

    @classmethod
    def laden(cls, pfade: Sequence[str], *, entry_points_laden: bool = True) -> "PluginRegistry":
        """Ein fehlerhaft konfiguriertes Plugin verhindert den Start (fail fast)."""
        plugins = [_aus_pfad(p) for p in pfade]
        if entry_points_laden:
            for ep in entry_points(group=ENTRY_POINT_GRUPPE):
                try:
                    objekt = ep.load()
                except Exception as exc:
                    raise PluginLadefehler(f"Entry Point {ep.name}: {exc}") from exc
                plugins.append(_instanz(objekt, f"Entry Point {ep.name}"))
        registry = cls(plugins)
        for p in registry.plugins:
            logger.info("Plugin %s %s geladen (%s)", p.name, p.version, ", ".join(hooks_von(p)))
        return registry

    def mit_hook(self, hook: str) -> list[Plugin]:
        return [p for p in self.plugins if hook in hooks_von(p)]

    def routen_einhaengen(self, app: FastAPI) -> None:
        """Je Plugin ein eigener Router unter ``/api/v1/plugins/<name>``."""
        for p in self.mit_hook("register_routes"):
            router = APIRouter(prefix=routen_praefix(p), tags=[f"plugin:{p.name}"])
            p.register_routes(router)
            app.include_router(router)

    def binden(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Schreibvorgänge über ``write()`` mit diesem Sessionmaker durchlaufen die Hooks."""
        for p in self.plugins:
            p.sessionmaker = sessionmaker
        if self._vorher or self._nachher:
            sessionmaker.configure(info={INFO_SCHLUESSEL: self})

    def beobachten(self, session: AsyncSession) -> "Schreibvorgang":
        return Schreibvorgang(self, session)


def registry_von(session: AsyncSession) -> PluginRegistry | None:
    registry = session.info.get(INFO_SCHLUESSEL)
    return registry if isinstance(registry, PluginRegistry) else None


class Schreibvorgang:
    """Sammelt die neuen Events einer Transaktion und ruft die Schreib-Hooks."""

    def __init__(self, registry: PluginRegistry, session: AsyncSession) -> None:
        self.registry = registry
        self.session = session
        self._events: list[Event] = []
        sa_event.listen(session.sync_session, "before_flush", self._vor_flush)

    def _vor_flush(self, session: Session, *_: object) -> None:
        self._events.extend(o for o in session.new if isinstance(o, Event))

    async def vor_commit(self, principal: Principal) -> Callable[[], Awaitable[None]] | None:
        """Ruft ``before_write``; liefert den Aufruf von ``after_write`` für nach dem Commit."""
        await self.session.flush()
        events = tuple(EventDaten.aus(e) for e in sorted(self._events, key=lambda e: e.nr or 0))
        signatur = AKTUELLE_SIGNATUR.get()
        ctx = SchreibKontext(
            principal=principal, session=self.session, events=events, signatur=signatur
        )
        for plugin in self.registry._vorher:
            try:
                await plugin.before_write(ctx)
            except PluginAbgelehnt as exc:
                exc.plugin = plugin.name
                raise
        if not self.registry._nachher:
            return None
        nach = NachSchreibKontext(
            principal=principal,
            events=events,
            aenderungen=await ctx.aenderungen(),
            signatur=signatur,
        )

        async def nach_commit() -> None:
            for plugin in self.registry._nachher:
                try:
                    await plugin.after_write(nach)
                except Exception:
                    logger.exception("Plugin %s: after_write fehlgeschlagen", plugin.name)

        return nach_commit


__all__ = ["Aenderung", "PluginLadefehler", "PluginRegistry", "registry_von"]
