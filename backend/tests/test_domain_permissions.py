# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from app.domain.enums import Role
from app.domain.permissions import ROLE_PERMISSIONS, Permission, Principal, permissions_for


def _principal(*roles: Role) -> Principal:
    return Principal(subject="sub-1", username="anna", name="Anna", roles=frozenset(roles))


def test_every_role_has_permissions() -> None:
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_every_human_role_can_read() -> None:
    for role in Role:
        if role is not Role.ERP_IMPORT:
            assert _principal(role).can(Permission.LESEN)


def test_erp_middleware_may_only_import() -> None:
    assert _principal(Role.ERP_IMPORT).permissions == frozenset({Permission.AUFTRAG_IMPORTIEREN})


def test_admin_can_everything() -> None:
    assert _principal(Role.ADMIN).permissions == frozenset(Permission)


@pytest.mark.parametrize(
    ("role", "permission", "allowed"),
    [
        (Role.WERKER, Permission.AUFTRAG_AUSFUEHREN, True),
        (Role.WERKER, Permission.STAMMDATEN_PFLEGEN, False),
        (Role.PLANER, Permission.STAMMDATEN_PFLEGEN, True),
        (Role.PLANER, Permission.REZEPTUR_FREIGEBEN, False),
        (Role.QUALITAET, Permission.REZEPTUR_FREIGEBEN, True),
        (Role.QUALITAET, Permission.AUFTRAG_AUSFUEHREN, False),
        (Role.QUALITAET, Permission.AUDIT_TRAIL_LESEN, True),
        (Role.PLANER, Permission.AUDIT_TRAIL_LESEN, False),
        (Role.QUALITAET, Permission.PRUEFPLAN_PFLEGEN, True),
        (Role.PLANER, Permission.PRUEFPLAN_PFLEGEN, False),
        (Role.WERKER, Permission.PRUEFUNG_ERFASSEN, True),
        (Role.QUALITAET, Permission.PRUEFUNG_ERFASSEN, True),
        (Role.PLANER, Permission.PRUEFUNG_ERFASSEN, False),
        (Role.WERKER, Permission.ABWEICHUNG_MELDEN, True),
        (Role.PLANER, Permission.ABWEICHUNG_MELDEN, True),
        (Role.QUALITAET, Permission.ABWEICHUNG_MELDEN, True),
        (Role.QUALITAET, Permission.ABWEICHUNG_BEARBEITEN, True),
        (Role.WERKER, Permission.ABWEICHUNG_BEARBEITEN, False),
        (Role.PLANER, Permission.ABWEICHUNG_BEARBEITEN, False),
        (Role.INSTANDHALTUNG, Permission.WARTUNG_PLANEN, True),
        (Role.INSTANDHALTUNG, Permission.STOERUNG_BEARBEITEN, True),
        (Role.INSTANDHALTUNG, Permission.AUFTRAG_AUSFUEHREN, False),
        (Role.WERKER, Permission.STOERUNG_MELDEN, True),
        (Role.WERKER, Permission.STOERUNG_BEARBEITEN, False),
        (Role.WERKER, Permission.WARTUNG_DURCHFUEHREN, False),
        (Role.PLANER, Permission.STOERUNG_MELDEN, True),
        (Role.PLANER, Permission.BENUTZER_VERWALTEN, False),
        (Role.PLANER, Permission.AUFTRAG_IMPORTIEREN, True),
        (Role.WERKER, Permission.AUFTRAG_IMPORTIEREN, False),
    ],
)
def test_matrix(role: Role, permission: Permission, allowed: bool) -> None:
    assert _principal(role).can(permission) is allowed


def test_permissions_of_multiple_roles_are_combined() -> None:
    combined = permissions_for([Role.PLANER, Role.QUALITAET])

    assert Permission.STAMMDATEN_PFLEGEN in combined
    assert Permission.REZEPTUR_FREIGEBEN in combined
    assert Permission.AUFTRAG_AUSFUEHREN not in combined


def test_no_roles_no_permissions() -> None:
    assert _principal().permissions == frozenset()
