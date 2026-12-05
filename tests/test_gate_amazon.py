"""Gate de Amazon: cookie jar, clasificación y falta de sesión."""

from __future__ import annotations

import asyncio

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import amazon

CARD = CardData.parse("4509953566233704|12|2030|123")

JAR = "\n".join(
    [
        "# Netscape HTTP Cookie File",
        ".amazon.com.mx\tTRUE\t/\tTRUE\t0\tat-acbmx\tTOKEN123",
        ".amazon.com.mx\tTRUE\t/\tTRUE\t0\tsession-id\t111-222",
        ".amazon.com.mx\tTRUE\t/\tTRUE\t0\tubid-acbmx\t123-456",
        ".otro.com\tTRUE\t/\tTRUE\t0\tnada\tzzz",
    ]
)


@pytest.fixture
def jar(tmp_path):
    ruta = tmp_path / "cookies.txt"
    ruta.write_text(JAR, encoding="utf-8")
    return str(ruta)


def _target(cookies="cookies.txt"):
    from mictlybot.targets import Target

    return Target(
        name="amz",
        mode="amazon",
        keys=(),
        auth="none",
        endpoint="https://www.amazon.com.mx/cpe/managepaymentmethods",
        extra={"cookies": cookies, "marketplace": "A1AM78C64UM0Y8"},
    )


def test_lee_solo_cookies_de_amazon(jar):
    cookies = amazon.load_cookies(jar)
    assert cookies == {
        "at-acbmx": "TOKEN123",
        "session-id": "111-222",
        "ubid-acbmx": "123-456",
    }


def test_jar_inexistente(tmp_path):
    with pytest.raises(amazon.SinSesion, match="no existe"):
        amazon.load_cookies(str(tmp_path / "nada.txt"))


def test_jar_sin_sesion(tmp_path):
    ruta = tmp_path / "vacio.txt"
    ruta.write_text(".amazon.com\tTRUE\t/\tFALSE\t0\totra\t1\n", encoding="utf-8")
    with pytest.raises(amazon.SinSesion, match="no trae cookies"):
        amazon.load_cookies(str(ruta))


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        # 302 al wallet = alta aceptada; 302 a signin = sesion vencida.
        (
            "LOCATION: https://www.amazon.com.mx/cpe/yourpayments/wallet",
            302,
            ("success", "CARD ADDED"),
        ),
        (
            "LOCATION: https://www.amazon.com.mx/ap/signin?openid=x",
            302,
            ("dead", "SIN SESION"),
        ),
        ("", 302, ("dead", "SIN SESION")),
        ('<a href="/ap/signin">entrar</a>', 200, ("dead", "SIN SESION")),
        ("El número de tarjeta no es válido", 200, ("danger", "INCORRECT NUMBER")),
        ("security code is not valid", 200, ("info", "CCN LIVE - BAD CVV")),
        ("Su tarjeta se ha añadido correctamente", 200, ("success", "CVV MATCHED")),
        ("<html>wallet</html>", 200, ("info", "CCN LIVE")),
        ("<html>wallet</html>", 404, ("unknown", "UNKNOWN ERROR")),
        ("", 0, ("danger", "NETWORK ERROR")),
    ],
)
def test_veredicto(raw, status, esperado):
    assert amazon.verdict(raw, status) == esperado


def test_payload_usa_los_campos_reales():
    cuerpo = amazon._payload(CARD, {"firstname": "ANA", "lastname": "DIAZ"})
    assert cuerpo["addCreditCardNumber"] == "4509953566233704"
    assert cuerpo["addCreditCardVerificationNumber"] == "123"
    assert cuerpo["addCreditCardName"] == "ANA DIAZ"
    assert cuerpo["cpe_add_card"] == "1"


def test_despacho_sin_jar_reporta_sin_sesion(monkeypatch):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=_target(), use_identity=False)
    )
    assert resultado.kind == "dead"
    assert resultado.label == "SIN SESION"


def test_despacho_con_jar_clasifica(monkeypatch, jar):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )

    async def fake_attempt(*_a, **_kw):
        return "El número de tarjeta no es válido", 200

    monkeypatch.setattr(cardcheck.amazon, "attempt", fake_attempt)
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=_target(jar), use_identity=False)
    )
    assert resultado.label == "INCORRECT NUMBER"


def test_attempt_envia_cookie_y_form(monkeypatch, jar):
    visto = {}

    class Respuesta:
        status_code = 200
        text = "Su tarjeta se ha añadido"

    class Cliente:
        async def post(self, url, **kw):
            visto["url"] = url
            visto["headers"] = kw["headers"]
            visto["data"] = kw["data"]
            return Respuesta()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(amazon.httpx, "AsyncClient", lambda **_kw: Cliente())
    raw, status = asyncio.run(
        amazon.attempt(CARD, {}, _target(jar), "", None, 30.0)
    )

    assert "at-acbmx=TOKEN123" in visto["headers"]["cookie"]
    assert visto["data"]["addCreditCardNumber"] == "4509953566233704"
    assert amazon.verdict(raw, status) == ("success", "CVV MATCHED")
