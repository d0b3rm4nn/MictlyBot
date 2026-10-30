"""Cerrojos por perfil de Chromium.

Un user_data_dir persistente solo admite un proceso a la vez: el segundo
lanzamiento muere contra el ProcessSingleton. El cerrojo va por ruta, no por
usuario, porque el perfil se deriva del PAN.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path


class ProfileBusy(RuntimeError):
    """No se pudo tomar el cerrojo del perfil en el plazo."""


class ProfileLocks:
    """Cerrojos asyncio con limpieza: sin la cuenta, el diccionario crece."""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._users: dict[str, int] = {}
        self._guard = asyncio.Lock()

    @asynccontextmanager
    async def hold(self, path: Path, timeout: float = 90.0) -> AsyncIterator[None]:
        key = str(path)
        async with self._guard:
            lock = self._locks.setdefault(key, asyncio.Lock())
            self._users[key] = self._users.get(key, 0) + 1
        try:
            try:
                await asyncio.wait_for(lock.acquire(), timeout)
            except asyncio.TimeoutError as exc:
                raise ProfileBusy(key) from exc
            try:
                yield
            finally:
                lock.release()
        finally:
            async with self._guard:
                self._users[key] -= 1
                if not self._users[key]:
                    self._locks.pop(key, None)
                    self._users.pop(key, None)
