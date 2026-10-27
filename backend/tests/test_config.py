# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MES_DATABASE_URL", "MES_MQTT_HOST", "MES_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError):
        Settings()


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")
    monkeypatch.setenv("MES_MQTT_HOST", "broker")

    settings = Settings()

    assert settings.database_url.get_secret_value() == "postgresql+asyncpg://u@db/mes"
    assert settings.mqtt_host == "broker"


def test_reads_yaml_file_and_env_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "mes.yaml"
    config.write_text(
        "database_url: postgresql+asyncpg://u@yaml/mes\nmqtt_host: yaml-broker\nmqtt_port: 8883\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MES_CONFIG_FILE", str(config))
    monkeypatch.setenv("MES_MQTT_HOST", "env-broker")

    settings = Settings()

    assert settings.mqtt_port == 8883
    assert settings.mqtt_host == "env-broker"


def test_secret_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u:geheim@db/mes")

    assert "geheim" not in repr(Settings())
