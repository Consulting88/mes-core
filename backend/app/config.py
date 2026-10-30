# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Konfiguration aus Umgebungsvariablen (Präfix ``MES_``) und optional einer YAML-Datei.

Priorität: Konstruktor > Umgebung > YAML (``MES_CONFIG_FILE``) > Secret-Dateien.
"""

import os
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

DEFAULT_CSV_SPALTEN: dict[str, str] = {
    "erp_nr": "Auftrag",
    "material": "Material",
    "menge": "Menge",
    "einheit": "Einheit",
    "termin": "Termin",
    "linie": "Linie",
}


class DatabaseSettings(BaseSettings):
    """Nur die Datenbank – reicht für Migrationen (Dienst ``migrate``)."""

    model_config = SettingsConfigDict(env_prefix="MES_", extra="ignore", env_ignore_empty=True)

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
    mqtt_username: str | None = None
    mqtt_password: SecretStr | None = None
    mqtt_bridge: bool = False
    """Messwerte empfangen und Events senden (im Compose-Stack an, in Tests aus)."""
    mqtt_uns_root: str = Field("werk1", pattern=r"^[a-z0-9][a-z0-9_-]*$")
    """Wurzel des Unified Namespace; Events gehen nach ``<root>/mes/events/<typ>``."""
    mqtt_batch_max: int = Field(500, gt=0)
    mqtt_batch_s: float = Field(1.0, gt=0)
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

    zeitzone: str = "Europe/Berlin"
    """Werkszeitzone: Termine ohne Zeitzone (CSV) gelten hier und werden als UTC gespeichert."""

    csv_trennzeichen: str = Field(";", min_length=1, max_length=1)
    csv_spalten: dict[str, str] = Field(
        default_factory=lambda: dict(DEFAULT_CSV_SPALTEN),
        description="Feld → Spaltenüberschrift in der CSV (Groß-/Kleinschreibung egal)",
    )
    import_max_bytes: int = 5 * 1024 * 1024
    import_max_zeilen: int = 10_000

    erp_adapter: Literal["keiner", "mock"] = "keiner"
    erp_mock_datei: Path | None = None
    """JSON im SAP-OData-Format; Standard: mitgelieferte Beispieldatei."""
    erp_arbeitsplatz_linie: dict[str, str] = Field(default_factory=dict)
    """SAP-Arbeitsplatz → UNS-Pfad der Linie, z. B. {"MISCH01": "werk1/mischerei/linie1"}."""
    erp_abruf_intervall_s: float | None = None
    """Automatischer Abruf; ``None`` = nur per Knopf/API."""

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer}/protocol/openid-connect/certs"
