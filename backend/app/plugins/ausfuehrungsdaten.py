# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ausführung eines Auftrags für Plugins lesen (öffentlich über :mod:`app.plugins.api`).

Liefert alles, was zu einem Auftrag am Terminal festgehalten wurde – als JSON-fähiges
Wörterbuch (Mengen als Text, Zeiten als ISO-8601 in UTC), z. B. als Grundlage für einen
elektronischen Chargenbericht. Gelesen wird in der übergebenen Session, in ``before_write``
also mit dem Stand der laufenden Transaktion.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ausfuehrung

FORMAT = 1
"""Version der Struktur; steigt, wenn sich Felder ändern."""


def _zahl(wert: Decimal | None) -> str | None:
    return None if wert is None else format(wert.normalize(), "f")


def _zeit(wert: datetime | None) -> str | None:
    return None if wert is None else wert.astimezone(UTC).isoformat()


async def ausfuehrung_lesen(session: AsyncSession, auftrag_id: uuid.UUID) -> dict[str, Any]:
    """Auftrag, Rezeptur, Schritte mit Soll/Ist, Mengen, Chargen und Stillstände."""
    a = await ausfuehrung._lade(session, auftrag_id)
    u = a.uebersicht
    return {
        "format": FORMAT,
        "auftrag": {
            "id": str(u.auftrag.id),
            "erp_nr": u.auftrag.erp_nr,
            "status": u.auftrag.status,
            "sollmenge": _zahl(u.auftrag.sollmenge),
            "termin": _zeit(u.auftrag.termin),
        },
        "material": {
            "id": str(u.material.id),
            "nummer": u.material.nummer,
            "bezeichnung": u.material.bezeichnung,
            "einheit": u.material.einheit,
        },
        "rezeptur": {
            "id": str(u.rezeptur.id),
            "bezeichnung": u.rezeptur.bezeichnung,
            "version": u.rezeptur.version_nr,
            "status": u.rezeptur.status,
        },
        "linie": (
            {"uns_pfad": u.equipment.uns_pfad, "bezeichnung": u.equipment.bezeichnung}
            if u.equipment
            else None
        ),
        "rueckmeldung": (
            {
                "start": _zeit(a.rueckmeldung.start),
                "ende": _zeit(a.rueckmeldung.ende),
                "istmenge": _zahl(a.rueckmeldung.istmenge),
                "ausschuss": _zahl(a.rueckmeldung.ausschuss),
            }
            if a.rueckmeldung
            else None
        ),
        "schritte": [
            {
                "nr": s.segment.reihenfolge,
                "bezeichnung": s.segment.bezeichnung,
                "anweisung": s.segment.anweisung,
                "quittierpflicht": s.segment.quittierpflicht,
                "sollparameter": [
                    {
                        "name": p.name,
                        "soll": _zahl(p.sollwert),
                        "einheit": p.einheit,
                        "min": _zahl(p.toleranz_min),
                        "max": _zahl(p.toleranz_max),
                        "quelle": p.quelle,
                    }
                    for p in s.sollparameter
                ],
                "quittung": (
                    {
                        "zeitpunkt": _zeit(s.quittung.quittiert_am),
                        "benutzer": s.quittung.benutzer,
                        "istwerte": dict(s.quittung.istwerte),
                        "herkunft": dict(s.quittung.herkunft),
                        "abweichung": s.quittung.abweichung,
                        "kommentar": s.quittung.kommentar,
                    }
                    if s.quittung
                    else None
                ),
            }
            for s in a.schritte
        ],
        "buchungen": [
            {
                "zeitpunkt": _zeit(b.zeitpunkt),
                "menge": _zahl(b.menge),
                "ausschuss": _zahl(b.ausschuss),
                "kommentar": b.kommentar,
                "benutzer": b.benutzer,
            }
            for b in a.buchungen
        ],
        "verbrauch": [
            {
                "zeitpunkt": _zeit(v.buchung.zeitpunkt),
                "material_id": str(v.lot.material_id),
                "charge": v.lot.chargennr,
                "menge": _zahl(v.buchung.menge),
                "kommentar": v.buchung.kommentar,
                "benutzer": v.buchung.benutzer,
            }
            for v in a.chargen.verbraeuche
        ],
        "positionen": [
            {
                "nummer": p.nummer,
                "bezeichnung": p.bezeichnung,
                "einheit": p.einheit,
                "chargenpflichtig": p.chargenpflichtig,
                "soll": _zahl(p.soll),
            }
            for p in a.chargen.positionen
        ],
        "erzeugnis_charge": a.chargen.erzeugnis.chargennr if a.chargen.erzeugnis else None,
        "stillstaende": [
            {
                "beginn": _zeit(st.stillstand.beginn),
                "ende": _zeit(st.stillstand.ende),
                "grund": st.grund.code,
                "grund_bezeichnung": st.grund.bezeichnung,
                "geplant": st.grund.geplant,
                "kommentar": st.stillstand.kommentar,
                "benutzer": st.stillstand.benutzer,
            }
            for st in a.stillstaende
        ],
    }
