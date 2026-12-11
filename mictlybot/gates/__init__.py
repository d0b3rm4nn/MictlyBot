"""Gates de validación de tarjeta.

Cada gate sabe hablar el protocolo de su pasarela y traducir el veredicto.
Un gate NO conoce Telegram ni el parseo de la tarjeta: recibe `CardData` ya
validada y devuelve (raw, status) más una etiqueta normalizada.

Gates:
    stripe       -> API de Stripe (clave pk_/sk_), comportamiento histórico
    mercadopago  -> API de MercadoPago (access token APP_USR-)
    amazon       -> alta de tarjeta en el wallet web (cookie jar por marketplace)
    adyen        -> checkout /payments con `type: scheme` (x-api-key)
    braintree    -> GraphQL `tokenizeCreditCard` (Basic public:private)
    conekta      -> `POST /tokens` (Basic key_:)
    openpay      -> `POST /v1/{merchant_id}/tokens` (Basic sk_:)
    gpay         -> alta en pay.google.com con Playwright (cookie jar de Google)
    paypal       -> OAuth2 + alta en `/v1/vault/credit-cards`
    shopify      -> checkout + cobro por Admin API (`X-Shopify-Access-Token`)
    woocommerce  -> Store API del sitio (`/wp-json/wc/store/v1/checkout`)

amazon y gpay son de navegador. Shopify sí autoriza un cobro; el resto no cobra.
"""

from __future__ import annotations

from . import (
    adyen,
    amazon,
    braintree,
    conekta,
    gpay,
    mercadopago,
    openpay,
    paypal,
    shopify,
    str3ds,
    venice,
    woocommerce,
)

GATES = {
    "adyen": adyen,
    "amazon": amazon,
    "braintree": braintree,
    "conekta": conekta,
    "gpay": gpay,
    "mercadopago": mercadopago,
    "openpay": openpay,
    "paypal": paypal,
    "shopify": shopify,
    "str3ds": str3ds,
    "venice": venice,
    "woocommerce": woocommerce,
}

__all__ = [
    "GATES",
    "adyen",
    "amazon",
    "braintree",
    "conekta",
    "gpay",
    "mercadopago",
    "openpay",
    "paypal",
    "shopify",
    "str3ds",
    "venice",
    "woocommerce",
]
