"""Piezas compartidas por los gates de tokenización.

Los cuatro gates de este grupo (adyen, braintree, conekta, openpay) comparten
forma: un POST con la tarjeta que devuelve un token o un veredicto, sin cobrar.

Lo que cambia entre ellos es solo el acento: cómo se autentica, cómo se llama el
campo del número y cómo se lee el rechazo. Eso vive en cada módulo; aquí queda
lo común para no repetir el manejo de errores de red ni el escapado.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from ..useragents import random_ua


class SinCredenciales(RuntimeError):
    """El perfil no tiene la credencial que su gate necesita."""


def headers_basicos(
    *, accept: str = "application/json", extra: dict[str, str] | None = None
) -> dict[str, str]:
    cabeceras = {
        "accept": accept,
        "content-type": "application/json",
        "user-agent": random_ua(),
    }
    if extra:
        cabeceras.update(extra)
    return cabeceras


def basic(usuario: str, clave: str = "") -> str:
    """Cabecera Basic con `usuario:clave` en base64.

    Conekta y OpenPay esperan la clave privada como *usuario* y contraseña vacía.
    """
    token = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    return f"Basic {token}"


async def post_json(
    url: str,
    *,
    headers: dict[str, str],
    cuerpo: dict[str, Any],
    proxy,
    timeout: float,
) -> tuple[str, int]:
    """POST JSON sin seguir redirecciones. (cuerpo, status); status 0 si red."""
    proxy_url = proxy.random() if proxy else None
    async with httpx.AsyncClient(
        timeout=timeout, proxy=proxy_url, follow_redirects=False
    ) as client:
        try:
            respuesta = await client.post(url, headers=headers, json=cuerpo)
        except httpx.HTTPError as exc:
            return f"ERROR: {exc}", 0
        return respuesta.text, respuesta.status_code


def json_de(texto: str) -> dict[str, Any]:
    try:
        dato = json.loads(texto)
    except ValueError:
        return {}
    return dato if isinstance(dato, dict) else {}


def buscar(texto: str, tabla, respaldo: tuple[str, str]) -> tuple[str, str]:
    """Primera aguja que aparezca en `texto`, o el respaldo."""
    bajo = (texto or "").lower()
    for aguja, kind, etiqueta in tabla:
        if aguja.lower() in bajo:
            return kind, etiqueta
    return respaldo


def credencial(target, campo: str = "api_key") -> str:
    """Credencial del perfil: primero `keys`, luego `extra`."""
    if target.keys and target.keys[0]:
        return target.keys[0]
    valor = (target.extra or {}).get(campo, "")
    if not valor:
        raise SinCredenciales(f"falta `{campo}` en el perfil `{target.name}`")
    return valor


def requerido(target, campo: str) -> str:
    """Campo obligatorio de `extra` (merchant_id, merchant_account…)."""
    valor = (target.extra or {}).get(campo, "")
    if not valor:
        raise SinCredenciales(f"falta `{campo}` en el perfil `{target.name}`")
    return valor


__all__ = [
    "SinCredenciales",
    "basic",
    "buscar",
    "credencial",
    "headers_basicos",
    "json_de",
    "post_json",
    "requerido",
]
