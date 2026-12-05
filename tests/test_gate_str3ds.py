"""Gate de Stripe 3DS2: niveles, veredicto y detección de errores."""

from __future__ import annotations

import asyncio
import json

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import GATES, str3ds

CARD = CardData.parse("340135175465015|06|2034|8384")

PM_OK = {
    "id": "pm_1",
    "card": {
        "brand": "amex",
        "country": "MX",
        "funding": "credit",
        "three_d_secure_usage": {"supported": True},
        "checks": {"cvc_check": None},
    },
}


def _target(**extra):
    from mictlybot.targets import Target

    return Target(
        name="str3ds", mode="str3ds", keys=("pk_live_x",), extra=extra or {}
    )


class _Cliente:
    """AsyncClient falso: responde por ruta con la cola dada."""

    def __init__(self, respuestas):
        self.respuestas = respuestas
        self.visto = []

    async def post(self, url, **kw):
        self.visto.append({"url": url, "data": kw.get("data"), "auth": kw.get("auth")})

        class R:
            def __init__(self, par):
                self.status_code, self.text = par

        return R(self.respuestas.pop(0))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def _montar(monkeypatch, respuestas):
    cliente = _Cliente(respuestas)
    monkeypatch.setattr(str3ds.httpx, "AsyncClient", lambda **_kw: cliente)
    return cliente


def test_nivel_tokenize_no_crea_intent(monkeypatch):
    cliente = _montar(monkeypatch, [
        (200, json.dumps(PM_OK)),
        (200, json.dumps({"id": "ctoken_1"})),
    ])
    raw, status = asyncio.run(
        str3ds.attempt(CARD, {}, _target(), "pk_live_x", None, 10.0)
    )

    assert status == 200
    assert [c["url"].rsplit("/", 1)[-1] for c in cliente.visto] == [
        "payment_methods",
        "confirmation_tokens",
    ]
    assert json.loads(raw)["ctoken"] == "ctoken_1"
    assert str3ds.verdict(raw, status) == ("info", "TOKENIZADA · 3DS SOPORTADO")


def test_nivel_3ds_sin_sk_no_inventa_payatt(monkeypatch):
    _montar(monkeypatch, [
        (200, json.dumps(PM_OK)),
        (200, json.dumps({"id": "ctoken_1"})),
    ])
    raw, status = asyncio.run(
        str3ds.attempt(CARD, {}, _target(), "pk_live_x", None, 10.0, level="3ds")
    )

    payload = json.loads(raw)
    assert payload["stage"] == "sin_sk"
    assert payload["payatt"] == ""
    assert str3ds.verdict(raw, status) == ("info", "SIN sk_ · 3DS SOPORTADO")


def test_nivel_3ds_con_sk_extrae_payatt(monkeypatch):
    intent = {
        "id": "pi_1",
        "status": "requires_action",
        "next_action": {"use_stripe_sdk": {"three_d_secure_2_source": "payatt_1"}},
        "card": PM_OK["card"],
    }
    cliente = _montar(monkeypatch, [
        (200, json.dumps(PM_OK)),
        (200, json.dumps({"id": "ctoken_1"})),
        (200, json.dumps(intent)),
    ])
    raw, status = asyncio.run(
        str3ds.attempt(
            CARD, {}, _target(secret_key="sk_live_y"), "pk_live_x", None, 10.0,
            level="3ds",
        )
    )

    assert cliente.visto[-1]["url"].endswith("/payment_intents")
    assert cliente.visto[-1]["auth"] == ("sk_live_y", "")
    assert json.loads(raw)["payatt"] == "payatt_1"
    assert str3ds.verdict(raw, status) == ("info", "RETO 3DS PENDIENTE")


def test_frictionless_cuenta_como_exito(monkeypatch):
    intent = {"id": "pi_1", "status": "succeeded", "card": PM_OK["card"]}
    _montar(monkeypatch, [
        (200, json.dumps(PM_OK)),
        (200, json.dumps({"id": "ctoken_1"})),
        (200, json.dumps(intent)),
    ])
    raw, status = asyncio.run(
        str3ds.attempt(
            CARD, {}, _target(secret_key="sk_live_y"), "pk_live_x", None, 10.0,
            level="3ds",
        )
    )
    assert str3ds.verdict(raw, status) == ("success", "FRICTIONLESS · SIN RETO 3DS")


@pytest.mark.parametrize(
    ("codigo", "esperado"),
    [
        ("incorrect_number", ("danger", "INCORRECT NUMBER")),
        ("expired_card", ("danger", "CARD EXPIRED")),
        ("incorrect_cvc", ("info", "CCN LIVE · BAD CVV")),
        ("do_not_honor", ("danger", "DO NOT HONOR")),
        ("secret_key_required", ("info", "NIVEL 3DS SIN sk_")),
    ],
)
def test_errores_de_stripe(codigo, esperado):
    cuerpo = json.dumps({"error": {"code": codigo, "message": codigo}})
    assert str3ds.verdict(cuerpo, 402) == esperado


def test_status_cero_es_red():
    assert str3ds.verdict("ERROR: timeout", 0) == ("danger", "NETWORK ERROR")


def test_clave_revocada_es_dead():
    assert str3ds.is_dead("", 401)
    assert str3ds.is_dead('{"error":{"code":"api_key_expired"}}', 403)


def test_monto_se_ancla_al_minimo_por_moneda():
    assert str3ds._monto(_target()) == (1000, "mxn")
    assert str3ds._monto(_target(amount="1000")) == (1000, "mxn")
    # Por debajo del mínimo se sube: Stripe responde amount_too_small.
    assert str3ds._monto(_target(amount="1")) == (1000, "mxn")
    assert str3ds._monto(_target(amount="5000")) == (5000, "mxn")
    assert str3ds._monto(_target(currency="USD", amount="10")) == (50, "usd")
    assert str3ds._monto(_target(currency="gbp")) == (30, "gbp")
    assert str3ds._monto(_target(amount="no-numero")) == (1000, "mxn")


def test_el_intent_usa_el_monto_del_perfil(monkeypatch):
    intent = {"id": "pi_1", "status": "requires_action", "amount": 1000,
              "currency": "mxn", "card": PM_OK["card"],
              "next_action": {"use_stripe_sdk": {"three_d_secure_2_source": "payatt_1"}}}
    cliente = _montar(monkeypatch, [
        (200, json.dumps(PM_OK)),
        (200, json.dumps({"id": "ctoken_1"})),
        (200, json.dumps(intent)),
    ])
    asyncio.run(
        str3ds.attempt(
            CARD, {}, _target(secret_key="sk_live_y", amount="1000"),
            "pk_live_x", None, 10.0, level="3ds",
        )
    )
    cuerpo = cliente.visto[-1]["data"]
    assert cuerpo["amount"] == "1000"
    assert cuerpo["currency"] == "mxn"


def test_despacho_usa_el_gate_str3ds(monkeypatch):
    """check_card debe pasar level="3ds" cuando el nivel es charge."""

    visto = {}

    async def fake_attempt(*_a, **kw):
        visto.update(kw)
        return json.dumps({"stage": "intent", "pm": "pm_1", "three_d_secure": True}), 200

    monkeypatch.setattr(GATES["str3ds"], "attempt", fake_attempt)
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )

    for level, esperado in (("charge", "3ds"), ("tokenize", "tokenize")):
        visto.clear()
        asyncio.run(
            cardcheck.check_card(
                CARD, target=_target(), use_identity=False, level=level
            )
        )
        assert visto["level"] == esperado
