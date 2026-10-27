# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Geschäftsregeln, die unabhängig von Datenbank und API gelten."""

import re
from collections.abc import Mapping
from decimal import Decimal
from uuid import UUID

from app.domain.enums import EquipmentType, JobOrderStatus, OperationsDefinitionStatus


class DomainError(Exception):
    """Basis für alle Verstöße gegen Geschäftsregeln."""


class InvalidStatusTransition(DomainError):
    pass


class InvalidQuantity(DomainError):
    pass


class InvalidGenealogy(DomainError):
    pass


class InvalidHierarchy(DomainError):
    pass


class ReleasedOperationsDefinitionImmutable(DomainError):
    pass


JOB_ORDER_TRANSITIONS: Mapping[JobOrderStatus, frozenset[JobOrderStatus]] = {
    JobOrderStatus.ANGELEGT: frozenset({JobOrderStatus.FREIGEGEBEN, JobOrderStatus.ABGEBROCHEN}),
    JobOrderStatus.FREIGEGEBEN: frozenset({JobOrderStatus.LAUFEND, JobOrderStatus.ABGEBROCHEN}),
    JobOrderStatus.LAUFEND: frozenset(
        {JobOrderStatus.UNTERBROCHEN, JobOrderStatus.BEENDET, JobOrderStatus.ABGEBROCHEN}
    ),
    JobOrderStatus.UNTERBROCHEN: frozenset({JobOrderStatus.LAUFEND, JobOrderStatus.ABGEBROCHEN}),
    JobOrderStatus.BEENDET: frozenset(),
    JobOrderStatus.ABGEBROCHEN: frozenset(),
}

OPERATIONS_DEFINITION_TRANSITIONS: Mapping[
    OperationsDefinitionStatus, frozenset[OperationsDefinitionStatus]
] = {
    OperationsDefinitionStatus.ENTWURF: frozenset({OperationsDefinitionStatus.FREIGEGEBEN}),
    OperationsDefinitionStatus.FREIGEGEBEN: frozenset({OperationsDefinitionStatus.ARCHIVIERT}),
    OperationsDefinitionStatus.ARCHIVIERT: frozenset(),
}

PARENT_TYPE: Mapping[EquipmentType, EquipmentType | None] = {
    EquipmentType.WERK: None,
    EquipmentType.BEREICH: EquipmentType.WERK,
    EquipmentType.LINIE: EquipmentType.BEREICH,
    EquipmentType.MASCHINE: EquipmentType.LINIE,
}

UNS_SEGMENT = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
"""Ein Segment des UNS-/MQTT-Pfads: klein, ohne Leer- und Sonderzeichen."""


def ensure_job_order_transition(current: JobOrderStatus, target: JobOrderStatus) -> None:
    if target not in JOB_ORDER_TRANSITIONS[current]:
        raise InvalidStatusTransition(f"Auftrag: {current} → {target} ist nicht erlaubt")


def ensure_operations_definition_transition(
    current: OperationsDefinitionStatus, target: OperationsDefinitionStatus
) -> None:
    if target not in OPERATIONS_DEFINITION_TRANSITIONS[current]:
        raise InvalidStatusTransition(f"Rezeptur: {current} → {target} ist nicht erlaubt")


def ensure_operations_definition_editable(status: OperationsDefinitionStatus) -> None:
    if status is not OperationsDefinitionStatus.ENTWURF:
        raise ReleasedOperationsDefinitionImmutable(
            f"Rezeptur im Status {status} ist unveränderlich – neue Version anlegen"
        )


def ensure_non_negative(menge: Decimal, feld: str = "menge") -> None:
    if not menge.is_finite() or menge < 0:
        raise InvalidQuantity(f"{feld} muss eine Zahl ≥ 0 sein, ist {menge}")


def ensure_positive(menge: Decimal, feld: str = "menge") -> None:
    if not menge.is_finite() or menge <= 0:
        raise InvalidQuantity(f"{feld} muss eine Zahl > 0 sein, ist {menge}")


def ensure_distinct_lots(parent_lot_id: UUID, child_lot_id: UUID) -> None:
    if parent_lot_id == child_lot_id:
        raise InvalidGenealogy("Eine Charge kann nicht ihr eigener Vorgänger sein")


def ensure_parent_type(typ: EquipmentType, parent_typ: EquipmentType | None) -> None:
    expected = PARENT_TYPE[typ]
    if parent_typ is not expected:
        erwartet = expected or "kein übergeordnetes Equipment"
        raise InvalidHierarchy(f"{typ} braucht {erwartet}, nicht {parent_typ}")


def build_uns_pfad(parent_pfad: str | None, kennung: str) -> str:
    if not UNS_SEGMENT.fullmatch(kennung):
        raise InvalidHierarchy(
            f"Kennung {kennung!r} ungültig: nur a-z, 0-9, '-' und '_', beginnend mit a-z/0-9"
        )
    return kennung if parent_pfad is None else f"{parent_pfad}/{kennung}"
