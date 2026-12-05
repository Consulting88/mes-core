# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemeinsame Bausteine der Anwendungsfälle: Schreib-Transaktion, Versionen, Events."""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Protocol

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from app.db.base import AuditedEntity
from app.db.models import Event, Personnel
from app.db.session import unit_of_work
from app.domain.permissions import Principal
from app.plugins.registry import registry_von
from app.services.errors import ConflictError, InvalidReferenceError, VersionConflictError

Sessionmaker = async_sessionmaker[AsyncSession]

CONSTRAINT_MESSAGES: Mapping[str, str] = {
    "uq_material_nummer": "Diese Materialnummer existiert bereits",
    "uq_material_lot_material_id_chargennr": "Diese Chargennummer gibt es für das Material bereits",
    "ck_material_lot_menge_nicht_negativ": "Der Bestand der Charge darf nicht negativ werden",
    "uq_equipment_uns_pfad": "Unter diesem Elternelement gibt es die Kennung bereits",
    "uq_operations_definition_entwurf": "Für dieses Material gibt es bereits einen Entwurf",
    "uq_operations_definition_freigegeben": (
        "Für dieses Material ist bereits eine Version freigegeben"
    ),
    "uq_operations_definition_material_id_version_nr": "Diese Versionsnummer ist bereits vergeben",
    "uq_job_order_aktiv_je_linie": "An dieser Linie ist bereits ein Auftrag aktiv",
    "uq_stillstand_offen_je_linie": "An dieser Linie ist bereits ein Stillstand offen",
    "uq_stillstandsgrund_code": "Diesen Code gibt es bereits",
    "uq_schritt_quittung_job_order_id_segment_id": "Dieser Schritt ist bereits quittiert",
    "uq_wartungsplan_equipment_id_bezeichnung": (
        "Für diese Linie/Maschine gibt es bereits einen Wartungsplan mit dieser Bezeichnung"
    ),
}


def _constraint_name(exc: IntegrityError) -> str | None:
    for candidate in (exc.orig, getattr(exc.orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str):
            return name
    return None


@asynccontextmanager
async def write(sessionmaker: Sessionmaker, principal: Principal) -> AsyncIterator[AsyncSession]:
    """Unit of Work für Schreibvorgänge; übersetzt DB-Konflikte in Service-Fehler.

    Sind Plugins gebunden, laufen ``before_write`` vor dem Commit und ``after_write`` danach.
    """
    nach_commit: Callable[[], Awaitable[None]] | None = None
    try:
        async with unit_of_work(sessionmaker, principal.username) as session:
            registry = registry_von(session)
            if registry is None:
                yield session
            else:
                vorgang = registry.beobachten(session)
                yield session
                nach_commit = await vorgang.vor_commit(principal)
    except IntegrityError as exc:
        name = _constraint_name(exc) or ""
        if name.startswith("fk_"):
            raise InvalidReferenceError("Ein referenzierter Datensatz existiert nicht") from exc
        raise ConflictError(
            CONSTRAINT_MESSAGES.get(name, "Konflikt mit vorhandenen Daten")
        ) from exc
    except StaleDataError as exc:
        raise VersionConflictError() from exc
    if nach_commit is not None:
        await nach_commit()


def check_version(entity: AuditedEntity, expected: int) -> None:
    if entity.version != expected:
        raise VersionConflictError()


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value


async def resolve_user_id(session: AsyncSession, principal: Principal) -> uuid.UUID | None:
    """Personal-ID des Benutzers (``None`` für technische Konten ohne Personalsatz)."""
    return await session.scalar(
        select(Personnel.id).where(Personnel.keycloak_sub == principal.subject)
    )


def make_event(
    principal: Principal,
    typ: str,
    payload: Mapping[str, Any],
    *,
    user_id: uuid.UUID | None,
    equipment_id: uuid.UUID | None = None,
    job_order_id: uuid.UUID | None = None,
) -> Event:
    return Event(
        typ=typ,
        equipment_id=equipment_id,
        job_order_id=job_order_id,
        user_id=user_id,
        payload={"benutzer": principal.username, **_jsonable(payload)},
    )


async def record_event(
    session: AsyncSession,
    principal: Principal,
    typ: str,
    payload: Mapping[str, Any],
    *,
    equipment_id: uuid.UUID | None = None,
    job_order_id: uuid.UUID | None = None,
) -> None:
    """Domain-Event in derselben Transaktion (Transactional Outbox)."""
    session.add(
        make_event(
            principal,
            typ,
            payload,
            user_id=await resolve_user_id(session, principal),
            equipment_id=equipment_id,
            job_order_id=job_order_id,
        )
    )


class _Nummeriert(Protocol):
    """Tabellen mit laufender Nummer je Jahr (``jahr``, ``lfd``)."""

    jahr: Any
    lfd: Any


async def naechste_nummer(
    session: AsyncSession, modell: type[_Nummeriert], sperre: str
) -> tuple[int, int]:
    """Nächste laufende Nummer im (UTC-)Jahr; die Transaktionssperre verhindert Doppelvergabe."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:name))"), {"name": sperre})
    jahr = int(await session.scalar(select(func.extract("year", func.now()))) or 0)
    lfd = await session.scalar(
        select(func.coalesce(func.max(modell.lfd), 0)).where(modell.jahr == jahr)
    )
    return jahr, int(lfd or 0) + 1
