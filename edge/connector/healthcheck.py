# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Docker-Healthcheck: gesund, wenn der letzte Heartbeat jünger als ``health_max_age_s`` ist."""

import sys
import time

from connector.config import EdgeSettings


def is_healthy(settings: EdgeSettings, now: float) -> bool:
    try:
        age = now - settings.health_file.stat().st_mtime
    except FileNotFoundError:
        return False
    return age <= settings.health_max_age_s


if __name__ == "__main__":
    sys.exit(0 if is_healthy(EdgeSettings(), time.time()) else 1)
