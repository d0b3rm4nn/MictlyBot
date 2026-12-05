"""Gates de tokenización: contrato, payload y clasificación de cada pasarela."""

from __future__ import annotations

import asyncio
import json

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import adyen, braintree, conekta, openpay
from mictlybot.gates._common import SinCredenciales, basic, buscar
from mictlybot.targets import Target

CARD = CardData.parse("4509953566233704|12|2030|123")
IDENT = {"firstname": "ANA", "lastname": "DIAZ"}


def _t(extra=None, endpoint="https://x/{version}/payments"):
    return Target(name="t", keys=(), auth="none", endpoint=endpoint, extra=extra or {})


# --- común -------------------------------------------------------------------


def test_basic_codifica_usuario_y_clave():
    assert basic("key_abc", "") == "Basic a2V5X2FiYzo="


def test_buscar_respaldo():
    assert buscar("ruido", (("x", "info", "Y"),), ("d", "R")) == ("d", "R")


# --- sin credenciales --------------------------------------------------------


@pytest.mark.parametrize(
    ("gate", "extra"),
    [
        (adyen, {}),
        (braintree, {"public_key": "p"}),
        (openpay, {"api_key": "sk_1"}),
    ],
)
def test_sin_credenciales(gate, extra):
    with pytest.raises(SinCredenciales):
        asyncio.run(gate.attempt(CARD, IDENT, _t(extra), "", None, 5.0))


# --- adyen -------------------------------------------------------------------


def test_adyen_payload_y_cabecera(monkeypatch):
    visto = {}

    async def falso(url, *, headers, cuerpo, proxy, timeout):
        visto.update(url=url, headers=headers, cuerpo=cuerpo)
        return '{"resultCode":"Authorised"}', 200

    monkeypatch.setattr(adyen, "post_json", falso)
    extra = {"api_key": "AQ123", "merchant_account": "ComercioECOM"}
    asyncio.run(adyen.attempt(CARD, IDENT, _t(extra), "AQ123", None, 5.0))

    assert visto["url"] == "https://x/v71/payments"
    assert visto["headers"]["x-api-key"] == "AQ123"
    assert visto["cuerpo"]["paymentMethod"]["type"] == "scheme"
    assert visto["cuerpo"]["merchantAccount"] == "ComercioECOM"
    assert visto["cuerpo"]["paymentMethod"]["number"] == "4509953566233704"


@pytest.mark.parametrize(
    ("raw", "esperado"),
    [
        ('{"resultCode":"Authorised"}', ("success", "CVV MATCHED")),
        ('{"resultCode":"Refused","refusalReason":"CVC Declined"}',
         ("info", "CCN LIVE - BAD CVV")),
        ('{"resultCode":"Refused","refusalReason":"Expired Card"}',
         ("danger", "CARD EXPIRED")),
        ('{"resultCode":"Refused","refusalReason":"Insufficient funds"}',
         ("info", "INSUFFICIENT FUNDS")),
        ('{"resultCode":"Refused","refusalReason":"raro"}', ("info", "REFUSED")),
        ('{"resultCode":"Error"}', ("danger", "ERROR")),
    ],
)
def test_adyen_veredicto(raw, esperado):
    assert adyen.verdict(raw, 200) == esperado


def test_adyen_clave_muerta():
    assert adyen.is_dead("", 401)
    assert adyen.is_dead("Invalid API key", 200)
    assert not adyen.is_dead('{"resultCode":"Refused"}', 200)


# --- conekta -----------------------------------------------------------------


