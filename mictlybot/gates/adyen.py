"""Gate de Adyen: `/payments` con `type: scheme` y clave de API.

Solo tokeniza: se manda el PAN crudo a `checkout-test.adyen.com` y Adyen
responde `resultCode`. No hay cobro porque la petición no incluye
`paymentMethod` de un pago completo ni se captura nada.

Auth: cabecera `x-api-key`. Además exige `merchantAccount`, así que el perfil
necesita `api_key` y `merchant_account` en `extra`.

Advertencia de alcance: `checkout-test` es el host de **pruebas**, que acepta
tarjetas reales pero puede rechazar por BIN extranjero. El host live es
`checkout-live.adyen.com` y sirve el mismo contrato.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._common import headers_basicos, json_de, post_json, requerido

if TYPE_CHECKING:
    from ..cardcheck import CardData

API_VERSION = "v71"

RESULT_RULES: dict[str, tuple[str, str]] = {
    "Authorised": ("success", "CVV MATCHED"),
    "Refused": ("info", "REFUSED"),
    "Declined": ("danger", "DECLINED"),
    "Error": ("danger", "ERROR"),
}

# Códigos de `refusalReason` de Adyen.
REFUSAL_RULES: tuple[tuple[str, str, str], ...] = (
    ("cvc", "info", "CCN LIVE - BAD CVV"),
    ("security code", "info", "CCN LIVE - BAD CVV"),
    ("expiry", "danger", "BAD EXPIRY"),
    ("expired", "danger", "CARD EXPIRED"),
    ("invalid card number", "danger", "INCORRECT NUMBER"),
    ("number", "danger", "INCORRECT NUMBER"),
    ("not supported", "danger", "NOT SUPPORTED"),
    ("blocked", "info", "CARD BLOCKED"),
    ("insufficient", "info", "INSUFFICIENT FUNDS"),
    ("not enough balance", "info", "INSUFFICIENT FUNDS"),
)


@dataclass(slots=True)
class _Cuerpo:
    amount: dict[str, object]
    reference: str
    paymentMethod: dict[str, str]
    merchantAccount: str


def _payload(card: CardData, ident: dict[str, str], target) -> dict[str, object]:
    titular = f'{ident.get("firstname", "")} {ident.get("lastname", "")}'.strip()
    return {
        "amount": {
            "currency": (target.extra or {}).get("currency", "USD"),
            "value": 100,
        },
        "reference": f"probe-{card.number[-4:]}",
        "paymentMethod": {
            "type": "scheme",
            "number": card.number,
            "expiryMonth": card.month,
            "expiryYear": card.year,
            "cvc": card.cvc,
            "holderName": titular or "TITULAR PRUEBA",
        },
        "merchantAccount": requerido(target, "merchant_account"),
    }


async def attempt(
    card: CardData,
    ident: dict[str, str],
    target,
    key: str,
    proxy,
    timeout: float,
    level: str = "charge",
) -> tuple[str, int]:
    version = (target.extra or {}).get("api_version", API_VERSION)
    url = target.endpoint.format(version=version)
    return await post_json(
        url,
        headers=headers_basicos(extra={"x-api-key": key or requerido(target, "api_key")}),
        cuerpo=_payload(card, ident, target),
        proxy=proxy,
        timeout=timeout,
    )


def verdict(raw: str, status: int = 200) -> tuple[str, str]:
    if status == 0:
        return "danger", "NETWORK ERROR"
    dato = json_de(raw)
    codigo = str(dato.get("resultCode") or "")
    motivo = str(dato.get("refusalReason") or "")
    if codigo in RESULT_RULES:
        kind, etiqueta = RESULT_RULES[codigo]
        if codigo in ("Refused", "Declined") and motivo:
            from ._common import buscar

            return buscar(motivo, REFUSAL_RULES, (kind, etiqueta))
        return kind, etiqueta
    if status in (401, 403):
        return "dead", "CLAVE RECHAZADA"
    if motivo:
        from ._common import buscar

        return buscar(motivo, REFUSAL_RULES, ("danger", "RECHAZADA"))
    error = str(dato.get("message") or "")
    if error:
        return "danger", "ERROR API"
    return "unknown", "UNKNOWN ERROR"


def is_dead(raw: str, status: int) -> bool:
    if status in (401, 403):
        return True
    return "api key" in (raw or "").lower() and "invalid" in (raw or "").lower()


def is_rate_limited(raw: str, status: int) -> bool:
    return status == 429


def should_retry(status: int) -> bool:
    return status in (500, 502, 503, 504)


__all__ = ["attempt", "is_dead", "is_rate_limited", "should_retry", "verdict"]
