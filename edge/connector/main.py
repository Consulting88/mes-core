# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start: ``python -m connector.main``"""

import asyncio
import logging
import sys

from pydantic import ValidationError

from connector import heartbeat
from connector.config import EdgeConfig, EdgeSettings, load_config
from connector.erfassung import Erfassung
from connector.puffer import Puffer
from drivers import create_driver
from drivers.base import AddressError, Driver

logger = logging.getLogger(__name__)


class KonfigurationsFehler(Exception):
    pass


def treiber_bauen(config: EdgeConfig) -> dict[str, Driver]:
    """Baut alle Treiber und prüft jede Tag-Adresse; sammelt alle Fehler statt beim ersten."""
    treiber: dict[str, Driver] = {}
    fehler: list[str] = []
    for d in config.drivers:
        try:
            treiber[d.id] = create_driver(d.type, d.params)
        except (ValidationError, ValueError) as exc:
            fehler.append(f"Treiber {d.id}: {exc}")
    for tag in config.tags:
        driver = treiber.get(tag.driver)
        if driver is None:
            continue
        try:
            driver.validate(tag.address)
        except AddressError as exc:
            fehler.append(f"Tag {tag.topic}: {exc}")
    if fehler:
        raise KonfigurationsFehler("\n".join(fehler))
    return treiber


async def run(config: EdgeConfig, settings: EdgeSettings) -> None:
    treiber = treiber_bauen(config)
    puffer = Puffer(settings.buffer_file, settings.buffer_max)
    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(heartbeat.run(config, settings, puffer))
            for driver_id, driver in treiber.items():
                tags = [t for t in config.tags if t.driver == driver_id]
                if tags:
                    tg.create_task(Erfassung(driver_id, driver, tags, puffer).run())
    finally:
        puffer.close()


def main() -> None:
    settings = EdgeSettings()
    logging.basicConfig(level=settings.log_level)
    config = load_config(settings.config_file)
    logger.info(
        "Edge %s: %d Treiber, %d Tags", config.edge_id, len(config.drivers), len(config.tags)
    )
    try:
        # aiomqtt braucht einen Selector-Loop (unter Windows nicht Standard).
        asyncio.run(run(config, settings), loop_factory=asyncio.SelectorEventLoop)
    except KonfigurationsFehler as exc:
        logger.error("Tag-Mapping fehlerhaft:\n%s", exc)
        sys.exit(2)


if __name__ == "__main__":
    main()
