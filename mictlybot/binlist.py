"""Cliente de respaldo contra binlist.net (sin clave, sin cuota dura).

Es una alternativa a BinCheck.io para cuando la cuota de RapidAPI se agota o la
clave falta. Misma interfaz pública que `BinCheckClient` (`lookup`, `aclose`),
así que se puede encadenar sin tocar los llamadores.

binlist.net responde con el formato plano que `_parse` ya tolera: `scheme` es el
esquema y `brand` la submarca, `bank.name` el emisor.

Límite real: binlist rate-limita por IP y no da una cuota holgada, así que se
usa su caché (TTL corto) y se prefiere BinCheck primero.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from .bincheck import (
    TIMEOUT_SECONDS,
    BinError,
    BinInfo,
    BinNotFound,
    BinRateLimited,
    _parse,
)
from .cache import TTLCache

BASE_URL = "https://lookup.binlist.net/"


class BinListClient:
    def __init__(
        self,
        cache: TTLCache,
        user_agent: str,
        client: httpx.AsyncClient | None = None,
        proxy_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self._cache = cache
        self._user_agent = user_agent
        self._client = client
        self._owns_client = client is None
        self._proxy_provider = proxy_provider

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            proxy = self._proxy_provider() if self._proxy_provider else None
            self._client = httpx.AsyncClient(
                timeout=TIMEOUT_SECONDS, proxy=proxy, follow_redirects=True
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def lookup(self, bin_number: str) -> tuple[Any, bool]:
        cached = self._cache.get(bin_number)
        if cached is not None:
            info = cached if isinstance(cached, BinInfo) else BinInfo.from_dict(cached)
            return info, True

        client = await self._get_client()
        try:
            response = await client.get(
                f"{BASE_URL}{bin_number}",
                headers={
                    "Accept": "application/json",
                    "Accept-Version": "3",
                    "User-Agent": self._user_agent,
                },
            )
        except httpx.HTTPError as exc:
            raise BinError(f"Fallo de conexión con binlist: {exc}") from exc

        if response.status_code == 404:
            raise BinNotFound(f"No se encontró información para `{bin_number}`.")
        if response.status_code == 429:
            raise BinRateLimited("binlist está limitando las consultas.")
        if response.status_code != 200:
            raise BinError(f"binlist respondió HTTP {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise BinError("binlist devolvió una respuesta ilegible.") from exc
        if not isinstance(data, dict) or not data:
            raise BinNotFound(f"No se encontró información para `{bin_number}`.")

        info = _parse(bin_number, data)
        self._cache.set(bin_number, info.as_dict())
        return info, False
