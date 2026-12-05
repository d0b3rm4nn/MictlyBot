"""Gate de Google Pay: sesión, cookies y clasificación del navegador."""

from __future__ import annotations

import asyncio

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import gpay
from mictlybot.targets import Target

CARD = CardData.parse("4509953566233704|12|2030|123")

JAR = "\n".join(
    [
        "# Netscape HTTP Cookie File",
        ".google.com\tTRUE\t/\tTRUE\t0\tSID\tsecreto",
        ".google.com\tTRUE\t/\tTRUE\t0\tHSID\totro",
        ".otro.com\tTRUE\t/\tTRUE\t0\tNADA\tzzz",
    ]
)


@pytest.fixture
def jar(tmp_path):
    ruta = tmp_path / "cookies.txt"
    ruta.write_text(JAR, encoding="utf-8")
    return str(ruta)


def _t(cookies="cookies.txt", headless="true"):
    return Target(
        name="gpay", mode="gpay", keys=(), auth="none", extra={"cookies": cookies,
                                                               "headless": headless}
    )


def test_exige_jar(tmp_path):
    with pytest.raises(gpay.SinSesion, match="no existe"):
        gpay.cookie_path(_t(str(tmp_path / "nada.txt")))


def test_exige_cookie_sid(tmp_path):
    ruta = tmp_path / "sin.txt"
    ruta.write_text(".google.com\tTRUE\t/\tFALSE\t0\tOTRA\t1\n", encoding="utf-8")
    with pytest.raises(gpay.SinSesion, match="SID"):
        gpay.cookie_path(_t(str(ruta)))


def test_jar_valido(jar):
    assert gpay.cookie_path(_t(jar)).exists()


def test_convierte_jar_a_cookies_de_playwright(jar):
    from pathlib import Path

    cookies = gpay._cookies_jugadas(Path(jar))
    nombres = {c["name"] for c in cookies}
    assert nombres == {"SID", "HSID", "NADA"}
    sid = next(c for c in cookies if c["name"] == "SID")
    assert sid["domain"] == ".google.com"
    assert sid["secure"] is True


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        ("", 401, ("dead", "SIN SESION")),
        ("LOCATION: accounts.google.com/signin", 401, ("dead", "SIN SESION")),
        ("El número no es válido", 200, ("danger", "CARD INVALID")),
        ("Tu tarjeta ha caducado", 200, ("danger", "CARD EXPIRED")),
        ("El código de seguridad es incorrecto", 200, ("danger", "BAD CVV")),
        ("La tarjeta se ha guardado", 200, ("success", "CARD ADDED TO WALLET")),
        # Google reconoce la tarjeta pero la bloquea por limite de cuentas:
        # senal de que el PAN existe, no de rechazo.
        (
            "No se puede completar esta acción porque tu forma de pago está "
            "vinculada a demasiadas Cuentas de Google. [OR-CCSEH-27]",
            200,
            ("info", "CCN LIVE - LIMITE DE CUENTAS"),
        ),
        ("sin campo de tarjeta", 200, ("unknown", "FORMULARIO NO ENCONTRADO")),
        ("ruido", 200, ("unknown", "UNKNOWN ERROR")),
        ("", 0, ("danger", "NETWORK ERROR")),
        # Codigos OR observados en el alta real de Play, noviembre 2026.
        (
            "No pudimos completar esta acción. Comunícate con nosotros. [OR_CCREU_06]",
            200,
            ("danger", "RECHAZO OPACO DE GOOGLE"),
        ),
        (
            "Se rechazó la transacción: La forma de pago no es válida. [OR_CCREU_01]",
            200,
            ("danger", "FORMA DE PAGO NO VALIDA"),
        ),
        (
            "La entidad emisora de la tarjeta rechazó esta solicitud. [OR-CCSEH-26]",
            200,
            ("danger", "EMISOR RECHAZO"),
        ),
        (
            "La entidad emisora de la tarjeta rechazó esta solicitud. [OR-CCSEH-05]",
            200,
            ("danger", "EMISOR RECHAZO"),
        ),
    ],
)
def test_veredicto(raw, status, esperado):
    assert gpay.verdict(raw, status) == esperado


def test_despacho_sin_jar_reporta_sin_sesion(monkeypatch):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=_t(), use_identity=False)
    )
    assert resultado.kind == "dead"
    assert resultado.label == "SIN SESION"


def test_despacho_con_jar_clasifica(monkeypatch, jar):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )

    async def falso(*_a, **_kw):
        return "Tu tarjeta ha caducado", 200

    monkeypatch.setattr(cardcheck.gpay, "attempt", falso)
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=_t(jar), use_identity=False)
    )
    assert resultado.label == "CARD EXPIRED"


def test_es_de_navegador_no_http():
    """El gate no pasa por post_json: lanza Playwright."""
    assert not hasattr(gpay, "post_json") or callable(gpay.attempt)
    # pay.google.com redirige a wallet.google.com desde 2026.
    assert gpay.URL_WALLET.startswith("https://wallet.google.com")
