# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fehler der Anwendungsfälle; die API übersetzt sie in HTTP-Statuscodes."""


class ServiceError(Exception):
    pass


class NotFoundError(ServiceError):
    """404 – der adressierte Datensatz existiert nicht."""

    def __init__(self, what: str, key: object) -> None:
        super().__init__(f"{what} {key} nicht gefunden")


class InvalidReferenceError(ServiceError):
    """422 – ein Verweis im Request (z. B. material_id) zeigt ins Leere."""


class ConflictError(ServiceError):
    """409 – widerspricht dem aktuellen Zustand (Duplikat, Status, Abhängigkeiten)."""


class VersionConflictError(ServiceError):
    """412 – der Datensatz wurde zwischenzeitlich geändert (If-Match veraltet)."""

    def __init__(self) -> None:
        super().__init__(
            "Der Datensatz wurde zwischenzeitlich geändert. Bitte neu laden und erneut speichern."
        )


class PluginAbgelehnt(ServiceError):
    """422 – ein Plugin lehnt den Schreibvorgang ab; die Transaktion wird zurückgerollt."""

    def __init__(self, meldung: str, *, feld: str | None = None) -> None:
        super().__init__(meldung)
        self.feld = feld
        self.plugin: str | None = None


class SignaturErforderlich(PluginAbgelehnt):
    """428 – ein Plugin verlangt für diesen Schreibvorgang eine elektronische Signatur.

    Der Client wiederholt die Anfrage mit den Headern ``X-MES-Signatur`` (Token einer frischen
    Anmeldung), ``X-MES-Signatur-Bedeutung`` und ``X-MES-Signatur-Kommentar`` (URL-kodiert).
    """

    def __init__(self, bedeutung: str, hinweis: str) -> None:
        super().__init__(hinweis)
        self.bedeutung = bedeutung
