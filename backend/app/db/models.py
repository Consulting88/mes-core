# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tabellen, an ISA-95 angelehnt. Attributnamen folgen der Fachsprache (deutsch)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import AuditedEntity, Base, check_array_subset, check_in
from app.domain.enums import (
    AbweichungsKlasse,
    AbweichungsQuelle,
    AbweichungsStatus,
    ChangeAction,
    EquipmentType,
    Faelligkeit,
    ImportQuelle,
    IntervallArt,
    JobOrderStatus,
    LotStatus,
    MaterialRole,
    MerkmalArt,
    OperationsDefinitionStatus,
    PruefAnlass,
    Role,
    RueckmeldeArt,
    RueckmeldeStatus,
    StoerungStatus,
    TagQuality,
)

_EMPTY_JSON = text("'{}'::jsonb")


class Material(AuditedEntity):
    __tablename__ = "material"

    nummer: Mapped[str] = mapped_column(String(64), unique=True)
    bezeichnung: Mapped[str] = mapped_column(String(255))
    einheit: Mapped[str] = mapped_column(String(16))
    chargenpflichtig: Mapped[bool] = mapped_column(server_default=text("false"))
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class MaterialLot(AuditedEntity):
    __tablename__ = "material_lot"
    __table_args__ = (
        UniqueConstraint("material_id", "chargennr"),
        check_in("status", LotStatus),
        CheckConstraint("menge >= 0", name="menge_nicht_negativ"),
    )

    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material.id"))
    chargennr: Mapped[str] = mapped_column(String(64))
    menge: Mapped[Decimal]
    status: Mapped[str] = mapped_column(String(16))
    verfall: Mapped[date | None]
    auftrag_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("job_order.id"), index=True, unique=True
    )
    """Gesetzt bei der Erzeugnis-Charge eines Auftrags."""


class LotGenealogy(AuditedEntity):
    __tablename__ = "lot_genealogy"
    __table_args__ = (
        UniqueConstraint("parent_lot_id", "child_lot_id", "auftrag_id"),
        CheckConstraint("parent_lot_id <> child_lot_id", name="keine_selbstreferenz"),
        CheckConstraint("menge >= 0", name="menge_nicht_negativ"),
    )

    parent_lot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material_lot.id"), index=True)
    child_lot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material_lot.id"), index=True)
    menge: Mapped[Decimal]
    auftrag_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"), index=True)


class OperationsDefinition(AuditedEntity):
    """Arbeitsplan bzw. Rezeptur, versioniert je Material."""

    __tablename__ = "operations_definition"
    __table_args__ = (
        UniqueConstraint("material_id", "version_nr"),
        check_in("status", OperationsDefinitionStatus),
        CheckConstraint("version_nr >= 1", name="version_nr_positiv"),
        CheckConstraint("ideal_leistung_je_h > 0", name="ideal_leistung_positiv"),
        # Höchstens eine freigegebene Version und höchstens ein Entwurf je Material.
        Index(
            "uq_operations_definition_freigegeben",
            "material_id",
            unique=True,
            postgresql_where=text("status = 'freigegeben'"),
        ),
        Index(
            "uq_operations_definition_entwurf",
            "material_id",
            unique=True,
            postgresql_where=text("status = 'entwurf'"),
        ),
    )

    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material.id"))
    version_nr: Mapped[int]
    bezeichnung: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(
        String(16), server_default=OperationsDefinitionStatus.ENTWURF.value
    )
    freigegeben_am: Mapped[datetime | None]
    ideal_leistung_je_h: Mapped[Decimal | None]
    """Menge (Einheit des Materials) je Stunde bei Idealtakt – Grundlage der OEE-Leistung."""


class Segment(AuditedEntity):
    """Arbeitsschritt einer Rezeptur."""

    __tablename__ = "segment"
    __table_args__ = (
        UniqueConstraint("operations_definition_id", "reihenfolge"),
        CheckConstraint("reihenfolge >= 1", name="reihenfolge_positiv"),
    )

    operations_definition_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("operations_definition.id", ondelete="CASCADE")
    )
    reihenfolge: Mapped[int]
    bezeichnung: Mapped[str] = mapped_column(String(255))
    anweisung: Mapped[str] = mapped_column(Text, server_default="")
    sollparameter: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    """Liste von {name, sollwert, einheit, toleranz_min, toleranz_max}; Zahlen als Strings."""
    quittierpflicht: Mapped[bool] = mapped_column(server_default=text("false"))


