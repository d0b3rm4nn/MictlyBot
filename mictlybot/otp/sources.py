"""Fuentes automáticas de OTP."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress

import httpx

FIVESIM = "https://5sim.net/v1"


class WebhookOtpSource:
    """Cola alimentada por una app Android que reenvía los SMS del banco."""

    def __init__(self, queue: asyncio.Queue[str]) -> None:
        self._queue = queue

    async def next_code(self, timeout: float) -> str | None:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout)
        except asyncio.TimeoutError:
            return None


class FiveSimOtpSource:
    """Solo útil si el número de la tarjeta es uno que controlas.

    Compra una activación por intento: si el ACS rechaza el código, el
    reintento necesita un número nuevo, no el mismo ya gastado.
    """

    def __init__(
        self,
        token: str,
        country: str = "mexico",
        product: str = "any",
        on_number: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._token = token
        self._on_number = on_number
        self._country = country
        self._product = product
        self._order_id: int | None = None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}

    async def _buy(self, client: httpx.AsyncClient) -> int | None:
        path = f"/user/buy/activation/{self._country}/any/{self._product}"
        try:
            response = await client.get(f"{FIVESIM}{path}", headers=self._headers)
            response.raise_for_status()
            payload = response.json()
            self._order_id = int(payload["id"])
            numero = str(payload.get("phone") or "")
            if numero and self._on_number is not None:
                with suppress(Exception):
                    await self._on_number(numero)
        except (httpx.HTTPError, ValueError, KeyError):
            return None
        return self._order_id

    async def _poll(self, client: httpx.AsyncClient, order: int) -> str | None:
        with suppress(httpx.HTTPError, ValueError):
            response = await client.get(f"{FIVESIM}/user/check/{order}", headers=self._headers)
            sms = response.json().get("sms") or []
            if sms:
                return str(sms[-1]["code"])
        return None

    async def _release(self, client: httpx.AsyncClient, order: int, *, cancel: bool) -> None:
        verb = "cancel" if cancel else "finish"
        with suppress(httpx.HTTPError):
            await client.get(f"{FIVESIM}/user/{verb}/{order}", headers=self._headers)

    async def next_code(self, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        async with httpx.AsyncClient(timeout=15.0) as client:
            order = await self._buy(client)
            if order is None:
                return None
            while time.monotonic() < deadline:
                code = await self._poll(client, order)
                if code:
                    return code
                await asyncio.sleep(3.0)
            await self._release(client, order, cancel=True)
            self._order_id = None
            return None

    async def release(self, *, cancel: bool) -> None:
        if self._order_id is None:
            return
        async with httpx.AsyncClient(timeout=10.0) as client:
            await self._release(client, self._order_id, cancel=cancel)
        self._order_id = None
