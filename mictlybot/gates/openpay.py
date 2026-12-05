"""Gate de OpenPay: `POST /v1/{merchant_id}/tokens` con Basic `sk_:`.

Solo tokeniza. OpenPay exige el `merchant_id` en la ruta, así que el perfil
necesita `sk_` (llave privada) y `merchant_id`.

Advertencia: los campos de caducidad son `expiration_month` / `expiration_year`
y **el año va a dos dígitos**. Se recorta desde el año de cuatro cifras.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._common import basic, buscar, headers_basicos, json_de, post_json, requerido

if TYPE_CHECKING:
    from ..cardcheck import CardData

# Códigos de OpenPay.
ERROR_RULES: tuple[tuple[str, str, str], ...] = (
    ("3001", "danger", "INCORRECT NUMBER"),
    ("3002", "danger", "INCORRECT NUMBER"),
    ("3003", "danger", "BAD EXPIRY"),
    ("3004", "info", "CCN LIVE - BAD CVV"),
    ("3005", "info", "CCN LIVE - BAD CVV"),
    ("3006", "danger", "BAD EXPIRY"),
    ("3007", "info", "CARD DECLINED"),
    ("3008", "info", "INSUFFICIENT FUNDS"),
    ("3009", "info", "CALL TO AUTHORIZE"),
    ("3010", "info", "CALL TO AUTHORIZE"),
    ("3011", "info", "CARD DISABLED"),
    ("3012", "info", "BLACKLIST"),
)


def _payload(card: CardData, ident: dict[str, str]) -> dict[str, object]:
    titular = f'{ident.get("firstname", "")} {ident.get("lastname", "")}'.strip()
    return {
        "card_number": card.number,
        "holder_name": titular or "TITULAR PRUEBA",
        "expiration_month": card.month,
        "expiration_year": card.year[-2:],  # OpenPay usa dos digitos
        "cvv2": card.cvc,
    }


async def attempt(
    card: CardData,
    ident: dict[str, str],
    target,
    key: str,
    proxy,
    timeout: float,
) -> tuple[str, int]:
    comercio = requerido(target, "merchant_id")
    url = target.endpoint.format(merchant_id=comercio)
    return await post_json(
        url,
        headers=headers_basicos(
            extra={"authorization": basic(key or requerido(target, "api_key"))}
        ),
        cuerpo=_payload(card, ident),
        proxy=proxy,
        timeout=timeout,
    )


def verdict(raw: str, status: int = 200) -> tuple[str, str]:
    if status == 0:
        return "danger", "NETWORK ERROR"
    dato = json_de(raw)
    if status in (200, 201) and dato.get("id"):
        return "success", "TOKENIZADA"
    codigo = str(dato.get("error_code") or "")
    if codigo:
        encontrado = buscar(codigo, ERROR_RULES, ("", ""))
        if encontrado[1]:
            return encontrado
    detalle = str(dato.get("description") or dato.get("error_message") or "")
    if detalle:
        return buscar(detalle, ERROR_RULES, ("danger", "RECHAZADA"))
    if status in (401, 403):
        return "dead", "LLAVE RECHAZADA"
    if status == 404:
        return "dead", "MERCHANT ID INVALIDO"
    return "unknown", "UNKNOWN ERROR"


def is_dead(raw: str, status: int) -> bool:
    return status in (401, 403, 404)


def is_rate_limited(raw: str, status: int) -> bool:
    return status == 429


def should_retry(status: int) -> bool:
    return status in (500, 502, 503, 504)


__all__ = ["attempt", "is_dead", "is_rate_limited", "should_retry", "verdict"]