class MaterialSpec(AuditedEntity):
    """Stückliste: Materialbedarf bzw. Erzeugnis je Rezeptur, optional je Schritt."""

    __tablename__ = "material_spec"
    __table_args__ = (
        check_in("rolle", MaterialRole),
        CheckConstraint("menge >= 0", name="menge_nicht_negativ"),
    )

    operations_definition_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("operations_definition.id", ondelete="CASCADE"), index=True
    )
    segment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("segment.id", ondelete="CASCADE")
    )
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material.id"))
    rolle: Mapped[str] = mapped_column(String(16))
    menge: Mapped[Decimal]
    position: Mapped[int] = mapped_column(server_default=text("0"))
    """Reihenfolge in der Stückliste, wie erfasst."""


class Equipment(AuditedEntity):
    """Werk > Bereich > Linie > Maschine. ``uns_pfad`` ist zugleich die MQTT-Topic-Wurzel."""

    __tablename__ = "equipment"
    __table_args__ = (
        check_in("typ", EquipmentType),
        CheckConstraint("(typ = 'werk') = (parent_id IS NULL)", name="werk_ist_wurzel"),
        CheckConstraint("kennung ~ '^[a-z0-9][a-z0-9_-]*$'", name="kennung_format"),
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("equipment.id"), index=True)
    typ: Mapped[str] = mapped_column(String(16))
    kennung: Mapped[str] = mapped_column(String(64))
    bezeichnung: Mapped[str] = mapped_column(String(255))
    uns_pfad: Mapped[str] = mapped_column(String(512), unique=True)
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class Personnel(AuditedEntity):
    """Spiegel der Keycloak-Benutzer plus MES-eigene Daten (Qualifikationen).

    Maßgeblich für Rollen und Passwörter bleibt Keycloak.
    """

    __tablename__ = "personnel"
    __table_args__ = (check_array_subset("rollen", Role, "rollen_gueltig"),)

    name: Mapped[str] = mapped_column(String(255))
    keycloak_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    rollen: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    qualifikationen: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class JobOrder(AuditedEntity):
    __tablename__ = "job_order"
    __table_args__ = (
        check_in("status", JobOrderStatus),
        CheckConstraint("sollmenge > 0", name="sollmenge_positiv"),
        CheckConstraint("reihenfolge IS NULL OR reihenfolge >= 1", name="reihenfolge_positiv"),
        # Je Linie/Maschine höchstens ein aktiver (laufender oder unterbrochener) Auftrag.
        Index(
            "uq_job_order_aktiv_je_linie",
            "equipment_id",
            unique=True,
            postgresql_where=text("status IN ('laufend', 'unterbrochen')"),
        ),
    )

    erp_nr: Mapped[str] = mapped_column(String(64), unique=True)
    sollmenge: Mapped[Decimal]
    termin: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(
        String(16), server_default=JobOrderStatus.ANGELEGT.value, index=True
    )
    operations_definition_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("operations_definition.id")
    )
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("equipment.id"))
    reihenfolge: Mapped[int | None]
    """Position in der Warteschlange der Linie (Leitstand); leer = nicht eingeplant."""


class JobResponse(AuditedEntity):
    """Rückmeldung je Auftrag: Laufzeit und Summen aus den Mengenbuchungen."""

    __tablename__ = "job_response"
    __table_args__ = (
        UniqueConstraint("job_order_id"),
        CheckConstraint("istmenge >= 0", name="istmenge_nicht_negativ"),
        CheckConstraint("ausschuss >= 0", name="ausschuss_nicht_negativ"),
        CheckConstraint("ende IS NULL OR ende >= start", name="ende_nach_start"),
    )

    job_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_order.id"), index=True)
    istmenge: Mapped[Decimal] = mapped_column(server_default=text("0"))
    ausschuss: Mapped[Decimal] = mapped_column(server_default=text("0"))
    start: Mapped[datetime]
    ende: Mapped[datetime | None]


