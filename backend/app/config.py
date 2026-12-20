# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Konfiguration aus Umgebungsvariablen (Präfix ``MES_``) und optional einer YAML-Datei.

Priorität: Konstruktor > Umgebung > YAML (``MES_CONFIG_FILE``) > Secret-Dateien.
"""

import os
from datetime import time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from app.domain.oee import Schicht, pruefe_schichtmodell
from app.domain.rules import DomainError

DEFAULT_SCHICHTEN: list[dict[str, str]] = [
    {"name": "Früh", "beginn": "06:00", "ende": "14:00"},
    {"name": "Spät", "beginn": "14:00", "ende": "22:00"},
    {"name": "Nacht", "beginn": "22:00", "ende": "06:00"},
]


class SchichtConfig(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    beginn: time
    ende: time

    def to_domain(self) -> Schicht:
        return Schicht(self.name, self.beginn, self.ende)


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


class PluginSettings(DatabaseSettings):
    """Datenbank und Plugins – reicht für die Plugin-Migrationen (Dienst ``migrate``)."""

    plugins: list[str] = Field(default_factory=list)
    """Zu ladende Plugins als ``modul:objekt``; als Umgebungsvariable JSON-Liste."""
    plugins_entry_points: bool = True
    """Zusätzlich alle installierten Plugins der Entry-Point-Gruppe ``mes_core.plugins``."""


class Settings(PluginSettings):
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_timeout_s: float = 3.0
    mqtt_username: str | None = None
    mqtt_password: SecretStr | None = None
    mqtt_tls: bool = False
    """Verbindung zum Broker verschlüsseln; Zertifikat und Hostname werden immer geprüft."""
    mqtt_ca_datei: Path | None = None
    """Eigene CA für das Zertifikat des Brokers; ``None`` = CAs des Systems."""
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

    schichten: list[SchichtConfig] = Field(
        default_factory=lambda: [SchichtConfig.model_validate(s) for s in DEFAULT_SCHICHTEN],
        description="Schichtmodell in Werkszeit; als Umgebungsvariable JSON-Liste",
    )
    """OEE je Schicht. Endet eine Schicht nicht nach ihrem Beginn, geht sie über Mitternacht."""

    csv_trennzeichen: str = Field(";", min_length=1, max_length=1)
    csv_spalten: dict[str, str] = Field(
        default_factory=lambda: dict(DEFAULT_CSV_SPALTEN),
        description="Feld → Spaltenüberschrift in der CSV (Groß-/Kleinschreibung egal)",
    )
    import_max_bytes: int = 5 * 1024 * 1024
    import_max_zeilen: int = 10_000

    erp_adapter: Literal["keiner", "mock", "sap"] = "keiner"
    """``sap``: SAP S/4HANA über OData v2 (Einstellungen ``sap_*``)."""
    erp_mock_datei: Path | None = None
    """JSON im SAP-OData-Format; Standard: mitgelieferte Beispieldatei."""
    erp_arbeitsplatz_linie: dict[str, str] = Field(default_factory=dict)
    """SAP-Arbeitsplatz → UNS-Pfad der Linie, z. B. {"MISCH01": "werk1/mischerei/linie1"}."""
    erp_abruf_intervall_s: float | None = None
    """Automatischer Abruf; ``None`` = nur per Knopf/API."""
    erp_rueckmeldung_intervall_s: float = 5.0
    """Wie oft die Outbox auf fällige Rückmeldungen geprüft wird."""
    erp_rueckmeldung_max_versuche: int = Field(10, ge=1)
    """Danach gilt eine Rückmeldung als aufgegeben (nur noch manuell erneut senden)."""
    erp_unklar_wartezeit_s: float = Field(600.0, ge=0.0)
    """Ausgang einer Buchung unklar: so lange nach ihrem Beginn darf niemand „nicht gebucht“
    entscheiden, weil das ERP sie noch ausführen könnte."""
    erp_mock_rueckmeldung_datei: Path | None = None
    """SAP-Mock: gesendete Belege als JSONL; ``None`` = nur im Speicher."""
    erp_mock_fehlerquote: float = Field(0.0, ge=0.0, le=1.0)
    """SAP-Mock: Anteil simulierter Ausfälle."""
    erp_mock_unklarquote: float = Field(0.0, ge=0.0, le=1.0)
    """SAP-Mock: Anteil der Buchungen ohne Antwort; etwa die Hälfte davon ist trotzdem gebucht."""

    sap_url: str | None = None
    """SAP S/4HANA: Basis-URL, z. B. ``https://s4.example.com`` (Pflicht bei Adapter ``sap``)."""
    sap_mandant: str | None = None
    """``sap-client``; leer = Standardmandant."""
    sap_benutzer: str | None = None
    """Kommunikationsbenutzer (Basic Auth)."""
    sap_passwort: SecretStr | None = None
    sap_api_key: SecretStr | None = None
    """Header ``APIKey`` – nur für die Sandbox des SAP Business Accelerator Hub."""
    sap_werk: str | None = None
    """Nur Fertigungsaufträge dieses Werks (``ProductionPlant``) abrufen."""
    sap_vorgang: str = Field("0010", pattern=r"^\d{1,4}$")
    """Vorgang, auf den Mengen und Abschluss zurückgemeldet werden."""
    sap_folge: str = Field("0", pattern=r"^\d{1,6}$")
    """Folge des Vorgangs (Standardfolge 0)."""
    sap_timeout_s: float = Field(30.0, gt=0)
    sap_ca_datei: Path | None = None
    """Eigene CA für das TLS-Zertifikat des SAP-Systems."""

    anfrage_max_bytes: int = Field(10 * 1024 * 1024, ge=1024)
    """Größter Inhalt einer Anfrage; was darüber liegt, wird mit 413 abgebrochen."""
    signatur_max_alter_s: int = Field(120, ge=10)
    """Elektronische Signatur: so alt darf die Anmeldung dahinter höchstens sein."""
    signatur_anforderung_gueltig_s: int = Field(900, ge=60)
    """So lange gilt eine Signaturanforderung: Zeit für Kommentar und zweite Person."""
    plugin_event_intervall_s: float = 1.0
    """Wie oft ``on_event``-Plugins nach neuen Events sehen."""

    @field_validator("zeitzone")
    @classmethod
    def _zeitzone_bekannt(cls, wert: str) -> str:
        try:
            ZoneInfo(wert)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unbekannte Zeitzone {wert!r}") from exc
        return wert

    @field_validator("schichten")
    @classmethod
    def _schichtmodell_gueltig(cls, wert: list[SchichtConfig]) -> list[SchichtConfig]:
        try:
            pruefe_schichtmodell([s.to_domain() for s in wert])
        except DomainError as exc:
            raise ValueError(str(exc)) from exc
        return wert

    @model_validator(mode="after")
    def _sap_vollstaendig(self) -> "Settings":
        if self.erp_adapter == "sap" and not self.sap_url:
            raise ValueError("MES_ERP_ADAPTER=sap braucht MES_SAP_URL")
        return self

    @property
    def schichtmodell(self) -> list[Schicht]:
        return [s.to_domain() for s in self.schichten]

    @property
    def werkszone(self) -> ZoneInfo:
        return ZoneInfo(self.zeitzone)

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer}/protocol/openid-connect/certs"
