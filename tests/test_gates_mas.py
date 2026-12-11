"""Gates de PayPal, Shopify y WooCommerce: contrato y clasificación."""

from __future__ import annotations

import asyncio
import json

import pytest

from mictlybot import cardcheck
from mictlybot.cardcheck import CardData
from mictlybot.gates import paypal, shopify, woocommerce
from mictlybot.gates._common import SinCredenciales
from mictlybot.targets import Target

CARD = CardData.parse("4509953566233704|12|2030|123")
IDENT = {"firstname": "ANA", "lastname": "DIAZ", "country": "MX"}


def _t(modo, extra=None, endpoint="https://x"):
    return Target(
        name="t", mode=modo, keys=(), auth="none", endpoint=endpoint, extra=extra or {}
    )


# --- paypal ------------------------------------------------------------------


def test_paypal_exige_credenciales():
    with pytest.raises(SinCredenciales):
        asyncio.run(paypal.attempt(CARD, IDENT, _t("paypal"), "", None, 5.0))


def test_paypal_dos_pasos(monkeypatch):
    llamadas = []

    async def falso(url, *, headers, cuerpo, proxy, timeout):
        llamadas.append(url)
        if "oauth2" in url:
            assert headers["authorization"].startswith("Basic ")
            return '{"access_token":"A21AA"}', 200
        assert headers["authorization"] == "Bearer A21AA"
        return '{"id":"CARD-1"}', 201

    monkeypatch.setattr(paypal, "post_json", falso)
    extra = {"client_id": "AX", "client_secret": "EK"}
    raw, status = asyncio.run(
        paypal.attempt(CARD, IDENT, _t("paypal", extra), "", None, 5.0)
    )

    assert len(llamadas) == 2
    assert paypal.verdict(raw, status) == ("success", "CARD ADDED")


def test_paypal_sin_access_token():
    monkeypatch_target = _t("paypal", {"client_id": "A", "client_secret": "B"})
    import mictlybot.gates.paypal as mod

    async def falso(*_a, **_kw):
        return "{}", 200

    original = mod.post_json
    mod.post_json = falso
    try:
        raw, status = asyncio.run(
            paypal.attempt(CARD, IDENT, monkeypatch_target, "", None, 5.0)
        )
    finally:
        mod.post_json = original
    assert status == 401


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        ('{"id":"CARD-1"}', 201, ("success", "CARD ADDED")),
        ('{"details":[{"issue":"CVV2_FAILURE"}]}', 400, ("info", "CCN LIVE - BAD CVV")),
        (
            '{"details":[{"issue":"INVALID_EXPIRATION_DATE"}]}',
            400,
            ("danger", "BAD EXPIRY"),
        ),
        ('{"details":[{"issue":"INVALID_NUMBER"}]}', 400, ("danger", "INCORRECT NUMBER")),
        ("", 401, ("dead", "CLAVE RECHAZADA")),
        ('{"error":"invalid_client"}', 401, ("dead", "CLAVE RECHAZADA")),
    ],
)
def test_paypal_veredicto(raw, status, esperado):
    assert paypal.verdict(raw, status) == esperado


# --- shopify -----------------------------------------------------------------


def test_shopify_exige_shop():
    with pytest.raises(SinCredenciales):
        asyncio.run(shopify.attempt(CARD, IDENT, _t("shopify"), "", None, 5.0))


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        (
            '{"payment":{"transaction":{"status":"success"}}}',
            201,
            ("success", "AUTHORIZED"),
        ),
        (
            '{"payment":{"transaction":{"status":"failure","message":"CVV is invalid"}}}',
            201,
            ("info", "CCN LIVE - BAD CVV"),
        ),
        (
            '{"payment":{"transaction":{"status":"failure","message":"Card expired"}}}',
            201,
            ("danger", "CARD EXPIRED"),
        ),
        ("", 401, ("dead", "TOKEN RECHAZADO")),
        ("", 404, ("dead", "SHOP INEXISTENTE")),
    ],
)
def test_shopify_veredicto(raw, status, esperado):
    assert shopify.verdict(raw, status) == esperado


def test_shopify_payload_lleva_tarjeta():
    cuerpo = shopify._payload(CARD, IDENT)
    assert cuerpo["payment"]["credit_card"]["number"] == "4509953566233704"
    assert cuerpo["payment"]["credit_card"]["verification_value"] == "123"
    assert cuerpo["payment"]["amount"]


# --- woocommerce -------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "status", "esperado"),
    [
        # Orden creada sin redirect: el plugin acepto el cobro.
        (
            '{"order_id":123,"payment_result":{"payment_status":"success"}}',
            200,
            ("success", "ORDER PLACED"),
        ),
        # Orden creada pero el pago va por redirect: la tarjeta NO se valido.
        (
            '{"order_id":123,"payment_result":{"payment_status":"success",'
            '"redirect_url":"https://www.mercadopago.com.mx/checkout/v1/redirect"}}',
            200,
            ("info", "REDIRECT (SIN VALIDAR)"),
        ),
        ('{"order_id":123}', 200, ("info", "ORDEN CREADA")),
        (
            '{"code":"invalid_card","message":"Tarjeta rechazada"}',
            400,
            ("danger", "CARD INVALID"),
        ),
        ('{"message":"insufficient funds"}', 400, ("info", "INSUFFICIENT FUNDS")),
        ("sin nonce de Store API", 404, ("dead", "SIN STORE API")),
        ("", 403, ("dead", "NONCE RECHAZADO")),
    ],
)
def test_woo_veredicto(raw, status, esperado):
    assert woocommerce.verdict(raw, status) == esperado


def test_woo_exige_store_url():
    with pytest.raises(SinCredenciales):
        asyncio.run(woocommerce.attempt(CARD, IDENT, _t("woocommerce"), "", None, 5.0))


# --- despacho ----------------------------------------------------------------


@pytest.mark.parametrize("modo", ["paypal", "shopify", "woocommerce"])
def test_despacho_sin_credenciales(monkeypatch, modo):
    monkeypatch.setattr(
        cardcheck, "_identity", lambda *a, **kw: asyncio.sleep(0, result={})
    )
    resultado = asyncio.run(
        cardcheck.check_card(CARD, target=_t(modo), use_identity=False)
    )
    assert resultado.label == "SIN CREDENCIALES"


def test_veredictos_son_json_validos():
    """Los payloads de prueba deben ser JSON parseable."""
    for crudo in ('{"order_id":1}', '{"payment":{"transaction":{"status":"success"}}}'):
        assert json.loads(crudo)


def test_provincia_acepta_nombre_completo():
    """randomuser manda "Oregon"; WooCommerce valida el codigo de dos letras."""
    assert woocommerce._provincia("Oregon") == "OR"
    assert woocommerce._provincia("ny") == "NY"
    assert woocommerce._provincia("QT") == "QT"


def test_direccion_no_mezcla_provincia_y_zip():
    """`state` sin `postcode` desalineaba la direccion y rompia el envio."""
    ident = {"state": "Oregon", "zip": "97201", "street": "1 Main St", "country": "US"}
    dir_ = woocommerce._direccion({"state": "NY"}, ident)
    assert dir_["state"] == "OR"
    assert dir_["postcode"] == "97201"


def test_direccion_override_completo_manda():
    ident = {"state": "Oregon", "zip": "97201", "country": "US"}
    dir_ = woocommerce._direccion({"state": "NY", "postcode": "10001"}, ident)
    assert dir_["state"] == "NY"
    assert dir_["postcode"] == "10001"