class Pruefplan(AuditedEntity):
    """Qualitätsprüfung eines Materials bei einem Anlass (Wareneingang oder Fertigung)."""

    __tablename__ = "pruefplan"
    __table_args__ = (
        check_in("anlass", PruefAnlass),
        CheckConstraint(
            "intervall_menge IS NULL OR (anlass = 'fertigung' AND intervall_menge > 0)",
            name="intervall_nur_fertigung",
        ),
        # Je Material und Anlass gilt höchstens ein aktiver Prüfplan.
        Index(
            "uq_pruefplan_aktiv_je_material_anlass",
            "material_id",
            "anlass",
            unique=True,
            postgresql_where=text("aktiv"),
        ),
    )

    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material.id"), index=True)
    anlass: Mapped[str] = mapped_column(String(16))
    bezeichnung: Mapped[str] = mapped_column(String(255))
    intervall_menge: Mapped[Decimal | None]
    """Fertigung: eine Prüfung je angefangene n Einheiten Gutmenge; leer = einmal je Auftrag."""
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class Pruefmerkmal(AuditedEntity):
    __tablename__ = "pruefmerkmal"
    __table_args__ = (
        UniqueConstraint("pruefplan_id", "reihenfolge"),
        check_in("art", MerkmalArt),
        CheckConstraint("stichprobe BETWEEN 1 AND 50", name="stichprobe"),
    )

    pruefplan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pruefplan.id", ondelete="CASCADE"), index=True
    )
    reihenfolge: Mapped[int]
    name: Mapped[str] = mapped_column(String(255))
    art: Mapped[str] = mapped_column(String(16))
    einheit: Mapped[str] = mapped_column(String(16), server_default="")
    sollwert: Mapped[Decimal | None]
    toleranz_min: Mapped[Decimal | None]
    toleranz_max: Mapped[Decimal | None]
    stichprobe: Mapped[int] = mapped_column(server_default=text("1"))


class Pruefung(Base):
    """Eine Prüfung (Prüflos) zu einer Charge (Wareneingang) oder einem Auftrag (Fertigung).

    Append-only; die ID erzeugt der Client (Idempotenz). Die Merkmale werden mit Grenzen
    festgehalten, spätere Änderungen am Prüfplan wirken nicht zurück.
    """

    __tablename__ = "pruefung"
    __table_args__ = (
        check_in("anlass", PruefAnlass),
        CheckConstraint(
            "(anlass = 'wareneingang' AND lot_id IS NOT NULL AND job_order_id IS NULL) "
            "OR (anlass = 'fertigung' AND job_order_id IS NOT NULL)",
            name="bezug",
        ),
        Index("ix_pruefung_material_zeitpunkt", "material_id", "zeitpunkt"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    pruefplan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pruefplan.id"))
    anlass: Mapped[str] = mapped_column(String(16))
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material.id"))
    lot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("material_lot.id"), index=True)
    """Geprüfte Charge (Wareneingang) bzw. Erzeugnis-Charge des Auftrags, falls vorhanden."""
    job_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"), index=True)
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now())
    benutzer: Mapped[str] = mapped_column(String(255))
    io: Mapped[bool]
    """Gesamtergebnis: i. O., wenn alle Merkmale i. O. sind."""
    kommentar: Mapped[str] = mapped_column(Text, server_default="")


