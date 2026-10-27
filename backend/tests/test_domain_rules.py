# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.enums import EquipmentType, JobOrderStatus, OperationsDefinitionStatus
from app.domain.rules import (
    JOB_ORDER_TRANSITIONS,
    InvalidGenealogy,
    InvalidHierarchy,
    InvalidQuantity,
    InvalidStatusTransition,
    ReleasedOperationsDefinitionImmutable,
    build_uns_pfad,
    ensure_distinct_lots,
    ensure_job_order_transition,
    ensure_non_negative,
    ensure_operations_definition_editable,
    ensure_operations_definition_transition,
    ensure_parent_type,
    ensure_positive,
)


class TestJobOrderTransitions:
    @pytest.mark.parametrize(
        ("current", "target"),
        [
            (JobOrderStatus.ANGELEGT, JobOrderStatus.FREIGEGEBEN),
            (JobOrderStatus.FREIGEGEBEN, JobOrderStatus.LAUFEND),
            (JobOrderStatus.LAUFEND, JobOrderStatus.UNTERBROCHEN),
            (JobOrderStatus.UNTERBROCHEN, JobOrderStatus.LAUFEND),
            (JobOrderStatus.LAUFEND, JobOrderStatus.BEENDET),
            (JobOrderStatus.LAUFEND, JobOrderStatus.ABGEBROCHEN),
        ],
    )
    def test_allowed(self, current: JobOrderStatus, target: JobOrderStatus) -> None:
        ensure_job_order_transition(current, target)

    @pytest.mark.parametrize(
        ("current", "target"),
        [
            (JobOrderStatus.ANGELEGT, JobOrderStatus.LAUFEND),
            (JobOrderStatus.BEENDET, JobOrderStatus.LAUFEND),
            (JobOrderStatus.ABGEBROCHEN, JobOrderStatus.FREIGEGEBEN),
            (JobOrderStatus.UNTERBROCHEN, JobOrderStatus.BEENDET),
        ],
    )
    def test_forbidden(self, current: JobOrderStatus, target: JobOrderStatus) -> None:
        with pytest.raises(InvalidStatusTransition):
            ensure_job_order_transition(current, target)

    def test_every_status_has_transition_entry(self) -> None:
        assert set(JOB_ORDER_TRANSITIONS) == set(JobOrderStatus)


class TestOperationsDefinition:
    def test_release_and_archive(self) -> None:
        ensure_operations_definition_transition(
            OperationsDefinitionStatus.ENTWURF, OperationsDefinitionStatus.FREIGEGEBEN
        )
        ensure_operations_definition_transition(
            OperationsDefinitionStatus.FREIGEGEBEN, OperationsDefinitionStatus.ARCHIVIERT
        )

    def test_no_way_back_to_draft(self) -> None:
        with pytest.raises(InvalidStatusTransition):
            ensure_operations_definition_transition(
                OperationsDefinitionStatus.FREIGEGEBEN, OperationsDefinitionStatus.ENTWURF
            )

    def test_only_draft_is_editable(self) -> None:
        ensure_operations_definition_editable(OperationsDefinitionStatus.ENTWURF)
        for status in (
            OperationsDefinitionStatus.FREIGEGEBEN,
            OperationsDefinitionStatus.ARCHIVIERT,
        ):
            with pytest.raises(ReleasedOperationsDefinitionImmutable):
                ensure_operations_definition_editable(status)


class TestQuantities:
    def test_zero_is_non_negative(self) -> None:
        ensure_non_negative(Decimal("0"))

    @pytest.mark.parametrize("value", [Decimal("-0.001"), Decimal("NaN"), Decimal("Infinity")])
    def test_invalid_non_negative(self, value: Decimal) -> None:
        with pytest.raises(InvalidQuantity):
            ensure_non_negative(value)

    def test_positive_rejects_zero(self) -> None:
        with pytest.raises(InvalidQuantity, match="sollmenge"):
            ensure_positive(Decimal("0"), "sollmenge")


def test_lot_cannot_be_its_own_parent() -> None:
    lot = uuid4()
    with pytest.raises(InvalidGenealogy):
        ensure_distinct_lots(lot, lot)
    ensure_distinct_lots(lot, uuid4())


class TestEquipmentHierarchy:
    @pytest.mark.parametrize(
        ("typ", "parent"),
        [
            (EquipmentType.WERK, None),
            (EquipmentType.BEREICH, EquipmentType.WERK),
            (EquipmentType.LINIE, EquipmentType.BEREICH),
            (EquipmentType.MASCHINE, EquipmentType.LINIE),
        ],
    )
    def test_valid_parents(self, typ: EquipmentType, parent: EquipmentType | None) -> None:
        ensure_parent_type(typ, parent)

    @pytest.mark.parametrize(
        ("typ", "parent"),
        [
            (EquipmentType.WERK, EquipmentType.WERK),
            (EquipmentType.MASCHINE, EquipmentType.BEREICH),
            (EquipmentType.LINIE, None),
        ],
    )
    def test_invalid_parents(self, typ: EquipmentType, parent: EquipmentType | None) -> None:
        with pytest.raises(InvalidHierarchy):
            ensure_parent_type(typ, parent)

    def test_uns_pfad(self) -> None:
        assert build_uns_pfad(None, "werk1") == "werk1"
        assert build_uns_pfad("werk1/mischerei", "linie_1") == "werk1/mischerei/linie_1"

    @pytest.mark.parametrize("kennung", ["Linie1", "linie 1", "-linie", "", "linie/1", "mischer#"])
    def test_invalid_kennung(self, kennung: str) -> None:
        with pytest.raises(InvalidHierarchy):
            build_uns_pfad("werk1", kennung)
