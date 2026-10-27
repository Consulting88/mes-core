# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start: ``python -m connector.main``"""

import asyncio
import logging

from connector import heartbeat
from connector.config import EdgeSettings, load_config

logger = logging.getLogger(__name__)


def main() -> None:
    settings = EdgeSettings()
    logging.basicConfig(level=settings.log_level)
    config = load_config(settings.config_file)
    logger.info(
        "Edge %s: %d Treiber, %d Tags konfiguriert (Treiber folgen in Schritt 7)",
        config.edge_id,
        len(config.drivers),
        len(config.tags),
    )
    # aiomqtt braucht einen Selector-Loop (unter Windows nicht Standard).
    asyncio.run(heartbeat.run(config, settings), loop_factory=asyncio.SelectorEventLoop)


if __name__ == "__main__":
    main()