class PruefungMerkmal(Base):
    """Ergebnis eines Prüfmerkmals in einer Prüfung, mit den Grenzen zum Prüfzeitpunkt."""

    __tablename__ = "pruefung_merkmal"
    __table_args__ = (
        UniqueConstraint("pruefung_id", "reihenfolge"),
        check_in("art", MerkmalArt),
        CheckConstraint("fehlerhaft >= 0", name="fehlerhaft_nicht_negativ"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    pruefung_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pruefung.id"), index=True)
    reihenfolge: Mapped[int]
    name: Mapped[str] = mapped_column(String(255))
    art: Mapped[str] = mapped_column(String(16))
    einheit: Mapped[str] = mapped_column(String(16), server_default="")
    sollwert: Mapped[Decimal | None]
    toleranz_min: Mapped[Decimal | None]
    toleranz_max: Mapped[Decimal | None]
    stichprobe: Mapped[int]
    werte: Mapped[list[Decimal]] = mapped_column(ARRAY(Numeric(18, 6)), server_default=text("'{}'"))
    """Einzelwerte (quantitativ); leer bei attributiven Merkmalen."""
    fehlerhaft: Mapped[int] = mapped_column(server_default=text("0"))
    """Fehlerhafte Teile der Stichprobe (attributiv)."""
    io: Mapped[bool]


class Abweichung(AuditedEntity):
    """Abweichung (Deviation): gemeldet, von der Qualität klassifiziert und abgeschlossen.

    Bezüge sind optional; eine offene Abweichung zu einer Charge oder zum Auftrag einer
    Erzeugnis-Charge sperrt deren Freigabe. Automatisch angelegte Abweichungen verweisen auf
    ihre Prüfung bzw. Schrittquittung (je höchstens eine).
    """

    __tablename__ = "abweichung"
    __table_args__ = (
        UniqueConstraint("jahr", "lfd"),
        check_in("status", AbweichungsStatus),
        check_in("klasse", AbweichungsKlasse),
        check_in("quelle", AbweichungsQuelle),
        CheckConstraint("lfd >= 1", name="lfd_positiv"),
        CheckConstraint(
            "(status = 'abgeschlossen') = (abgeschlossen_am IS NOT NULL)",
            name="abschluss_zeitpunkt",
        ),
        CheckConstraint(
            "status <> 'abgeschlossen' OR "
            "(klasse IS NOT NULL AND ursache <> '' AND massnahme <> '')",
            name="abschluss_vollstaendig",
        ),
        CheckConstraint(
            "(quelle = 'pruefung') = (pruefung_id IS NOT NULL)", name="quelle_pruefung"
        ),
        CheckConstraint(
            "(quelle = 'sollwert') = (schritt_quittung_id IS NOT NULL)", name="quelle_sollwert"
        ),
        Index("ix_abweichung_status", "status"),
    )

    jahr: Mapped[int]
    lfd: Mapped[int]
    """Laufende Nummer im Jahr (Anzeige ``ABW-<jahr>-<lfd>``)."""
    titel: Mapped[str] = mapped_column(String(200))
    beschreibung: Mapped[str] = mapped_column(Text)
    quelle: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default=AbweichungsStatus.OFFEN.value)
    klasse: Mapped[str | None] = mapped_column(String(16))
    job_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"), index=True)
    lot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("material_lot.id"), index=True)
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("equipment.id"))
    pruefung_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("pruefung.id"), unique=True)
    schritt_quittung_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schritt_quittung.id"), unique=True
    )
    gemeldet_von: Mapped[str] = mapped_column(String(255))
    ursache: Mapped[str] = mapped_column(Text, server_default="")
    massnahme: Mapped[str] = mapped_column(Text, server_default="")
    abgeschlossen_von: Mapped[str | None] = mapped_column(String(255))
    abgeschlossen_am: Mapped[datetime | None]


class Wartungsplan(AuditedEntity):
    """Wiederkehrende Wartung einer Linie/Maschine nach Tagen, Betriebsstunden oder Stückzahl."""

    __tablename__ = "wartungsplan"
    __table_args__ = (
        UniqueConstraint("equipment_id", "bezeichnung"),
        check_in("intervall_art", IntervallArt),
        CheckConstraint("intervall > 0", name="intervall_positiv"),
        CheckConstraint(
            "vorwarnung >= 0 AND vorwarnung < intervall", name="vorwarnung_im_intervall"
        ),
    )

    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id"), index=True)
    bezeichnung: Mapped[str] = mapped_column(String(200))
    anweisung: Mapped[str] = mapped_column(Text, server_default="")
    intervall_art: Mapped[str] = mapped_column(String(16))
    intervall: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    vorwarnung: Mapped[Decimal] = mapped_column(Numeric(12, 3), server_default=text("0"))
    bezug: Mapped[datetime] = mapped_column(server_default=func.now())
    """Beginn des laufenden Intervalls: Anlage bzw. letzte Durchführung."""
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class Wartung(AuditedEntity):
    """Durchgeführte Wartung (Historie); setzt den Bezugszeitpunkt ihres Plans."""

    __tablename__ = "wartung"
    __table_args__ = (
        check_in("faelligkeit", Faelligkeit),
        Index("ix_wartung_plan_zeitpunkt", "wartungsplan_id", "zeitpunkt"),
    )

    wartungsplan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("wartungsplan.id"))
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now())
    benutzer: Mapped[str] = mapped_column(String(255))
    kommentar: Mapped[str] = mapped_column(Text, server_default="")
    stand: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    """Zählerstand des Intervalls bei der Durchführung (Tage, Stunden oder Menge)."""
    faelligkeit: Mapped[str | None] = mapped_column(String(16))
    """Fälligkeit bei der Durchführung – zu früh, pünktlich oder überfällig."""


