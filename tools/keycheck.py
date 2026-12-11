"""Valida credenciales de pasarela antes de cablearlas en targets.toml.

Sirve para no adivinar: lanza una petición real contra cada API y dice si la
llave vive, si el comercio existe y qué código devuelve. Con eso se evita
meter en el perfil una clave muerta y descubrirlo tres pasos después.

Uso:
    python -m tools.keycheck openpay --merchant mzn1abc --keys sk_a,sk_b
    python -m tools.keycheck adyen --api-key AQE... --merchant CuentaECOM
    python -m tools.keycheck conekta
    python -m tools.keycheck braintree --public pub --private priv
    python -m tools.keycheck venice --keys key_a,key_b
"""

from __future__ import annotations

import argparse
import base64
import sys
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent

# Tarjeta de prueba Luhn-valida: el objetivo es ver si la llave autentica, no
# el veredicto del emisor.
TARJETA = {
    "card_number": "4509953566233704",
    "holder_name": "TITULAR PRUEBA",
    "expiration_month": "12",
    "expiration_year": "30",
    "cvv2": "123",
}


def _basic(usuario: str, clave: str = "") -> str:
    token = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    return f"Basic {token}"


def _resumen(respuesta: httpx.Response) -> str:
    """Primera línea útil del cuerpo, sin volcar todo."""
    try:
        dato = respuesta.json()
    except ValueError:
        return respuesta.text[:80].replace("\n", " ")
    if isinstance(dato, dict):
        for campo in ("message", "description", "error", "message"):
            valor = dato.get(campo)
            if valor:
                return str(valor)[:90]
    return str(dato)[:90]


def probar_openpay(cliente: httpx.Client, merchant: str, llaves: list[str]) -> int:
    """OpenPay: llave privada como usuario de Basic y comercio en la ruta."""
    vivas = 0
    for llave in llaves:
        url = f"https://api.openpay.mx/v1/{merchant}/tokens"
        try:
            r = cliente.post(
                url, headers={"authorization": _basic(llave)}, json=TARJETA
            )
        except httpx.HTTPError as exc:
            print(f"  {llave[:18]}…  ERROR DE RED: {exc}")
            continue
        estado = "VIVA" if r.status_code in (200, 201) else "muerta"
        if r.status_code in (200, 201):
            vivas += 1
        print(f"  {llave[:18]}…  {r.status_code} {estado}  {_resumen(r)}")
    return vivas


def probar_venice(cliente: httpx.Client, llaves: list[str]) -> int:
    """Venice.ai: API keys de un proveedor de LLM, no tarjetas.

    Reutiliza `mictlybot.venice` en vez de duplicar el flujo: rate_limits para
    validar, api_keys y billing solo si la key resulta ser ADMIN.
    """
    from mictlybot import venice

    vivas = 0
    for llave in llaves:
        resultado = venice.check_venice_key(llave, cliente)
        if resultado.get("status") == "valid":
            vivas += 1
        print(f"  {llave[:18]}…  {venice.resume(resultado)}")
    return vivas


def probar_adyen(cliente: httpx.Client, api_key: str, comercio: str) -> bool:
    url = "https://checkout-test.adyen.com/v71/payments"
    cuerpo = {
        "amount": {"currency": "MXN", "value": 100},
        "reference": "keycheck",
        "paymentMethod": {
            "type": "scheme",
            "number": TARJETA["card_number"],
            "expiryMonth": "12",
            "expiryYear": "2030",
            "cvc": "123",
        },
        "merchantAccount": comercio,
    }
    try:
        r = cliente.post(url, headers={"x-api-key": api_key}, json=cuerpo)
    except httpx.HTTPError as exc:
        print(f"  ERROR DE RED: {exc}")
        return False
    print(f"  Adyen {r.status_code}: {_resumen(r)}")
    if r.status_code == 401:
        print("  → la API key no vale")
        return False
    if r.status_code == 403:
        print("  → la key vale, pero sin permiso o merchantAccount inexistente")
        return False
    print("  → credenciales aceptadas")
    return True


