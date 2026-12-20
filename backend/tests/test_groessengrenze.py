# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

from collections.abc import AsyncIterator

from httpx import AsyncClient

MB = 1024 * 1024


async def test_oversized_request_is_stopped_before_it_is_read(client: AsyncClient) -> None:
    gesendet = 0

    async def inhalt() -> AsyncIterator[bytes]:
        nonlocal gesendet
        for _ in range(50):
            gesendet += 1
            yield b"x" * MB

    response = await client.post("/api/v1/materialien", content=inhalt())

    assert response.status_code == 413
    assert gesendet <= 11, "nach der Grenze wird nicht weiter gelesen"


async def test_request_within_the_limit_reaches_the_login_check(client: AsyncClient) -> None:
    response = await client.post("/api/v1/materialien", content=b"x" * MB)
    assert response.status_code == 401