class Stoermeldung(AuditedEntity):
    """Störung an einer Linie/Maschine: gemeldet, angenommen (in Arbeit), behoben."""

    __tablename__ = "stoermeldung"
    __table_args__ = (
        UniqueConstraint("jahr", "lfd"),
        check_in("status", StoerungStatus),
        CheckConstraint("lfd >= 1", name="lfd_positiv"),
        CheckConstraint(
            "(status = 'offen') = (angenommen_am IS NULL) OR status = 'behoben'",
            name="annahme_zeitpunkt",
        ),
        CheckConstraint(
            "(status = 'behoben') = (behoben_am IS NOT NULL AND massnahme <> '')",
            name="behebung_vollstaendig",
        ),
        Index("ix_stoermeldung_status", "status"),
    )

    jahr: Mapped[int]
    lfd: Mapped[int]
    """Laufende Nummer im Jahr (Anzeige ``STM-<jahr>-<lfd>``)."""
    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id"), index=True)
    stillstand_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stillstand.id"))
    """Bei der Meldung offener Stillstand der Linie."""
    job_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"))
    titel: Mapped[str] = mapped_column(String(200))
    beschreibung: Mapped[str] = mapped_column(Text, server_default="")
    status: Mapped[str] = mapped_column(String(16), server_default=StoerungStatus.OFFEN.value)
    gemeldet_von: Mapped[str] = mapped_column(String(255))
    angenommen_von: Mapped[str | None] = mapped_column(String(255))
    angenommen_am: Mapped[datetime | None]
    behoben_von: Mapped[str | None] = mapped_column(String(255))
    behoben_am: Mapped[datetime | None]
    massnahme: Mapped[str] = mapped_column(Text, server_default="")


class Stillstandsgrund(AuditedEntity):
    """Stammdaten: warum eine Linie steht. ``geplant`` steuert die OEE-Verfügbarkeit."""

    __tablename__ = "stillstandsgrund"

    code: Mapped[str] = mapped_column(String(32), unique=True)
    bezeichnung: Mapped[str] = mapped_column(String(255))
    geplant: Mapped[bool] = mapped_column(server_default=text("false"))
    aktiv: Mapped[bool] = mapped_column(server_default=text("true"))


class Stillstand(AuditedEntity):
    __tablename__ = "stillstand"
    __table_args__ = (
        CheckConstraint("ende IS NULL OR ende >= beginn", name="ende_nach_beginn"),
        # Je Linie höchstens ein offener Stillstand.
        Index(
            "uq_stillstand_offen_je_linie",
            "equipment_id",
            unique=True,
            postgresql_where=text("ende IS NULL"),
        ),
        Index("ix_stillstand_equipment_beginn", "equipment_id", "beginn"),
    )

    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id"), index=True)
    job_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"), index=True)
    grund_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stillstandsgrund.id"))
    beginn: Mapped[datetime]
    ende: Mapped[datetime | None]
    benutzer: Mapped[str] = mapped_column(String(255))
    kommentar: Mapped[str] = mapped_column(Text, server_default="")


class SchrittQuittung(AuditedEntity):
    """Quittierung eines Arbeitsschritts mit Istwerten (Zahlen als Strings)."""

    __tablename__ = "schritt_quittung"
    __table_args__ = (UniqueConstraint("job_order_id", "segment_id"),)

    job_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_order.id"), index=True)
    segment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("segment.id"))
    reihenfolge: Mapped[int]
    quittiert_am: Mapped[datetime] = mapped_column(server_default=func.now())
    benutzer: Mapped[str] = mapped_column(String(255))
    istwerte: Mapped[dict[str, Any]] = mapped_column(server_default=_EMPTY_JSON)
    herkunft: Mapped[dict[str, Any]] = mapped_column(server_default=_EMPTY_JSON)
    """Übernommene Istwerte: Parameter → {quelle, zeit} des Messwerts."""
    abweichung: Mapped[bool] = mapped_column(server_default=text("false"))
    kommentar: Mapped[str] = mapped_column(Text, server_default="")


