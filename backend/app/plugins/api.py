# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Öffentliche Plugin-API – das Einzige, was ein Plugin aus dem Core importieren soll.

Ein Plugin erbt von :class:`Plugin` und überschreibt die Hooks, die es braucht:

* ``before_write`` – in der Schreibtransaktion, vor dem Commit; :class:`PluginAbgelehnt`
  bricht die Transaktion ab (HTTP 422).
* ``after_write`` – nach dem Commit, höchstens einmal; Fehler werden nur geloggt.
* ``on_event`` – liest die Event-Tabelle mit eigenem Cursor, mindestens einmal, mit Backoff.
* ``register_routes`` – eigene Endpunkte unter ``/api/v1/plugins/<name>``.
"""

from collections.abc import Awaitable, Callable

from app import __version__ as CORE_VERSION
from app.api.deps import Sessionmaker
from app.api.security import require
from app.domain.permissions import Permission, Principal
from app.plugins.aenderungslog import AUDIT_TABELLEN, LogEintrag, LogFilter, aenderungslog_lesen
from app.plugins.ausfuehrungsdaten import ausfuehrung_lesen, betroffene_auftraege
from app.plugins.migrationen import aenderungslog, app_rolle, rechte_vergeben
from app.plugins.typen import (
    Aenderung,
    EventDaten,
    NachSchreibKontext,
    Plugin,
    PluginSeite,
    SchreibKontext,
    Signatur,
    aktuelle_signatur,
)
from app.services.errors import PluginAbgelehnt, SignaturErforderlich

__all__ = [
    "AUDIT_TABELLEN",
    "CORE_VERSION",
    "Aenderung",
    "EventDaten",
    "LogEintrag",
    "LogFilter",
    "NachSchreibKontext",
    "Permission",
    "Plugin",
    "PluginAbgelehnt",
    "PluginSeite",
    "Principal",
    "SchreibKontext",
    "Sessionmaker",
    "Signatur",
    "SignaturErforderlich",
    "aenderungslog",
    "aenderungslog_lesen",
    "aktuelle_signatur",
    "app_rolle",
    "ausfuehrung_lesen",
    "berechtigung",
    "betroffene_auftraege",
    "rechte_vergeben",
]


def berechtigung(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    """Dependency für Plugin-Routen: prüft eine Core-Permission, liefert den Benutzer.

    Beispiel: ``benutzer: Annotated[Principal, Depends(berechtigung(Permission.LESEN))]``
    """
    return require(permission)
