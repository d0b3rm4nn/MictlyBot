"""Cadena de fuentes de BIN: BinCheck primero, binlist de respaldo.

Cada fuente tiene su propio comportamiento de error y el llamador solo debe ver
el resultado normalizado. Reglas:

- `BinNotFound` (404) es definitivo: si el prefijo no existe, no se reintenta en
  la otra fuente.
- `BinRateLimited` (429) y `BinAuthError` (sin clave, clave muerta) sí caen a la
  siguiente fuente, porque son fallos del proveedor, no del BIN.
- Si todas las fuentes fallan por proveedor, se propaga el último error.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from .bincheck import BinAuthError, BinError, BinNotFound, BinRateLimited

log = logging.getLogger(__name__)


class FuenteBin(Protocol):
    async def lookup(self, bin_number: str) -> tuple[Any, bool]: ...


class BinSourceChain:
    def __init__(self, fuentes: list[FuenteBin]) -> None:
        if not fuentes:
            raise ValueError("La cadena necesita al menos una fuente.")
        self._fuentes = fuentes

    @property
    def nombre(self) -> str:
        return "+".join(type(f).__name__ for f in self._fuentes)

    async def lookup(self, bin_number: str) -> tuple[Any, bool]:
        ultimo: BinError | None = None
        for fuente in self._fuentes:
            try:
                return await fuente.lookup(bin_number)
            except BinNotFound:
                raise
            except (BinRateLimited, BinAuthError) as exc:
                log.info("%s no sirve (%s); siguiente fuente", type(fuente).__name__, exc)
                ultimo = exc
                continue
            except BinError as exc:
                log.info("%s fallo (%s); siguiente fuente", type(fuente).__name__, exc)
                ultimo = exc
                continue
        raise ultimo or BinError("Ninguna fuente de BIN respondió.")

    async def aclose(self) -> None:
        for fuente in self._fuentes:
            cerrar = getattr(fuente, "aclose", None)
            if cerrar is not None:
                await cerrar()
