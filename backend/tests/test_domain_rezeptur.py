# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.enums import MaterialRole
from app.domain.rezeptur import (
    Arbeitsschritt,
    InvalidRecipeError,
    ReleaseNotPossibleError,
    RezepturInhalt,
    Sollparameter,
    Stuecklistenposition,
)
from app.domain.rules import InvalidQuantity

PRODUKT = uuid4()
ROHSTOFF = uuid4()


def _inhalt(**overrides: object) -> RezepturInhalt:
    data: dict[str, object] = {
        "schritte": (Arbeitsschritt("Einwiegen"), Arbeitsschritt("Mischen")),
        "stueckliste": (
            Stuecklistenposition(ROHSTOFF, MaterialRole.VERBRAUCH, Decimal("50"), schritt=1),
            Stuecklistenposition(PRODUKT, MaterialRole.ERZEUGNIS, Decimal("50")),
        ),
    }
    data.update(overrides)
    return RezepturInhalt(**data)  # type: ignore[arg-type]


class TestSollparameter:
    def test_valid_tolerance(self) -> None:
        Sollparameter("Dauer", Decimal(12), "min", Decimal(11), Decimal(13))

    @pytest.mark.parametrize(
        ("low", "high"), [(Decimal(13), None), (None, Decimal(11)), (Decimal(13), Decimal(14))]
    )
    def test_setpoint_outside_tolerance(self, low: Decimal | None, high: Decimal | None) -> None:
        with pytest.raises(InvalidRecipeError):
            Sollparameter("Dauer", Decimal(12), "min", low, high)

    def test_name_required(self) -> None:
        with pytest.raises(InvalidRecipeError):
            Sollparameter("  ", Decimal(1), "kg")


def test_duplicate_parameter_names_rejected() -> None:
    p = Sollparameter("Dauer", Decimal(12), "min")
    with pytest.raises(InvalidRecipeError, match="doppelt"):
        Arbeitsschritt("Mischen", sollparameter=(p, p))


def test_negative_quantity_rejected() -> None:
    with pytest.raises(InvalidQuantity):
        Stuecklistenposition(ROHSTOFF, MaterialRole.VERBRAUCH, Decimal("-1"))


def test_step_reference_must_exist() -> None:
    with pytest.raises(InvalidRecipeError, match="Schritt 3"):
        _inhalt(
            stueckliste=(Stuecklistenposition(ROHSTOFF, MaterialRole.VERBRAUCH, Decimal(1), 3),)
        )


def test_complete_recipe_is_releasable() -> None:
    _inhalt().ensure_releasable(PRODUKT)


def test_all_release_issues_are_reported_at_once() -> None:
    with pytest.raises(ReleaseNotPossibleError) as info:
        RezepturInhalt().ensure_releasable(PRODUKT)

    assert len(info.value.issues) == 2


def test_product_must_be_the_recipe_material() -> None:
    issues = _inhalt().release_issues(uuid4())

    assert issues == ["Das Material der Rezeptur muss als Erzeugnis in der Stückliste stehen"]


def test_zero_product_quantity_not_releasable() -> None:
    inhalt = _inhalt(
        stueckliste=(Stuecklistenposition(PRODUKT, MaterialRole.ERZEUGNIS, Decimal(0)),)
    )

    assert "Erzeugnismengen müssen größer als 0 sein" in inhalt.release_issues(PRODUKT)
