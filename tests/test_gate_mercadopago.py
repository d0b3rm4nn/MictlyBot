"""Gate de MercadoPago: clasificación de status_detail y flujo de dos pasos."""

from __future__ import annotations

import asyncio
import json

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import mercadopago

CARD = CardData.parse("5303460000000009|12|2030|123")


def _target(**extra):
    from mictlybot.targets import Target

    return Target(name="mp", mode="mercadopago", keys=("APP_USR-1",), extra=extra)


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("cc_rejected_bad_filled_security_code", ("info", "CCN LIVE")),
        ("cc_rejected_insufficient_amount", ("info", "INSUFFICIENT FUNDS")),
        ("cc_rejected_bad_filled_date", ("danger", "BAD EXPIRY")),
        ("cc_rejected_bad_filled_card_number", ("danger", "INCORRECT NUMBER")),
        ("cc_rejected_card_disabled", ("info", "CARD DISABLED")),
        ("cc_rejected_high_risk", ("info", "HIGH RISK")),
        ("cc_rejected_other_reason", ("danger", "OTHER REASON")),
    ],
)
def test_veredicto_por_detalle(detail, expected):
    raw = json.dumps({"status": "rejected", "status_detail": detail})
    assert mercadopago.verdict(raw) == expected


def test_aprobado_es_success():
    raw = json.dumps({"status": "approved", "status_detail": "accredited"})
    assert mercadopago.verdict(raw) == ("success", "CVV MATCHED")


def test_en_proceso_no_es_verde_ni_rojo():
    raw = json.dumps({"status": "in_process", "status_detail": "pending_contingency"})
    assert mercadopago.verdict(raw)[0] == "info"


def test_tokenizacion_invalida_no_llega_al_pago():
    raw = json.dumps(
        {
            "message": "Invalid card_number_validation",
            "error": "bad_request",
            "status": 400,
            "cause": [{"code": 3034}],
        }
    )
    assert mercadopago.verdict(raw) == ("danger", "INCORRECT NUMBER")


def test_cuerpo_no_json_no_revienta():
    assert mercadopago.verdict("<html>502</html>") == ("unknown", "UNKNOWN ERROR")
    assert mercadopago.verdict("") == ("unknown", "UNKNOWN ERROR")


def test_clave_muerta_por_401_o_access_denied():
    assert mercadopago.is_dead("", 401)
    assert mercadopago.is_dead('{"message":"access denied"}', 403)
    assert not mercadopago.is_dead('{"status":"rejected"}', 201)


def test_monto_minimo_se_respeta():
    assert mercadopago._amount(_target()) == mercadopago.MIN_AMOUNT
    assert mercadopago._amount(_target(amount="5")) == mercadopago.MIN_AMOUNT
    assert mercadopago._amount(_target(amount="50")) == 50.0


def test_el_cobro_omite_payment_method_id(monkeypatch):
    """/v1/payment_methods enumera todas las marcas del BIN; se deja que
    MercadoPago deduzca la correcta a partir del token."""
    enviado = {}

    class Respuesta:
        status_code = 201
        text = '{"status":"approved"}'

        def json(self):
            return {"id": "tok_1"}

    class Cliente:
        async def post(self, url, **kw):
            if url.endswith("/card_tokens"):
                return Respuesta()
            enviado.update(kw["json"])
            return Respuesta()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(
        mercadopago.httpx, "AsyncClient", lambda **_kw: Cliente()
    )
    asyncio.run(mercadopago.attempt(CARD, {}, _target(), "t", None, 30.0))

    assert "payment_method_id" not in enviado
    assert enviado["token"] == "tok_1"
    assert enviado["transaction_amount"] == mercadopago.MIN_AMOUNT
    assert enviado["capture"] is False


