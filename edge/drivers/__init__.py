# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Treiber für Maschinen- und Waagenanbindung."""

from typing import Any

from drivers.base import Driver


def create_driver(type_: str, params: dict[str, Any]) -> Driver:
    """Baut einen Treiber aus dem Tag-Mapping; ungültige Parameter → ``pydantic.ValidationError``.

    Importe erst hier: Ein Edge mit nur einer Waage lädt kein OPC UA.
    """
    if type_ == "simulator":
        from drivers.simulator import SimulatorDriver

        return SimulatorDriver()
    if type_ == "opcua":
        from drivers.opcua import OpcUaDriver, OpcUaParams

        return OpcUaDriver(OpcUaParams.model_validate(params))
    if type_ == "modbus":
        from drivers.modbus import ModbusDriver, ModbusParams

        return ModbusDriver(ModbusParams.model_validate(params))
    if type_ == "serial":
        from drivers.serial import SerialDriver, SerialParams

        return SerialDriver(SerialParams.model_validate(params))
    if type_ in ("mettler_sics", "sartorius_sbi"):
        from drivers.scales import ScaleDriver, ScaleParams
        from drivers.scales.mettler_sics import MettlerSics
        from drivers.scales.sartorius_sbi import SartoriusSbi

        protocol = MettlerSics() if type_ == "mettler_sics" else SartoriusSbi()
        return ScaleDriver(ScaleParams.model_validate(params), protocol)
    raise ValueError(f"Treibertyp {type_!r} wird nicht unterstützt")
