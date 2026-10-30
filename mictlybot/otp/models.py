"""Modelos del flujo OTP. Dominio puro, sin Playwright."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit


@dataclass(slots=True)
class Challenge:
    kind: str  # "redirect" | "sdk"
    acs_url: str
    source: str = ""
    livemode: bool = True
    return_url: str = ""

    @property
    def acs_host(self) -> str:
        """Host del ACS: lo que hay que abandonar para dar por resuelto."""
        try:
            return (urlsplit(self.acs_url).hostname or "").lower()
        except ValueError:
            return ""


@dataclass(slots=True)
class OtpOutcome:
    kind: str  # authenticated | frictionless | failed | timeout | no_form | error
    detail: str = ""
    final_url: str = ""

    @property
    def ok(self) -> bool:
        return self.kind in {"authenticated", "frictionless"}


class OtpSource(Protocol):
    async def next_code(self, timeout: float) -> str | None: ...


Publish = Callable[[asyncio.Future[str] | None], None]


class ManualOtpSource:
    """El código lo escribe el usuario en el chat.

    Cada llamada a next_code abre un future nuevo y lo publica, así que un
    reintento espera un código distinto en vez de releer el anterior.
    """

    def __init__(self, publish: Publish) -> None:
        self._publish = publish

    async def next_code(self, timeout: float) -> str | None:
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._publish(future)
        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout)
        except asyncio.TimeoutError:
            return None
