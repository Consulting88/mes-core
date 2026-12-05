# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rolle ``instandhaltung`` in ``personnel.rollen`` zulassen.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-05
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES_ALT = "'admin', 'planer', 'werker', 'qualitaet', 'erp_import'"
ROLES_NEU = "'admin', 'planer', 'werker', 'qualitaet', 'instandhaltung', 'erp_import'"


def _constraint(roles: str) -> None:
    op.drop_constraint(op.f("ck_personnel_rollen_gueltig"), "personnel", type_="check")
    op.create_check_constraint(
        op.f("ck_personnel_rollen_gueltig"), "personnel", f"rollen <@ ARRAY[{roles}]::text[]"
    )


def upgrade() -> None:
    _constraint(ROLES_NEU)


def downgrade() -> None:
    op.execute("UPDATE personnel SET rollen = array_remove(rollen, 'instandhaltung')")
    _constraint(ROLES_ALT)
