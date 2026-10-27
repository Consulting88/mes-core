# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from connector.config import EdgeConfig, load_config

REPO_CONFIG = Path(__file__).parent.parent / "config.yaml"


def _config(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "edge_id": "edge01",
        "uns_root": "werk1",
        "drivers": [{"id": "sps1", "type": "opcua"}],
        "tags": [
            {
                "name": "temperatur",
                "driver": "sps1",
                "address": "ns=2;s=T1",
                "equipment": "werk1/bereich/linie1/maschine1",
            }
        ],
    }
    data.update(overrides)
    return data


def test_shipped_config_is_valid() -> None:
    config = load_config(REPO_CONFIG)

    assert config.edge_id == "edge01"
    assert config.tags[0].topic == "werk1/mischerei/linie1/mischer1/temperatur"


def test_valid_config() -> None:
    config = EdgeConfig.model_validate(_config())

    assert config.tags[0].topic == "werk1/bereich/linie1/maschine1/temperatur"
    assert config.tags[0].interval_ms == 1000


def test_unknown_driver_reference_rejected() -> None:
    data = _config()
    data["tags"][0]["driver"] = "gibtsnicht"

    with pytest.raises(ValidationError, match="unbekannte Treiber"):
        EdgeConfig.model_validate(data)


def test_duplicate_driver_ids_rejected() -> None:
    data = _config(drivers=[{"id": "sps1", "type": "opcua"}, {"id": "sps1", "type": "modbus"}])

    with pytest.raises(ValidationError, match="doppelt"):
        EdgeConfig.model_validate(data)


@pytest.mark.parametrize("equipment", ["Werk1/linie", "werk1//linie", "/werk1", "werk1/linie#"])
def test_invalid_uns_path_rejected(equipment: str) -> None:
    data = _config()
    data["tags"][0]["equipment"] = equipment

    with pytest.raises(ValidationError):
        EdgeConfig.model_validate(data)


def test_unknown_driver_type_rejected() -> None:
    with pytest.raises(ValidationError):
        EdgeConfig.model_validate(_config(drivers=[{"id": "sps1", "type": "profinet"}]))


def test_unknown_keys_rejected() -> None:
    with pytest.raises(ValidationError):
        EdgeConfig.model_validate(_config(tippfehler=True))


def test_empty_file_rejected(tmp_path: Path) -> None:
    empty = tmp_path / "config.yaml"
    empty.write_text("", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_config(empty)
