# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Konfiguration aus Umgebungsvariablen (Präfix ``MES_``) und optional einer YAML-Datei.

Priorität: Konstruktor > Umgebung > YAML (``MES_CONFIG_FILE``) > Secret-Dateien.
"""

import os

from pydantic import SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)


class DatabaseSettings(BaseSettings):
    """Nur die Datenbank – reicht für Migrationen (Dienst ``migrate``)."""

    model_config = SettingsConfigDict(env_prefix="MES_", extra="ignore")

    database_url: SecretStr
    db_connect_timeout_s: float = 3.0

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        sources = [init_settings, env_settings, dotenv_settings]
        config_file = os.environ.get("MES_CONFIG_FILE")
        if config_file:
            sources.append(YamlConfigSettingsSource(settings_cls, yaml_file=config_file))
        sources.append(file_secret_settings)
        return tuple(sources)


class Settings(DatabaseSettings):
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_timeout_s: float = 3.0
    log_level: str = "INFO"

    oidc_issuer: str
    """Öffentliche Realm-URL, wie sie im Token steht (``iss``)."""
    oidc_jwks_url: str | None = None
    """Interne URL der Signaturschlüssel; Standard: aus ``oidc_issuer`` abgeleitet."""
    oidc_audience: str = "mes-backend"
    oidc_client_id: str = "mes-frontend"
    """Client für den Login in der Swagger UI."""
    oidc_leeway_s: int = 30
    jwks_cache_ttl_s: float = 600.0

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer}/protocol/openid-connect/certs"
