# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store-and-forward: Jeder Messwert geht zuerst in SQLite und wird erst nach dem MQTT-Ack
gelöscht. Fällt der Broker oder das Netz aus, geht nichts verloren und die Reihenfolge bleibt.

Bei Überlauf (``max_eintraege``) fallen die ältesten Werte weg – lieber Lücke als volle Platte.
"""

import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Eintrag:
    id: int
    topic: str
    payload: bytes


class Puffer:
    def __init__(self, path: Path, max_eintraege: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS puffer ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL, payload BLOB NOT NULL)"
        )
        self._max = max_eintraege
        self.neu = asyncio.Event()
        """Gesetzt, sobald etwas zum Senden ansteht."""
        self.verworfen = 0
        if self.anzahl():
            self.neu.set()

    def anhaengen(self, topic: str, payload: bytes) -> None:
        self._db.execute("INSERT INTO puffer (topic, payload) VALUES (?, ?)", (topic, payload))
        ueberhang = self.anzahl() - self._max
        if ueberhang > 0:
            self._db.execute(
                "DELETE FROM puffer WHERE id IN (SELECT id FROM puffer ORDER BY id LIMIT ?)",
                (ueberhang,),
            )
            if self.verworfen == 0:
                logger.warning("Puffer voll (%d Werte) – älteste Werte werden verworfen", self._max)
            self.verworfen += ueberhang
        self.neu.set()

    def naechste(self, anzahl: int) -> list[Eintrag]:
        rows = self._db.execute(
            "SELECT id, topic, payload FROM puffer ORDER BY id LIMIT ?", (anzahl,)
        ).fetchall()
        return [Eintrag(*row) for row in rows]

    def bestaetigt(self, bis_id: int) -> None:
        self._db.execute("DELETE FROM puffer WHERE id <= ?", (bis_id,))
        if not self.anzahl():
            self.neu.clear()

    def anzahl(self) -> int:
        (n,) = self._db.execute("SELECT count(*) FROM puffer").fetchone()
        return int(n)

    def close(self) -> None:
        self._db.close()