def probar_braintree(cliente: httpx.Client, publica: str, privada: str) -> bool:
    url = "https://payments.sandbox.braintree-api.com/graphql"
    consulta = (
        "mutation { tokenizeCreditCard(input: {creditCard: {"
        'number: "4509953566233704", expirationMonth: "12", '
        'expirationYear: "2030", cvv: "123"}}) { paymentMethod { id } } }'
    )
    try:
        r = cliente.post(
            url,
            headers={
                "authorization": _basic(publica, privada),
                "braintree-version": "2026-01-01",
            },
            json={"query": consulta},
        )
    except httpx.HTTPError as exc:
        print(f"  ERROR DE RED: {exc}")
        return False
    print(f"  Braintree {r.status_code}: {_resumen(r)}")
    return r.status_code == 200 and "paymentMethod" in r.text


def probar_conekta(cliente: httpx.Client, llaves: list[str]) -> int:
    vivas = 0
    for llave in llaves:
        url = "https://api.conekta.io/tokens"
        cuerpo = {
            "card": {
                "number": TARJETA["card_number"],
                "name": TARJETA["holder_name"],
                "exp_month": "12",
                "exp_year": "2030",
                "cvc": "123",
            }
        }
        try:
            r = cliente.post(
                url,
                headers={
                    "accept": "application/vnd.conekta-v2.3.0+json",
                    "authorization": _basic(llave),
                },
                json=cuerpo,
            )
        except httpx.HTTPError as exc:
            print(f"  {llave[:18]}…  ERROR DE RED: {exc}")
            continue
        ok = r.status_code in (200, 201)
        vivas += 1 if ok else 0
        print(f"  {llave[:18]}…  {r.status_code} {'VIVA' if ok else 'muerta'}")
    return vivas


def _llaves_del_perfil(perfil: str) -> list[str]:
    """Lee las llaves ya cableadas en targets.toml."""
    try:
        import tomllib
    except ModuleNotFoundError:
        import tomli as tomllib
    ruta = RAIZ / "targets.toml"
    if not ruta.exists():
        return []
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    return list((datos.get("targets", {}).get(perfil, {}) or {}).get("keys") or [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="keycheck")
    parser.add_argument(
        "pasarela",
        choices=["openpay", "adyen", "braintree", "conekta", "venice"],
    )
    parser.add_argument(
        "--merchant", help="merchant_id (openpay) o merchantAccount (adyen)"
    )
    parser.add_argument(
        "--keys", help="llaves separadas por coma; por defecto las del perfil"
    )
    parser.add_argument("--api-key")
    parser.add_argument("--public")
    parser.add_argument("--private")
    args = parser.parse_args(argv)

    with httpx.Client(timeout=25.0) as cliente:
        if args.pasarela == "venice":
            llaves = [k.strip() for k in (args.keys or "").split(",") if k.strip()]
            if not llaves:
                print("Falta --keys con las API keys de Venice.", file=sys.stderr)
                return 2
            print(f"Venice.ai · {len(llaves)} key(s)")
            vivas = probar_venice(cliente, llaves)
            print(f"\n{vivas} de {len(llaves)} vivas")
            return 0 if vivas else 1

        if args.pasarela == "openpay":
            if not args.merchant:
                print(
                    "Falta --merchant. Sin merchant_id OpenPay responde 1002.",
                    file=sys.stderr,
                )
                return 2
            llaves = (
                (args.keys or "").split(",")
                if args.keys
                else _llaves_del_perfil("openpay")
            )
            llaves = [k.strip() for k in llaves if k.strip()]
            if not llaves:
                print("No hay llaves que probar.", file=sys.stderr)
                return 2
            print(f"OpenPay · merchant={args.merchant} · {len(llaves)} llave(s)")
            vivas = probar_openpay(cliente, args.merchant, llaves)
            print(f"\n{vivas} de {len(llaves)} vivas")
            return 0 if vivas else 1

        if args.pasarela == "adyen":
            if not (args.api_key and args.merchant):
                print("Faltan --api-key y --merchant.", file=sys.stderr)
                return 2
            return 0 if probar_adyen(cliente, args.api_key, args.merchant) else 1

        if args.pasarela == "braintree":
            if not (args.public and args.private):
                print("Faltan --public y --private.", file=sys.stderr)
                return 2
            return 0 if probar_braintree(cliente, args.public, args.private) else 1

        llaves = (
            (args.keys or "").split(",")
            if args.keys
            else _llaves_del_perfil("conekta")
        )
        llaves = [k.strip() for k in llaves if k.strip()]
        print(f"Conekta · {len(llaves)} llave(s)")
        vivas = probar_conekta(cliente, llaves)
        print(f"\n{vivas} de {len(llaves)} vivas")
        return 0 if vivas else 1


if __name__ == "__main__":
    sys.exit(main())
