"""Gate de Braintree: `tokenizeCreditCard` por GraphQL.

Solo tokeniza. Braintree **no** es REST: un único endpoint GraphQL que recibe
la mutación. Auth Basic `public_key:private_key` y la cabecera
`Braintree-Version`.

`@export(as: "tokenizedId")` se usa para encadenar pasos sin releer la
respuesta; aquí basta la tokenización.

Alcance: GraphQL es *producción o sandbox* según host, y el sandbox solo acepta
las tarjetas de prueba conocidas de Braintree. Con una tarjeta real en sandbox
el resultado será `processor_declined` casi siempre, no una validación real.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ._common import basic, buscar, headers_basicos, json_de, post_json, requerido

if TYPE_CHECKING:
    from ..cardcheck import CardData

VERSION = "2026-01-01"

MUTACION = """
mutation Tokenize($input: TokenizeCreditCardInput!) {
  tokenizeCreditCard(input: $input) {
    paymentMethod {
      id
      usage
      details {
        ... on CreditCardDetails {
          brandCode
          last4
          bin
        }
      }
    }
  }
}
"""

# `processorResponse` de la tarjeta -> veredicto. Llega dentro de `details`.
PROCESSOR_RULES: dict[str, tuple[str, str]] = {
    "2000": ("success", "CVV MATCHED"),
    "2001": ("info", "REFUSED"),
    "2002": ("danger", "DECLINED"),
    "2003": ("info", "CALL TO AUTHORIZE"),
    "2004": ("info", "CARD DISABLED"),
    "2005": ("info", "DUPLICATED PAYMENT"),
    "2006": ("danger", "BAD EXPIRY"),
    "2007": ("danger", "INCORRECT NUMBER"),
    "2008": ("info", "INSUFFICIENT FUNDS"),
}


def _payload(card: CardData) -> dict[str, object]:
    return {
        "query": MUTACION,
        "variables": {
            "input": {
                "creditCard": {
                    "number": card.number,
                    "expirationMonth": card.month,
                    "expirationYear": card.year,
                    "cvv": card.cvc,
                }
            }
        },
    }


async def attempt(
    card: CardData,
    ident: dict[str, str],
    target,
    key: str,
    proxy,
    timeout: float,
) -> tuple[str, int]:
    publica = requerido(target, "public_key")
    privada = requerido(target, "private_key")
    return await post_json(
        target.endpoint,
        headers=headers_basicos(
            accept="application/json",
            extra={
                "authorization": basic(publica, privada),
                "braintree-version": VERSION,
            },
        ),
        cuerpo=_payload(card),
        proxy=proxy,
        timeout=timeout,
    )


def verdict(raw: str, status: int = 200) -> tuple[str, str]:
    if status == 0:
        return "danger", "NETWORK ERROR"
    dato = json_de(raw)

    if status in (401, 403):
        return "dead", "CLAVE RECHAZADA"

    errores = dato.get("errors")
    if isinstance(errores, list) and errores:
        mensaje = " ".join(
            str(e.get("message", "")) for e in errores if isinstance(e, dict)
        )
        if mensaje:
            return buscar(
                mensaje,
                (
                    ("cvv", "info", "CCN LIVE - BAD CVV"),
                    ("security code", "info", "CCN LIVE - BAD CVV"),
                    ("expiration", "danger", "BAD EXPIRY"),
                    ("number", "danger", "INCORRECT NUMBER"),
                ),
                ("danger", "VALIDACION"),
            )

    datos = (dato.get("data") or {})
    resultado = ((datos.get("tokenizeCreditCard") or {}).get("paymentMethod")) or {}
    if resultado.get("id"):
        detalles = resultado.get("details") or {}
        procesador = str(detalles.get("processorResponse") or "")
        motivo = str(detalles.get("processorResponseType") or "")
        if procesador in PROCESSOR_RULES:
            return PROCESSOR_RULES[procesador]
        if motivo:
            return "info", motivo.upper()
        return "success", "TOKENIZADA"
    return "unknown", "UNKNOWN ERROR"


def is_dead(raw: str, status: int) -> bool:
    return status in (401, 403)


def is_rate_limited(raw: str, status: int) -> bool:
    return status == 429


def should_retry(status: int) -> bool:
    return status in (500, 502, 503, 504)


__all__ = ["attempt", "is_dead", "is_rate_limited", "should_retry", "verdict"]