def test_conekta_exige_llave_privada_en_basic(monkeypatch):
    visto = {}

    async def falso(url, *, headers, cuerpo, proxy, timeout):
        visto.update(headers=headers, cuerpo=cuerpo)
        return '{"id":"tok_1"}', 200

    monkeypatch.setattr(conekta, "post_json", falso)
    objetivo = _t(endpoint="https://api/x")
    asyncio.run(conekta.attempt(CARD, IDENT, objetivo, "key_priv", None, 5.0))

    assert visto["headers"]["authorization"].startswith("Basic ")
    assert visto["cuerpo"]["card"]["number"] == "4509953566233704"
    assert visto["cuerpo"]["card"]["exp_month"] == "12"


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        # Conekta solo valida Luhn: el token no prueba vida de la tarjeta.
        ('{"id":"tok_1"}', 200, ("info", "TOKENIZADA (LUHN OK)")),
        (
            '{"details":[{"code":"conekta.errors.parameter_validation.card.number"}]}',
            422,
            ("danger", "INCORRECT NUMBER"),
        ),
        (
            '{"details":[{"code":"conekta.errors.parameter_validation.card.exp_year"}]}',
            422,
            ("danger", "BAD EXPIRY"),
        ),
        ('{"error_code":"3004"}', 200, ("info", "CCN LIVE - BAD CVV")),
        ("", 401, ("dead", "LLAVE RECHAZADA")),
        ("{}", 422, ("danger", "DATOS INVALIDOS")),
    ],
)
def test_conekta_veredicto(raw, status, esperado):
    assert conekta.verdict(raw, status) == esperado


# --- openpay -----------------------------------------------------------------


def test_openpay_usa_anio_de_dos_digitos(monkeypatch):
    visto = {}

    async def falso(url, *, headers, cuerpo, proxy, timeout):
        visto.update(url=url, cuerpo=cuerpo)
        return '{"id":"tok_1"}', 200

    monkeypatch.setattr(openpay, "post_json", falso)
    extra = {"api_key": "sk_priv", "merchant_id": "mzn1"}
    asyncio.run(
        openpay.attempt(CARD, IDENT, _t(extra, "https://api/v1/{merchant_id}/tokens"),
                        "sk_priv", None, 5.0)
    )

    assert visto["url"] == "https://api/v1/mzn1/tokens"
    assert visto["cuerpo"]["expiration_year"] == "30"
    assert visto["cuerpo"]["cvv2"] == "123"


def test_openpay_merchant_invalido_es_muerto():
    assert openpay.is_dead("", 404)


# --- braintree ---------------------------------------------------------------


def test_braintree_mutacion_y_basic(monkeypatch):
    visto = {}

    async def falso(url, *, headers, cuerpo, proxy, timeout):
        visto.update(headers=headers, cuerpo=cuerpo)
        return '{"data":{"tokenizeCreditCard":{"paymentMethod":{"id":"pm_1"}}}}', 200

    monkeypatch.setattr(braintree, "post_json", falso)
    extra = {"public_key": "pub", "private_key": "priv"}
    asyncio.run(braintree.attempt(CARD, IDENT, _t(extra), "", None, 5.0))

    assert "tokenizeCreditCard" in visto["cuerpo"]["query"]
    assert visto["headers"]["braintree-version"] == braintree.VERSION
    assert visto["cuerpo"]["variables"]["input"]["creditCard"]["number"] == (
        "4509953566233704"
    )


def test_braintree_tokenizado():
    raw = json.dumps({"data": {"tokenizeCreditCard": {"paymentMethod": {"id": "pm"}}}})
    assert braintree.verdict(raw, 200) == ("success", "TOKENIZADA")


def test_braintree_error_de_validacion():
    raw = json.dumps({"errors": [{"message": "CVV is invalid"}]})
    assert braintree.verdict(raw, 200) == ("info", "CCN LIVE - BAD CVV")


# --- despacho ----------------------------------------------------------------


@pytest.mark.parametrize("modo", ["adyen", "braintree", "conekta", "openpay"])
def test_despacho_sin_credenciales_no_revienta(monkeypatch, modo):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )
    objetivo = Target(name="t", mode=modo, keys=(), auth="none", endpoint="https://x")
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=objetivo, use_identity=False)
    )
    assert resultado.label == "SIN CREDENCIALES"
