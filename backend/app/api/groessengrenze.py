# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Größengrenze für Anfragen: greift vor Anmeldung und Route, auch ohne ``Content-Length``."""

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Groessengrenze:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        gelesen = 0

        async def begrenzt() -> Message:
            nonlocal gelesen
            message = await receive()
            if message["type"] == "http.request":
                gelesen += len(message.get("body", b""))
                if gelesen > self.max_bytes:
                    raise HTTPException(413, f"Anfrage größer als {self.max_bytes} Bytes")
            return message

        await self.app(scope, begrenzt, send)
