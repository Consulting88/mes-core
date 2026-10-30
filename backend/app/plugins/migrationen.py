# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Eigene Alembic-Kette je Plugin (ADR 0002).

Ein Plugin nennt in ``Plugin.migrationen`` den Ordner mit seinen Revisionen; die erste hat
``down_revision = None``. Die Umgebung (``env.py``) stellt der Core, der Stand liegt in der
Tabelle ``alembic_version_<name>``. Der Dienst ``migrate`` führt nach den Core-Migrationen
alle Ketten der geladenen Plugins aus (``python -m scripts.plugin_migrationen``).
Helfer für die Revisionen selbst: :func:`app_rolle`, :func:`rechte_vergeben`,
:func:`aenderungslog` (öffentlich über :mod:`app.plugins.api`).
"""

import os
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal

from alembic import command, context, op
from alembic.config import Config

from app.config import DatabaseSettings
from app.plugins.typen import Plugin

UMGEBUNG = Path(__file__).parent / "migrationsumgebung"
_BEZEICHNER = re.compile(r"^[a-z_][a-z0-9_]*$")

Recht = Literal["SELECT", "INSERT", "UPDATE", "DELETE"]


def versionstabelle(plugin: Plugin) -> str:
    return "alembic_version_" + plugin.name.replace("-", "_")


def konfiguration(
    plugin: Plugin, *, database_url: str | None = None, app_role: str | None = None
) -> Config:
    if not plugin.migrationen:
        raise ValueError(f"Plugin {plugin.name} hat keine Migrationen")
    cfg = Config()
    cfg.set_main_option("script_location", str(UMGEBUNG))
    cfg.set_main_option("version_locations", str(Path(plugin.migrationen)))
    cfg.set_main_option("path_separator", "os")
    cfg.attributes["database_url"] = (
        database_url or DatabaseSettings().database_url.get_secret_value()
    )
    cfg.attributes["version_table"] = versionstabelle(plugin)
    if app_role:
        cfg.attributes["app_role"] = app_role
    return cfg


def upgrade(
    plugins: Iterable[Plugin], *, database_url: str | None = None, app_role: str | None = None
) -> list[str]:
    """Alle Ketten auf ``head``; Rückgabe: Namen der Plugins mit Migrationen."""
    erledigt = []
    for plugin in plugins:
        if plugin.migrationen:
            cfg = konfiguration(plugin, database_url=database_url, app_role=app_role)
            command.upgrade(cfg, "head")
            erledigt.append(plugin.name)
    return erledigt


# ---------- Helfer für die Revisionen eines Plugins ----------


def _bezeichner(name: str) -> str:
    if not _BEZEICHNER.fullmatch(name):
        raise ValueError(f"Ungültiger Bezeichner: {name!r}")
    return name


def app_rolle() -> str:
    """Datenbankrolle der Anwendung (``MES_DB_APP_ROLE``, Standard ``mes_app``)."""
    rolle = context.config.attributes.get("app_role") or os.environ.get(
        "MES_DB_APP_ROLE", "mes_app"
    )
    return _bezeichner(str(rolle))


def rechte_vergeben(
    tabelle: str, rechte: Sequence[Recht] = ("SELECT", "INSERT", "UPDATE", "DELETE")
) -> None:
    """Die Anwendung darf die Tabelle nutzen; append-only z. B. mit ``("SELECT", "INSERT")``."""
    liste = ", ".join(r for r in rechte if r in ("SELECT", "INSERT", "UPDATE", "DELETE"))
    op.execute(f"GRANT {liste} ON {_bezeichner(tabelle)} TO {app_rolle()}")


def aenderungslog(tabelle: str) -> None:
    """Jede Änderung landet im Änderungslog; die Tabelle braucht eine UUID-Spalte ``id``."""
    t = _bezeichner(tabelle)
    op.execute(
        f"CREATE TRIGGER {t}_change_log AFTER INSERT OR UPDATE OR DELETE ON {t} "
        "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
    )