def test_nivel_tokenize_no_cobra(monkeypatch):
    """Sin `charge` solo se llama a /card_tokens: cero comision."""
    rutas = []

    class Respuesta:
        status_code = 201
        text = '{"id":"tok_1","luhn_validation":true}'

        def json(self):
            return {"id": "tok_1", "luhn_validation": True}

    class Cliente:
        async def post(self, url, **_kw):
            rutas.append(url)
            return Respuesta()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(mercadopago.httpx, "AsyncClient", lambda **_kw: Cliente())
    raw, _status = asyncio.run(
        mercadopago.attempt(CARD, {}, _target(), "t", None, 30.0, level="tokenize")
    )

    assert len(rutas) == 1
    assert rutas[0].endswith("/card_tokens")
    assert mercadopago.verdict_token(raw) == ("info", "TOKENIZADA")


def test_veredicto_token_detecta_luhn_y_cvv():
    assert mercadopago.verdict_token('{"luhn_validation":false}') == (
        "danger",
        "LUHN FAILED",
    )
    assert mercadopago.verdict_token('{"require_esc":true}') == ("info", "REQUIRES CVV")
    assert mercadopago.verdict_token('{"message":"invalid_expiration"}')[1] == (
        "BAD EXPIRY"
    )


def test_nivel_por_defecto_sale_del_perfil(monkeypatch):
    """Sin `level` explicito, check_card toma extra.level del perfil."""
    visto = {}

    async def fake_attempt(*_a, **kw):
        visto.update(kw)
        return '{"id":"t"}', 201

    monkeypatch.setattr(cardcheck.mercadopago, "attempt", fake_attempt)
    asyncio.run(
        cardcheck.check_card(
            CARD, target=_target(level="tokenize"), use_identity=False
        )
    )
    assert visto["level"] == "tokenize"


def test_reintenta_capturando_si_la_cuenta_no_difiere(monkeypatch):
    """400 cause 2077: se emite otro token y se cobra con capture=true."""
    tokens = []
    pagos = []

    class Respuesta:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.text = text

        def json(self):
            return json.loads(self.text)

    class Cliente:
        async def post(self, url, **kw):
            if url.endswith("/card_tokens"):
                tokens.append(kw["json"]["card_number"])
                return Respuesta(201, json.dumps({"id": "tok_nuevo"}))
            pagos.append(kw["json"]["capture"])
            if kw["json"]["capture"] is False:
                return Respuesta(
                    400,
                    json.dumps(
                        {
                            "message": mercadopago.DEFERRED_OFF,
                            "error": "bad_request",
                            "status": 400,
                        }
                    ),
                )
            return Respuesta(201, json.dumps({"status": "approved"}))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(mercadopago.httpx, "AsyncClient", lambda **_kw: Cliente())
    raw, status = asyncio.run(mercadopago.attempt(CARD, {}, _target(), "t", None, 30.0))

    assert pagos == [False, True]
    assert len(tokens) == 2
    assert status == 201
    assert mercadopago.verdict(raw) == ("success", "CVV MATCHED")


def test_veredicto_iso54_es_tarjeta_vencida():
    """MercadoPago rotula `bad_filled_date`; el ISO 54 lo confirma."""
    cuerpo = json.dumps(
        {
            "status": "rejected",
            "status_detail": "cc_rejected_bad_filled_date",
            "additional_info": {"iso_response_code": "54"},
        }
    )
    assert mercadopago.verdict(cuerpo) == ("danger", "EXPIRED CARD (ISO 54)")


def test_veredicto_captura_diferida_no_soportada():
    cuerpo = json.dumps({"message": mercadopago.DEFERRED_OFF, "status": 400})
    assert mercadopago.verdict(cuerpo) == ("danger", "NO DEFERRED CAPTURE")


def test_despacho_usa_el_gate_mp(monkeypatch):
    """check_card debe enrutar a mercadopago.attempt cuando el modo lo pide."""

    async def fake_attempt(*_a, **_kw):
        cuerpo = {
            "status": "rejected",
            "status_detail": "cc_rejected_bad_filled_security_code",
        }
        return json.dumps(cuerpo), 201

    monkeypatch.setattr(cardcheck.mercadopago, "attempt", fake_attempt)
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )

    result = asyncio.run(
        cardcheck.check_card(CARD, target=_target(), use_identity=False)
    )
    assert result.kind == "info"
    assert result.label == "CCN LIVE"
    assert result.target == "mp"
