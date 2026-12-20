# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Konfiguration: Laufzeit-Settings aus der Umgebung, Tag-Mapping aus YAML."""

import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

_SEGMENT = r"[a-z0-9][a-z0-9_-]*"

Segment = Annotated[str, StringConstraints(pattern=rf"^{_SEGMENT}$")]
UnsPath = Annotated[str, StringConstraints(pattern=rf"^{_SEGMENT}(/{_SEGMENT})*$")]
"""Pfad im Unified Namespace: werk/bereich/linie/maschine."""

DriverType = Literal["opcua", "modbus", "serial", "mettler_sics", "sartorius_sbi", "simulator"]


class DriverConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Segment
    type: DriverType
    params: dict[str, Any] = Field(default_factory=dict)


class TagConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Segment
    driver: Segment
    address: str = Field(min_length=1)
    equipment: UnsPath
    unit: str | None = None
    interval_ms: int = Field(default=1000, ge=50)
    deadband: float | None = Field(default=None, ge=0)
    """Nur senden, wenn sich der Wert um mehr als ``deadband`` ändert (oder die Qualität)."""
    max_interval_s: float = Field(default=60.0, gt=0)
    """Spätestens nach dieser Zeit wird auch ein unveränderter Wert erneut gesendet."""

    @property
    def topic(self) -> str:
        return f"{self.equipment}/{self.name}"


class EdgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: Segment
    uns_root: UnsPath
    heartbeat_interval_s: float = Field(default=10.0, gt=0)
    drivers: list[DriverConfig] = Field(default_factory=list)
    tags: list[TagConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> "EdgeConfig":
        driver_ids = [d.id for d in self.drivers]
        duplicates = {i for i in driver_ids if driver_ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"Treiber-IDs doppelt: {sorted(duplicates)}")

        unknown = sorted({t.driver for t in self.tags} - set(driver_ids))
        if unknown:
            raise ValueError(f"Tags verweisen auf unbekannte Treiber: {unknown}")

        topics = [t.topic for t in self.tags]
        duplicate_topics = {t for t in topics if topics.count(t) > 1}
        if duplicate_topics:
            raise ValueError(f"Topics doppelt: {sorted(duplicate_topics)}")
        return self


class EdgeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MES_EDGE_", extra="ignore")

    config_file: Path = Path("config.yaml")
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: SecretStr | None = None
    mqtt_tls: bool = False
    """Verbindung zum Broker verschlüsseln; Zertifikat und Hostname werden immer geprüft."""
    mqtt_ca_file: Path | None = None
    """Eigene CA für das Zertifikat des Brokers; ``None`` = CAs des Systems."""
    reconnect_delay_s: float = 5.0
    buffer_file: Path = Field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "mes-edge-puffer.sqlite"
    )
    buffer_max: int = Field(default=100_000, gt=0)
    """Maximal gepufferte Werte bei Broker-Ausfall; darüber fallen die ältesten weg."""
    health_file: Path = Field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "mes-edge-heartbeat"
    )
    health_max_age_s: float = 30.0
    log_level: str = "INFO"


def load_config(path: Path) -> EdgeConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return EdgeConfig.model_validate(data)
