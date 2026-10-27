# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import os
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from connector.config import EdgeConfig, EdgeSettings
from connector.healthcheck import is_healthy
from connector.heartbeat import build_payload, status_topic


def test_status_topic() -> None:
    config = EdgeConfig(edge_id="edge01", uns_root="werk1")

    assert status_topic(config) == "werk1/edge/edge01/status"


def test_payload_is_utc_json() -> None:
    cet = timezone(timedelta(hours=1))
    payload = json.loads(build_payload("edge01", "online", datetime(2026, 1, 1, 13, 0, tzinfo=cet)))

    assert payload == {"edge_id": "edge01", "status": "online", "ts": "2026-01-01T12:00:00+00:00"}


def test_payload_rejects_naive_timestamp() -> None:
    with pytest.raises(ValueError, match="UTC"):
        build_payload("edge01", "online", datetime(2026, 1, 1))  # noqa: DTZ001


def test_healthy_when_heartbeat_recent(tmp_path: Path) -> None:
    health_file = tmp_path / "hb"
    health_file.touch()
    settings = EdgeSettings(health_file=health_file, health_max_age_s=30)

    assert is_healthy(settings, now=datetime.now(UTC).timestamp())


def test_unhealthy_when_heartbeat_stale(tmp_path: Path) -> None:
    health_file = tmp_path / "hb"
    health_file.touch()
    old = datetime.now(UTC).timestamp() - 120
    os.utime(health_file, (old, old))
    settings = EdgeSettings(health_file=health_file, health_max_age_s=30)

    assert not is_healthy(settings, now=datetime.now(UTC).timestamp())


def test_unhealthy_without_heartbeat(tmp_path: Path) -> None:
    settings = EdgeSettings(health_file=tmp_path / "fehlt")

    assert not is_healthy(settings, now=datetime.now(UTC).timestamp())
