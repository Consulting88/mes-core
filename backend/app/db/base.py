# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deklarative Basis, Namenskonvention und gemeinsame Spalten."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, MetaData, Numeric, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Feste Namen für Constraints und Indizes – sonst erzeugt Alembic instabile Migrationen.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_N_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        Decimal: Numeric(18, 6),
        dict[str, Any]: JSONB,
    }


class AuditedEntity(Base):
    """Stamm- oder Bewegungsdaten: UUID, Zeitstempel, Optimistic Locking, Änderungslog-Trigger."""

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    erstellt_am: Mapped[datetime] = mapped_column(server_default=func.now())
    geaendert_am: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    version: Mapped[int] = mapped_column(server_default=text("1"))

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.__table__.c.version}


def _sql_values(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def check_in(column: str, values: type[StrEnum], name: str | None = None) -> CheckConstraint:
    """CHECK-Constraint ``column IN (...)`` aus einem Domänen-Enum."""
    return CheckConstraint(f"{column} IN ({_sql_values(values)})", name=name or column)


def check_array_subset(column: str, values: type[StrEnum], name: str) -> CheckConstraint:
    """CHECK-Constraint: jedes Element des Text-Arrays ``column`` stammt aus dem Enum."""
    return CheckConstraint(f"{column} <@ ARRAY[{_sql_values(values)}]::text[]", name=name)
