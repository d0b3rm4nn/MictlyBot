"""Sonda del namespace /v2 de Stripe con una clave publicable.

`/v2` es la generación nueva de la API: cuerpos JSON, no form-encoded. No sirve
para validar tarjetas (los PaymentMethods siguen en /v1), pero sí para saber qué
está habilitado en una cuenta concreta antes de diseñar un flujo.

Con una `pk_` la mayoría de rutas responden 403 por permisos, y eso es la señal
útil: 404 = la ruta no existe; 403/400 = existe y la cuenta la bloquea.

Uso:
    python -m mictlybot.v2probe
    python -m mictlybot.v2probe --target cinemex --raw
"""

from __future__ import annotations

import argparse
import sys

import httpx

from .config import load_config
from .targets import TargetError, TargetRegistry

BASE = "https://api.stripe.com"
VERSION = "2026-09-30.endive"

# Rutas conocidas de /v2, con la explicación de para qué servirían.
PROBES: tuple[tuple[str, str], ...] = (
    ("core/accounts", "cuentas v2 (reemplaza a /v1/accounts de Connect)"),
    ("core/event_destinations", "webhooks v2 (reemplaza webhook_endpoints)"),
    ("core/persons", "personas de cuenta"),
    ("core/vault", "credenciales de método de pago"),
    ("payments/off_session_payments", "cobros sin sesión (preview privado)"),
    ("billing/meter_events", "medición de uso para facturación"),
    ("commerce/product_catalog", "catálogo (preview)"),
    ("financial_accounts", "money management (preview)"),
)

VERDICT = {
    400: "EXISTE (pide cuerpo o cuenta v2)",
    401: "clave inválida",
    403: "EXISTE (sin permiso con pk_)",
    404: "no existe en esta cuenta",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mictlybot.v2probe")
    parser.add_argument("-t", "--target", help="perfil cuyo key se usa")
    parser.add_argument("--raw", action="store_true", help="imprime el cuerpo")
    args = parser.parse_args(argv)

    config = load_config(require_token=False)
    registry = TargetRegistry.from_config(config)
    try:
        target = registry.get(args.target)
    except TargetError as exc:
        print(exc, file=sys.stderr)
        return 2
    if not target.has_key:
        print(f"El target {target.name} no tiene clave.", file=sys.stderr)
        return 2
    if not target.key.startswith("pk_"):
        print(
            "Esta sonda está pensada para claves pk_; usa --target con una.",
            file=sys.stderr,
        )

    headers = {"Authorization": f"Bearer {target.key}", "Stripe-Version": VERSION}
    print(f"target={target.name} cuenta={target.key[7:15]}… version={VERSION}\n")

    with httpx.Client(timeout=20.0) as client:
        for path, what in PROBES:
            try:
                response = client.get(f"{BASE}/v2/{path}", headers=headers)
                code = response.status_code
            except httpx.HTTPError as exc:
                print(f"{path:<32} ERROR {exc}")
                continue
            print(f"{path:<32} {code} · {VERDICT.get(code, 'revisar')} · {what}")
            if args.raw:
                print(f"    {response.text[:300]}")

    print(
        "\nNota: /v2 no expone PaymentMethods. Las tarjetas siguen validándose "
        "por /v1/payment_methods."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
