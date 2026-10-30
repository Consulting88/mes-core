# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Führt die Migrationsketten aller konfigurierten Plugins aus (nach ``alembic upgrade head``).

Aufruf im Stack: Teil des Dienstes ``migrate``; einzeln:
docker compose run --rm migrate python -m scripts.plugin_migrationen
"""

from app.config import PluginSettings
from app.plugins import migrationen
from app.plugins.registry import PluginRegistry


def main() -> None:
    settings = PluginSettings()
    registry = PluginRegistry.laden(
        settings.plugins, entry_points_laden=settings.plugins_entry_points
    )
    erledigt = migrationen.upgrade(registry.plugins)
    print(f"Plugin-Migrationen: {', '.join(erledigt) or 'keine'}")


if __name__ == "__main__":
    main()
