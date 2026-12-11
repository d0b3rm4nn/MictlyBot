"""Comandos de chequeo, uno por pasarela.

Cada comando fija el perfil de `targets.toml` con el que se prueba, para no
depender del perfil por defecto ni de recordar el nombre: `/str1`, `/mp`, etc.

`/bin` es la excepción: no es una pasarela, es una consulta de metadatos y vive
en `handlers.py`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GateCommand:
    command: str
    target: str
    title: str
    note: str = ""


# Nombres de perfil de `targets.toml`. Si se renombra un perfil, se cambia aquí.
GATE_COMMANDS: tuple[GateCommand, ...] = (
    GateCommand(
        "str1",
        "cinemex",
        "Stripe /v1",
        "payment_methods con PAN crudo · una llamada · sin costo",
    ),
    GateCommand(
        "str3ds",
        "str3ds",
        "Stripe 3DS2",
        "payment_method + confirmation_token · `3ds` necesita sk_ · sin costo",
    ),
    GateCommand(
        "mp",
        "territorio",
        "MercadoPago",
        "gratis al tokenizar; con `+` cobra 5 MXN (~4.84 de comisión)",
    ),
    GateCommand("amzmx", "amzmx", "Amazon México", "alta en wallet · exige sesión"),
    GateCommand("amzeu", "amzeu", "Amazon USA", "alta en wallet · exige sesión"),
    GateCommand("amzes", "amzes", "Amazon España", "alta en wallet · exige sesión"),
    GateCommand(
        "ady",
        "adyen",
        "Adyen",
        "solo tokeniza · `x-api-key` + merchantAccount · sin costo",
    ),
    GateCommand(
        "bra",
        "braintree",
        "Braintree",
        "GraphQL tokenizeCreditCard · Basic public:private · "
        "sandbox solo tarjetas de prueba",
    ),
    GateCommand(
        "conek",
        "conekta",
        "Conekta",
        "solo tokeniza · Basic `key_:` (llave privada) · sin costo",
    ),
    GateCommand(
        "openp",
        "openpay",
        "OpenPay",
        "solo tokeniza · Basic `sk_:` + merchant_id · sin costo",
    ),
    GateCommand(
        "gpay",
        "gpay",
        "Google Pay",
        "alta en la wallet · Playwright + sesión de Google · sin costo",
    ),
    GateCommand(
        "pp",
        "paypal",
        "PayPal",
        "alta en vault · OAuth2 client_id/secret · sandbox solo tarjetas de prueba",
    ),
    GateCommand(
        "shop",
        "shopify",
        "Shopify",
        "checkout + autorización · Admin API con token de sales channel",
    ),
    GateCommand(
        "woo",
        "woocommerce",
        "WooCommerce",
        "Store API del sitio · necesita store_url y nonce válido",
    ),
    GateCommand(
        "vnc",
        "venice",
        "Venice.ai",
        "SetupIntent de Stripe en su cuenta · sesión de venice.ai + stripe_pk",
    ),
)


def find(command: str) -> GateCommand | None:
    for gate in GATE_COMMANDS:
        if gate.command == command:
            return gate
    return None
