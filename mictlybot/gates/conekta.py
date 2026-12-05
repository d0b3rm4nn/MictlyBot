"""Gate de Conekta: `POST /tokens` con Basic `key_:` (clave privada).

Solo tokeniza. Auth: Basic con la **llave privada** (`key_...`) como usuario y
contraseña vacía. Con la pública el endpoint responde 401, así que la pública
no sirve aquí aunque comparta el prefijo `key_`.

Lo importante, medido en vivo el 15-nov-2026: **Conekta solo valida Luhn, no el
CVV**. Un PAN Luhn-válido devuelve token aunque el CVV sea inventado, y un CVV
incorrecto no produce error. Por eso `TOKENIZADA` aquí significa "número bien
formado", no "tarjeta viva"; la única señal fuerte es un 422 con
`card.number`, que descarta el número.

Sin rate limit observado: 13 peticiones seguidas con la misma llave, todas 200.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._common import basic, buscar, headers_basicos, json_de, post_json

if TYPE_CHECKING:
    from ..cardcheck import CardData

ACCEPT = "application/vnd.conekta-v2.3.0+json"

# El 422 trae el detalle en `details[].code`, no en `error_code`.
DETAIL_CAMPO = "card.number"

# error_code -> veredicto. 3001/3002 son del número; 3003 caducidad; 3004 CVV.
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
    ("3014", "info", "DUPLICATED PAYMENT"),
    ("3015", "danger", "INVALID CARD"),
)


def _payload(card: CardData, ident: dict[str, str]) -> dict[str, object]:
    titular = f'{ident.get("firstname", "")} {ident.get("lastname", "")}'.strip()
    return {
        "card": {
            "number": card.number,
            "name": titular or "TITULAR PRUEBA",
            "exp_month": card.month,
            "exp_year": card.year,
            "cvc": card.cvc,
        }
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
    from ._common import credencial

    # La llave privada va como usuario de Basic; sin ella el endpoint da 401 y
    # el mensaje sería engañoso, así que se exige antes.
    llave = key or credencial(target, "api_key")
    return await post_json(
        target.endpoint,
        headers=headers_basicos(accept=ACCEPT, extra={"authorization": basic(llave)}),
        cuerpo=_payload(card, ident),
        proxy=proxy,
        timeout=timeout,
    )


def verdict(raw: str, status: int = 200) -> tuple[str, str]:
    if status == 0:
        return "danger", "NETWORK ERROR"
    dato = json_de(raw)
    if status in (200, 201) and dato.get("id"):
        return "info", "TOKENIZADA (LUHN OK)"

    # 422: Conekta solo detecta número mal formado o fecha inválida.
    detalles = dato.get("details")
    if isinstance(detalles, list):
        codigos = " ".join(
            str(d.get("code", "")) for d in detalles if isinstance(d, dict)
        )
        if DETAIL_CAMPO in codigos:
            return "danger", "INCORRECT NUMBER"
        if "expiration" in codigos or "exp_year" in codigos:
            return "danger", "BAD EXPIRY"
        if "cvc" in codigos:
            return "danger", "BAD CVV FORMAT"

    codigo = str(dato.get("error_code") or "")
    detalle = str(dato.get("error_message") or "")
    if codigo:
        encontrado = buscar(codigo, ERROR_RULES, ("", ""))
        if encontrado[1]:
            return encontrado
    if detalle:
        return buscar(detalle, ERROR_RULES, ("danger", "RECHAZADA"))
    if status in (401, 403):
        return "dead", "LLAVE RECHAZADA"
    if status == 422:
        return "danger", "DATOS INVALIDOS"
    return "unknown", "UNKNOWN ERROR"


def is_dead(raw: str, status: int) -> bool:
    return status in (401, 403)


def is_rate_limited(raw: str, status: int) -> bool:
    return status == 429


def should_retry(status: int) -> bool:
    return status in (500, 502, 503, 504)


__all__ = ["attempt", "is_dead", "is_rate_limited", "should_retry", "verdict"]
