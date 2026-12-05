"""Cadena de fuentes de BIN: respaldo ante fallo del proveedor, no ante 404."""

from __future__ import annotations

import asyncio

import pytest

from mictlybot.bincheck import (
    BinAuthError,
    BinError,
    BinInfo,
    BinNotFound,
    BinRateLimited,
)
from mictlybot.binsource import BinSourceChain

INFO = BinInfo(
    bin_number="530346",
    bank="BANCO",
    country="Mexico",
    country_code="MX",
    emoji="🇲🇽",
    scheme="MASTERCARD",
    card_type="CREDIT",
    brand="STANDARD",
    prepaid=False,
)


class Fuente:
    def __init__(self, exc=None, resultado=(INFO, False)):
        self.exc = exc
        self.resultado = resultado
        self.llamadas = 0
        self.cerrada = False

    async def lookup(self, _bin):
        self.llamadas += 1
        if self.exc:
            raise self.exc
        return self.resultado

    async def aclose(self):
        self.cerrada = True


def test_sin_fuentes_falla():
    with pytest.raises(ValueError):
        BinSourceChain([])


def test_primera_fuente_gana():
    primera, segunda = Fuente(), Fuente()
    info, _ = asyncio.run(BinSourceChain([primera, segunda]).lookup("530346"))
    assert info.bank == "BANCO"
    assert segunda.llamadas == 0


@pytest.mark.parametrize(
    "exc", [BinRateLimited("cuota"), BinAuthError("sin clave"), BinError("boom")]
)
def test_fallos_de_proveedor_caen_a_la_siguiente(exc):
    primera, segunda = Fuente(exc=exc), Fuente()
    info, _ = asyncio.run(BinSourceChain([primera, segunda]).lookup("530346"))
    assert info.bank == "BANCO"
    assert primera.llamadas == 1 and segunda.llamadas == 1


def test_404_es_definitivo():
    primera, segunda = Fuente(exc=BinNotFound("no existe")), Fuente()
    with pytest.raises(BinNotFound):
        asyncio.run(BinSourceChain([primera, segunda]).lookup("000000"))
    assert segunda.llamadas == 0


def test_todas_fallan_propaga_el_ultimo():
    cadena = BinSourceChain(
        [Fuente(exc=BinRateLimited("a")), Fuente(exc=BinAuthError("b"))]
    )
    with pytest.raises(BinAuthError):
        asyncio.run(cadena.lookup("530346"))


def test_aclose_cierra_todas():
    a, b = Fuente(), Fuente()
    asyncio.run(BinSourceChain([a, b]).aclose())
    assert a.cerrada and b.cerrada


def test_nombre_de_la_cadena():
    assert "Fuente" in BinSourceChain([Fuente()]).nombre


# --- binlist: mismo contrato de caché que bincheck (dict, no objeto) ---


def test_binlist_cachea_como_dict():
    import httpx

    from mictlybot.binlist import BinListClient as Cliente
    from mictlybot.cache import TTLCache

    llamadas = []

    def handler(request):
        llamadas.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "scheme": "mastercard",
                "type": "credit",
                "brand": "Standard",
                "country": {"alpha2": "MX", "name": "Mexico"},
                "bank": {"name": "STORI"},
            },
        )

    transporte = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cliente = Cliente(cache=TTLCache(60), user_agent="t", client=transporte)

    async def correr():
        info, cacheado = await cliente.lookup("530346")
        primera = (info.bank, cacheado)
        info2, cacheado2 = await cliente.lookup("530346")
        return primera, (info2.bank, cacheado2)

    (banco, cacheado), (banco2, cacheado2) = asyncio.run(correr())
    assert banco == "STORI" and cacheado is False
    assert banco2 == "STORI" and cacheado2 is True
    assert len(llamadas) == 1


def test_binlist_404_y_429():
    import httpx

    from mictlybot.binlist import BinListClient as Cliente
    from mictlybot.cache import TTLCache

    def cliente(codigo):
        transporte = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(codigo))
        )
        return Cliente(cache=TTLCache(60), user_agent="t", client=transporte)

    with pytest.raises(BinNotFound):
        asyncio.run(cliente(404).lookup("000000"))
    with pytest.raises(BinRateLimited):
        asyncio.run(cliente(429).lookup("530346"))
