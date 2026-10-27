# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DatabaseSettings, Settings

ISSUER = "http://keycloak.test/realms/mes"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "MES_DATABASE_URL",
        "MES_MQTT_HOST",
        "MES_CONFIG_FILE",
        "MES_OIDC_ISSUER",
        "MES_OIDC_JWKS_URL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings()


def test_oidc_issuer_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")

    with pytest.raises(ValidationError, match="oidc_issuer"):
        Settings()


def test_database_settings_suffice_for_migrations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")

    assert DatabaseSettings().database_url.get_secret_value() == "postgresql+asyncpg://u@db/mes"


def test_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")
    monkeypatch.setenv("MES_MQTT_HOST", "broker")
    monkeypatch.setenv("MES_OIDC_ISSUER", ISSUER)

    settings = Settings()

    assert settings.mqtt_host == "broker"
    assert settings.oidc_issuer == ISSUER


def test_jwks_url_derived_from_issuer_unless_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u@db/mes")
    monkeypatch.setenv("MES_OIDC_ISSUER", ISSUER)

    assert Settings().jwks_url == f"{ISSUER}/protocol/openid-connect/certs"

    monkeypatch.setenv("MES_OIDC_JWKS_URL", "http://keycloak:8080/realms/mes/certs")
    assert Settings().jwks_url == "http://keycloak:8080/realms/mes/certs"


def test_reads_yaml_file_and_env_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "mes.yaml"
    config.write_text(
        "database_url: postgresql+asyncpg://u@yaml/mes\n"
        f"oidc_issuer: {ISSUER}\n"
        "mqtt_host: yaml-broker\n"
        "mqtt_port: 8883\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MES_CONFIG_FILE", str(config))
    monkeypatch.setenv("MES_MQTT_HOST", "env-broker")

    settings = Settings()

    assert settings.mqtt_port == 8883
    assert settings.mqtt_host == "env-broker"


def test_secret_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MES_DATABASE_URL", "postgresql+asyncpg://u:geheim@db/mes")

    assert "geheim" not in repr(DatabaseSettings())
