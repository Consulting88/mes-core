# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Beispiel-Plugin „Signatur bei Freigabe“ – zeigt die Signaturpflicht (ADR 0002).

Die Freigabe einer Rezeptur braucht eine elektronische Signatur mit der Bedeutung „Freigabe“
von jemandem, der Rezepturen freigeben darf. Gespeichert wird die Signatur hier nicht – das
ist Sache des Compliance-Moduls; der Änderungslog hält die Freigabe wie gewohnt fest.

Aktivieren: ``app.plugins.beispiele.signatur_freigabe:erstellen`` in ``MES_PLUGINS``.
"""

from app.plugins.api import (
    Permission,
    Plugin,
    PluginAbgelehnt,
    SchreibKontext,
    SignaturErforderlich,
)

BEDEUTUNG = "Freigabe"


class SignaturFreigabe(Plugin):
    name = "signatur-freigabe"
    version = "1.0"
    beschreibung = "Rezeptur-Freigaben werden elektronisch unterschrieben."
    event_typen = frozenset({"rezeptur.freigegeben"})

    async def before_write(self, ctx: SchreibKontext) -> None:
        if not any(e.typ == "rezeptur.freigegeben" for e in ctx.events):
            return
        signatur = ctx.signatur
        if signatur is None or signatur.bedeutung != BEDEUTUNG:
            raise SignaturErforderlich(
                BEDEUTUNG, "Die Freigabe einer Rezeptur wird elektronisch unterschrieben."
            )
        if Permission.REZEPTUR_FREIGEBEN not in signatur.unterzeichner.permissions:
            raise PluginAbgelehnt(
                f"{signatur.unterzeichner.username} darf keine Rezepturen freigeben"
            )


def erstellen() -> SignaturFreigabe:
    return SignaturFreigabe()
