"""Caza de tiendas con gate viable: mina el recon existente y confirma en vivo.

Tres pasos, del más barato al más caro:

1. **Minería** — saca dominios de lo que ya hay en `~/Targets/` (whatweb, httpx,
   listas de subdominios, README). No vuelve a descubrir nada.
2. **Fingerprint** — clasifica stack (WooCommerce, Shopify, Magento, WordPress)
   y detecta qué pasarelas usa de verdad, por sus hosts de JS.
3. **Sondeo** — solo a los candidatos: prueba la Store API de WooCommerce, y
   marca los bloqueos conocidos (ACO Checkout, reCAPTCHA).

Salida: tabla en consola y CSV, con una columna `gate` que dice qué comando del
bot sirve para esa tienda.

Uso:
    python -m tools.gate_hunt                     # todo, con sondeo
    python -m tools.gate_hunt --offline           # sin red
    python -m tools.gate_hunt --only 2.Shops      # un sector
    python -m tools.gate_hunt --out /tmp/hunt.csv
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx

RAIZ = Path.home() / "Targets"

# Hosts de JS de cada pasarela: si aparece, la integración existe de verdad.
PASARELAS: dict[str, tuple[str, ...]] = {
    "stripe": ("js.stripe.com", "stripe.com/v3", "checkout.stripe.com"),
    "mercadopago": ("sdk.mercadopago.com", "mercadopago.com/v2", "mercadopago.js"),
    "conekta": ("conekta.io", "conekta.js", "checkout.conekta.com"),
    "adyen": ("checkoutshopper", "adyen.com", "adyenpayments"),
    "braintree": ("braintreegateway.com", "braintree-api.com", "braintree.js"),
    "paypal": ("paypal.com/sdk", "paypalobjects.com"),
    "openpay": ("openpay.mx", "openpay.co", "openpay.js"),
    "shopify": ("cdn.shopify.com", "shopifycloud.com", "shopify.com/s/files"),
}

# Stack de tienda -> comando del bot que le corresponde.
STACK_GATE: dict[str, str] = {
    "WooCommerce": "/woo",
    "Shopify": "/shop",
}

# Huellas de stack en whatweb/cabeceras/HTML.
STACK_MARCAS: dict[str, tuple[str, ...]] = {
    "WooCommerce": ("woocommerce", "wc-ajax", "/wp-content/plugins/woocommerce"),
    "Shopify": ("shopify", "cdn.shopify.com", "myshopify"),
    "Magento": ("magento", "mage/cookies"),
    "PrestaShop": ("prestashop",),
    "WordPress": ("wordpress", "wp-content", "wp-json"),
}

# Bloqueos que ya costaron un intento fallido.
BLOQUEOS = {
    "aco": ("aco-wc-checkout", "aco_checkout", "aco-wc-"),
    "recaptcha": ("recaptcha/api.js", "g-recaptcha", "recaptcha/api2"),
    "hcaptcha": ("hcaptcha.com", "h-captcha"),
}


@dataclass(slots=True)
class Candidato:
    dominio: str
    origen: str = ""
    stacks: set[str] = field(default_factory=set)
    pasarelas: set[str] = field(default_factory=set)
    bloqueos: set[str] = field(default_factory=set)
    store_api: str = ""
    status: int = 0
    gate: str = "-"
    nota: str = ""

    def fila(self) -> dict[str, str]:
        return {
            "dominio": self.dominio,
            "gate": self.gate,
            "stack": ",".join(sorted(self.stacks)) or "-",
            "pasarelas": ",".join(sorted(self.pasarelas)) or "-",
            "store_api": self.store_api or "-",
            "bloqueos": ",".join(sorted(self.bloqueos)) or "-",
            "http": str(self.status or "-"),
            "nota": self.nota,
            "origen": self.origen,
        }


# --- paso 1: mineria ---------------------------------------------------------

_URL = re.compile(r"https?://([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})")
_BARE = re.compile(r"\b([a-z0-9-]+(?:\.[a-z0-9-]+)+\.(?:mx|com|shop|net|co|pe|ar|cl))\b")

# Ruido que no es tienda.
_EXCLUIR = (
    "google.com", "gstatic.com", "facebook.com", "instagram.com", "youtube.com",
    "twitter.com", "x.com", "w3.org", "schema.org", "jquery.com", "cloudflare.com",
    "bootstrapcdn.com", "fonts.googleapis.com", "gravatar.com", "shields.io",
    # Infraestructura que aparece en dumps de recon y nunca es tienda.
    "amazonaws.com", "censys.io", "github.io", "gitlab.io", "herokuapp.com",
    "azurewebsites.net", "cloudfront.net", "akamai.net", "fastly.net",
    "sentry.io", "newrelic.com", "zendesk.com", "salesforce.com", "atlassian.net",
    "jetbrains.com", "office.com", "microsoft.com", "apple.com", "adobe.com",
    # Dominios de especificacion/documentacion que salen en el HTML.
    "api.w.org", "w.org", "wordpress.org", "woocommerce.com", "shopify.com",
    "schema.org", "gmpg.org", "ogp.me", "purl.org", "xmlns.com",
)

# Directorios que no aportan dominios y pesan GB (APK descompilados, deps).
_PODAR = (
    "smali", "decompiled", "apktool", "jadx", "node_modules", ".git",
    "apk_decompiled", "apk_decoded", "apk-extracted", "decode_base",
    "decompiled_test", "__pycache__", ".venv",
)

# Ningun archivo util de recon pasa de esto; los dumps enormes solo cuestan IO.
_MAX_BYTES = 8 * 1024 * 1024


def _limpiar(host: str) -> str:
    host = host.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def _valido(host: str) -> bool:
    if not host or len(host) > 80 or "." not in host:
        return False
    etiqueta = host.split(".")[0]
    # Registros DNS y hosts de servicio: nunca son tienda.
    if etiqueta in _HOSTS_SERVICIO:
        return False
    # ns53, correo1, ipv6... el prefijo basta.
    if _SERVICIO_PREFIJO.match(etiqueta):
        return False
    return not any(host.endswith(r) or host == r for r in _EXCLUIR)


# Primer label de hosts que jamás sirven una tienda.
_HOSTS_SERVICIO = frozenset(
    {
        "ns", "ns1", "ns2", "ns3", "ns4", "dns", "mail", "webmail", "smtp",
        "pop", "imap", "webdisk", "cpcalendars", "cpcontacts", "whm", "cpanel",
        "autodiscover", "spf", "dkim", "whois", "shops", "support", "help",
        "dev", "staging", "test", "demo",
    }
)

# `ns53`, `ns1`, `correo2`, `ipv6`, `autoconfig`... por prefijo.
_SERVICIO_PREFIJO = re.compile(
    r"^(ns\d*|correo\d*|mail\d*|ipv6|autoconfig|autodiscover|webmail\d*|"
    r"smtp\d*|pop\d*|imap\d*|cp[a-z]*|whm\d*|dns\d*)$"
)


def minar(raiz: Path, solo: str | None = None) -> dict[str, Candidato]:
    """Dominios vistos en el recon, con su origen."""
    encontrados: dict[str, Candidato] = {}
    patrones = (
        "whatweb*.json", "whatweb*.txt", "httpx*", "*subs*.txt",
        "all_subs.txt", "todos-subs.txt", "README.md", "*webchk*.txt",
    )
    for objetivo in sorted(raiz.iterdir()):
        if not objetivo.is_dir():
            continue
        if solo and solo.lower() not in objetivo.name.lower():
            continue
        # os.walk con poda: rglob entraba en 118 directorios de APK y en 1.3M
        # archivos, por eso tardaba minutos.
        for carpeta, subcarpetas, archivos in os.walk(objetivo):
            subcarpetas[:] = [
                d for d in subcarpetas if not any(p in d.lower() for p in _PODAR)
            ]
            for nombre in archivos:
                # fnmatch y no startswith: `"whatweb*.json".rstrip("*")` no quita
                # el asterisco del medio y no casaba nunca.
                if not any(fnmatch.fnmatch(nombre.lower(), p) for p in patrones):
                    continue
                archivo = Path(carpeta) / nombre
                try:
                    if archivo.stat().st_size > _MAX_BYTES:
                        continue
                    texto = archivo.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                # whatweb.json trae el fingerprint en `plugins`: se usa para
                # sembrar el stack además de para sacar el dominio.
                if archivo.suffix == ".json" and "whatweb" in archivo.name:
                    for destino, stacks in _leer_whatweb(texto):
                        host = _limpiar(_URL.sub(r"\1", destino))
                        if not _valido(host):
                            continue
                        candidato = encontrados.setdefault(
                            host,
                            Candidato(
                                dominio=host,
                                origen=str(archivo.relative_to(raiz)),
                            ),
                        )
                        candidato.stacks |= stacks
                    continue
                for host in set(_URL.findall(texto)) | set(
                    _BARE.findall(texto.lower())
                ):
                    host = _limpiar(host)
                    if not _valido(host):
                        continue
                    if host not in encontrados:
                        encontrados[host] = Candidato(
                            dominio=host, origen=str(archivo.relative_to(raiz))
                        )
    return encontrados


def _leer_whatweb(texto: str) -> list[tuple[str, set[str]]]:
    """(dominio, stacks) de un whatweb.json. Los plugins son la mina."""
    try:
        datos = json.loads(texto)
    except ValueError:
        return []
    salida: list[tuple[str, set[str]]] = []
    for entrada in datos if isinstance(datos, list) else [datos]:
        if not isinstance(entrada, dict):
            continue
        destino = str(entrada.get("target") or "")
        if not destino:
            continue
        # El stack puede estar en la clave del plugin o, más a menudo, dentro de
        # `MetaGenerator.string` como "WooCommerce 10.3.7". Se juntan las dos.
        nombres = " ".join(entrada.get("plugins") or {}).lower()
        for datos_plugin in (entrada.get("plugins") or {}).values():
            if not isinstance(datos_plugin, dict):
                continue
            nombres += " " + str(datos_plugin.get("version") or "").lower()
            cadenas = datos_plugin.get("string")
            if isinstance(cadenas, list):
                nombres += " " + " ".join(str(c) for c in cadenas).lower()
        stacks = {
            stack
            for stack, marcas in STACK_MARCAS.items()
            if any(m in nombres for m in marcas)
        }
        salida.append((destino, stacks))
    return salida


# --- paso 2 y 3: fingerprint y sondeo ---------------------------------------


async def _fusilar(
    cliente: httpx.AsyncClient, candidato: Candidato, semilla: asyncio.Semaphore
) -> None:
    async with semilla:
        hosts = [f"https://{candidato.dominio}"]
        for base in hosts:
            try:
                respuesta = await cliente.get(base, timeout=12.0)
            except httpx.HTTPError:
                continue
            candidato.status = respuesta.status_code
            texto = respuesta.text[:400_000].lower()
            _marcar(candidato, texto)
            await _probar_woo(cliente, candidato, base)
            return


def _marcar(candidato: Candidato, texto: str) -> None:
    for stack, marcas in STACK_MARCAS.items():
        if any(m in texto for m in marcas):
            candidato.stacks.add(stack)
    for pasarela, marcas in PASARELAS.items():
        if any(m in texto for m in marcas):
            candidato.pasarelas.add(pasarela)
    for bloqueo, marcas in BLOQUEOS.items():
        if any(m in texto for m in marcas):
            candidato.bloqueos.add(bloqueo)


async def _probar_woo(
    cliente: httpx.AsyncClient, candidato: Candidato, base: str
) -> None:
    """Store API de WooCommerce: la señal fuerte de que /woo puede funcionar."""
    try:
        r = await cliente.get(f"{base}/wp-json/wc/store/v1/cart", timeout=12.0)
    except httpx.HTTPError:
        return
    if r.status_code == 200 and "currency_code" in r.text:
        candidato.store_api = "abierta"
        candidato.stacks.add("WooCommerce")
        # ACO no aparece en la home: se detecta por su namespace de la API.
        # Sin esto, una tienda bloqueada se marca como candidata limpia.
        for ruta, marca in (
            ("/wp-json/aco-wc-checkout/v1", "aco"),
            ("/wp-json/awcfe/v1", "aco"),
        ):
            try:
                sonda = await cliente.get(f"{base}{ruta}", timeout=10.0)
            except httpx.HTTPError:
                continue
            if sonda.status_code < 500 and "namespace" in sonda.text:
                candidato.bloqueos.add(marca)
                break
        return
    if r.status_code in (401, 403):
        candidato.store_api = f"cerrada({r.status_code})"


def decidir(candidato: Candidato) -> None:
    """Traduce huellas a un veredicto con el comando concreto."""
    if candidato.store_api == "abierta":
        if "aco" in candidato.bloqueos:
            candidato.gate = "/woo"
            candidato.nota = "Store API ok pero ACO bloquea el checkout"
        else:
            candidato.gate = "/woo"
            candidato.nota = "candidato limpio"
        return
    if "Shopify" in candidato.stacks:
        candidato.gate = "/shop"
        candidato.nota = "Shopify: necesita token de sales channel"
        return
    for stack, gate in STACK_GATE.items():
        if stack in candidato.stacks:
            candidato.gate = gate
            candidato.nota = "stack detectado, Store API no confirmada"
            return
    if candidato.pasarelas:
        candidato.nota = "pasarela visible, sin API de tienda"
        return
    if not candidato.gate:
        candidato.gate = "-"


async def sondear(
    candidatos: list[Candidato], concurrencia: int = 20
) -> None:
    semilla = asyncio.Semaphore(concurrencia)
    cabeceras = {
        "user-agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
        ),
        "accept-language": "es-MX,es;q=0.9,en;q=0.8",
    }
    async with httpx.AsyncClient(
        follow_redirects=True, headers=cabeceras, verify=False
    ) as cliente:
        await asyncio.gather(*(_fusilar(cliente, c, semilla) for c in candidatos))


# --- presentacion ------------------------------------------------------------


def imprimir(candidatos: list[Candidato]) -> None:
    utiles = [c for c in candidatos if c.gate != "-"]
    utiles.sort(key=lambda c: (c.gate == "", c.gate, c.dominio))
    print(f"\n{'dominio':<38} {'gate':<7} {'stack':<22} {'pasarelas':<26} nota")
    print("-" * 118)
    for c in utiles:
        stack = ",".join(sorted(c.stacks))[:21] or "-"
        pagos = ",".join(sorted(c.pasarelas))[:25] or "-"
        print(f"{c.dominio:<38} {c.gate:<7} {stack:<22} {pagos:<26} {c.nota}")
    print(f"\n{len(utiles)} candidatos de {len(candidatos)} dominios")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gate_hunt")
    parser.add_argument("--root", default=str(RAIZ), help="raiz del inventario")
    parser.add_argument("--only", help="filtrar por nombre de sector")
    parser.add_argument("--offline", action="store_true", help="sin sondeo en vivo")
    parser.add_argument("--limit", type=int, default=0, help="tope de dominios")
    parser.add_argument("-c", "--concurrency", type=int, default=20)
    parser.add_argument("--out", default="gate_hunt.csv")
    args = parser.parse_args(argv)

    raiz = Path(args.root).expanduser()
    if not raiz.is_dir():
        print(f"No existe {raiz}", file=sys.stderr)
        return 2

    candidatos = minar(raiz, args.only)
    print(f"mineria: {len(candidatos)} dominios unicos")
    if args.limit:
        candidatos = dict(list(candidatos.items())[: args.limit])

    lista = list(candidatos.values())
    if not args.offline:
        print(f"sondeo: {len(lista)} hosts (concurrencia {args.concurrency})")
        asyncio.run(sondear(lista, args.concurrency))

    for c in lista:
        decidir(c)

    imprimir(lista)
    salida = Path(args.out)
    with salida.open("w", newline="", encoding="utf-8") as fh:
        escritor = csv.DictWriter(fh, fieldnames=list(lista[0].fila()) if lista else [])
        escritor.writeheader()
        for c in sorted(lista, key=lambda x: (x.gate == "", x.dominio)):
            escritor.writerow(c.fila())
    print(f"csv: {salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