class MengenBuchung(Base):
    """Gut- und Ausschussmenge. Append-only; die ID erzeugt das Terminal (Idempotenz)."""

    __tablename__ = "mengen_buchung"
    __table_args__ = (
        CheckConstraint("menge <> 0 OR ausschuss <> 0", name="nicht_leer"),
        Index("ix_mengen_buchung_zeitpunkt", "zeitpunkt"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    job_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_order.id"), index=True)
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now())
    menge: Mapped[Decimal]
    ausschuss: Mapped[Decimal]
    kommentar: Mapped[str] = mapped_column(Text, server_default="")
    benutzer: Mapped[str] = mapped_column(String(255))


class MaterialVerbrauch(Base):
    """Entnahme aus einer Charge am Auftrag. Append-only; die ID erzeugt das Terminal."""

    __tablename__ = "material_verbrauch"
    __table_args__ = (CheckConstraint("menge <> 0", name="nicht_leer"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    job_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_order.id"), index=True)
    lot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("material_lot.id"), index=True)
    menge: Mapped[Decimal]
    kommentar: Mapped[str] = mapped_column(Text, server_default="")
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now())
    benutzer: Mapped[str] = mapped_column(String(255))


class Event(Base):
    """Domain-Event. Append-only (DB-Trigger + Rechte)."""

    __tablename__ = "event"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    zeitstempel: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    typ: Mapped[str] = mapped_column(String(128))
    equipment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("equipment.id"))
    job_order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_order.id"), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("personnel.id"))
    payload: Mapped[dict[str, Any]] = mapped_column(server_default=_EMPTY_JSON)
    nr: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    """Fortlaufend – Reihenfolge für die Weiterleitung nach MQTT."""


class MqttCursor(Base):
    """Bis zu welcher ``event.nr`` nach MQTT gesendet wurde."""

    __tablename__ = "mqtt_cursor"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    nr: Mapped[int] = mapped_column(BigInteger)


class PluginCursor(Base):
    """Bis zu welcher ``event.nr`` ein Plugin ``on_event`` erfolgreich verarbeitet hat."""

    __tablename__ = "plugin_cursor"
    __table_args__ = (CheckConstraint("versuche >= 0", name="versuche_nicht_negativ"),)

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    nr: Mapped[int] = mapped_column(BigInteger)
    versuche: Mapped[int] = mapped_column(server_default=text("0"))
    """Gescheiterte Versuche am Event ``nr + 1`` in Folge."""
    naechster_versuch: Mapped[datetime] = mapped_column(server_default=func.now())
    letzter_fehler: Mapped[str | None] = mapped_column(Text)
    aktualisiert_am: Mapped[datetime] = mapped_column(server_default=func.now())


class SignaturAnforderung(Base):
    """Einmalige Anforderung einer elektronischen Signatur (HTTP 428, ADR 0002).

    Die ID ist die ``nonce`` der Anmeldung. Alte Zeilen löscht die nächste Ausgabe.
    """

    __tablename__ = "signatur_anforderung"
    __table_args__ = (UniqueConstraint("unterzeichner_sub", "auth_time"),)  # je Anmeldung eine

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    ausgestellt_am: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    ausfuehrender_sub: Mapped[str | None] = mapped_column(String(255))
    bedeutung: Mapped[str] = mapped_column(Text)
    anfrage_hash: Mapped[str] = mapped_column(String(64))
    """SHA-256 über Methode, Pfad, Parameter, If-Match und Inhalt der Anfrage."""
    anmeldung_nach: Mapped[int] = mapped_column(BigInteger)
    """Unix-Zeit, nach der die Anmeldung des Unterzeichners liegen muss."""
    eingeloest_am: Mapped[datetime | None]
    unterzeichner_sub: Mapped[str | None] = mapped_column(String(255))
    auth_time: Mapped[int | None] = mapped_column(BigInteger)


class TagValue(Base):
    """Maschinen-Messwert. TimescaleDB-Hypertable auf ``zeit``."""

    __tablename__ = "tag_value"
    __table_args__ = (
        check_in("qualitaet", TagQuality),
        CheckConstraint(
            "wert IS NOT NULL OR wert_text IS NOT NULL OR qualitaet = 'bad'", name="wert_vorhanden"
        ),
    )

    equipment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("equipment.id"), primary_key=True)
    tag: Mapped[str] = mapped_column(String(128), primary_key=True)
    zeit: Mapped[datetime] = mapped_column(primary_key=True)
    wert: Mapped[float | None]
    wert_text: Mapped[str | None] = mapped_column(Text)
    qualitaet: Mapped[str] = mapped_column(String(16))


class TagAktuell(Base):
    """Letzter Wert je Tag (von der MQTT-Bridge gepflegt) – für die Live-Anzeige."""

    __tablename__ = "tag_aktuell"
    __table_args__ = (check_in("qualitaet", TagQuality),)

    equipment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("equipment.id", ondelete="CASCADE"), primary_key=True
    )
    tag: Mapped[str] = mapped_column(String(128), primary_key=True)
    einheit: Mapped[str | None] = mapped_column(String(32))
    zeit: Mapped[datetime]
    wert: Mapped[float | None]
    wert_text: Mapped[str | None] = mapped_column(Text)
    qualitaet: Mapped[str] = mapped_column(String(16))


class EdgeStatus(Base):
    """Letzter Heartbeat eines Edge-Konnektors."""

    __tablename__ = "edge_status"
    __table_args__ = (CheckConstraint("status IN ('online', 'offline')", name="status"),)

    edge_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    zeit: Mapped[datetime]
    puffer: Mapped[int | None]
    empfangen_am: Mapped[datetime] = mapped_column(server_default=func.now())


class ImportLauf(Base):
    """Protokoll eines Auftragsimports. Append-only (DB-Trigger + Rechte)."""

    __tablename__ = "import_lauf"
    __table_args__ = (check_in("quelle", ImportQuelle),)

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    quelle: Mapped[str] = mapped_column(String(8))
    benutzer: Mapped[str] = mapped_column(String(255))
    dateiname: Mapped[str | None] = mapped_column(String(255))
    zaehler: Mapped[dict[str, Any]]
    """Anzahl je Ergebnis (angelegt, aktualisiert, …)."""
    meldungen: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    """Alle Zeilen außer „angelegt“/„unverändert“: zeile, erp_nr, ergebnis, meldung."""


class ErpRueckmeldung(Base):
    """Outbox für ERP-Rückmeldungen. Entsteht in der Transaktion der Buchung."""

    __tablename__ = "erp_rueckmeldung"
    __table_args__ = (
        check_in("art", RueckmeldeArt),
        check_in("status", RueckmeldeStatus),
        CheckConstraint("versuche >= 0", name="versuche_nicht_negativ"),
        Index("ix_erp_rueckmeldung_status_naechster_versuch", "status", "naechster_versuch"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    nr: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    """Fortlaufend – Reihenfolge der Zustellung je Auftrag."""
    schluessel: Mapped[str] = mapped_column(String(128), unique=True)
    """Idempotenzschlüssel für das ERP."""
    job_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("job_order.id"), index=True)
    art: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(16), server_default=RueckmeldeStatus.OFFEN.value)
    versuche: Mapped[int] = mapped_column(server_default=text("0"))
    naechster_versuch: Mapped[datetime] = mapped_column(server_default=func.now())
    letzter_fehler: Mapped[str | None] = mapped_column(Text)
    erp_beleg: Mapped[str | None] = mapped_column(String(64))
    angelegt_am: Mapped[datetime] = mapped_column(server_default=func.now())
    gesendet_am: Mapped[datetime | None]
    buchung_begonnen_am: Mapped[datetime | None]
    """Gesetzt und committet, bevor die Buchung ans ERP geht; leer, sobald ihr Ausgang feststeht."""


class ChangeLog(Base):
    """Append-only Änderungslog, befüllt ausschließlich per DB-Trigger."""

    __tablename__ = "change_log"
    __table_args__ = (
        check_in("aktion", ChangeAction),
        Index("ix_change_log_datensatz", "tabelle", "datensatz_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    zeitpunkt: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    benutzer: Mapped[str] = mapped_column(String(255))
    db_benutzer: Mapped[str] = mapped_column(String(255))
    aktion: Mapped[str] = mapped_column(String(8))
    tabelle: Mapped[str] = mapped_column(String(64))
    datensatz_id: Mapped[uuid.UUID]
    alt: Mapped[dict[str, Any] | None]
    neu: Mapped[dict[str, Any] | None]
    transaktion_id: Mapped[int] = mapped_column(BigInteger)


AUDITED_TABLES: tuple[str, ...] = tuple(
    sorted(cls.__tablename__ for cls in AuditedEntity.__subclasses__())
)
APPEND_ONLY_TABLES: tuple[str, ...] = (
    "change_log",
    "event",
    "import_lauf",
    "mengen_buchung",
    "material_verbrauch",
    "pruefung",
    "pruefung_merkmal",
)
