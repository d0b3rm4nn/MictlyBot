"""Exporta cookies de Amazon desde el navegador a un jar Netscape.

Dos vías, porque ninguna sirve siempre:

1. **Archivo (Chrome/Firefox).** Descifra el `Cookies`/`cookies.sqlite` del
   perfil. En Chrome Linux las cookies van con AES-128-CBC (`v11`) derivando la
   clave del llavero (PBKDF2-SHA1, salt `saltysalt`, 1 iteración) y el valor
   limpio va tras `sha256(host)`; también existe el esquema nuevo `v31`
   (AES-256-GCM). En Firefox las cookies suelen ir en claro.
2. **CDP (`--cdp`).** Se conecta a un Chrome ya abierto con
   `--remote-debugging-port` y usa `Network.getAllCookies`. Es la vía que
   funciona cuando el llavero está bloqueado o las cookies son ilegibles.

Solo exporta dominios amazon.* y nombres útiles. Uso:

    python -m mictlybot.cookies amzmx
    python -m mictlybot.cookies amzmx --cdp 9222
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

PERFILES_MOZILLA = Path.home() / ".mozilla" / "firefox"
PERFILES_CHROME = (
    Path.home() / ".config" / "google-chrome",
    Path.home() / ".config" / "chromium",
)

DESTINOS = {
    "amzmx": ("amazon.com.mx", "cookies_amzmx.txt"),
    "amzeu": ("amazon.com", "cookies_amzeu.txt"),
    "amzes": ("amazon.es", "cookies_amzes.txt"),
    # Google Pay: la sesion es de la cuenta de Google, no del marketplace.
    "gpay": ("google.com", "cookies_gpay.txt"),
    # Venice: la sesion es de la plataforma y viaja como cookie en api/app/*.
    "vnc": ("venice.ai", "cookies_vnc.txt"),
}

# `csm-hit`/`aws-waf-token` se dejan fuera: rotan solas y no aportan sesión.
IMPORTANTES = (
    "at-",
    "session-",
    "ubid-",
    "x-",
    "sst-",
    "lc-",
    "i18n-",
    "sess-",
    "sso-",
    "id_",
    # Google: SID/HSID/SSID son la sesión; SAPISID es la de las apps web.
    "SID",
    "HSID",
    "SSID",
    "APISID",
    "SAPISID",
    "__Secure-",
    "__Host-",
    # `__Secure-OSID` es POR SERVICIO: la de pay.google.com es la que
    # autentica en el wallet, no la de mail o photos.
    "OSID",
)

# Venice usa Clerk: la sesion viaja en `__session` y el refresh en `__refresh_`.
# Los marcadores de arriba son de Google/Amazon y no la cubren, asi que el
# destino trae los suyos y sustituyen a los genericos.
IMPORTANTES_VNC = (
    "__session",
    "__refresh_",
    "__client",
    "__client_uat",
    "__Host-",
    "__Secure-",
)

SALT = b"saltysalt"
ITERACIONES = 1


# --- llavero de Chrome -------------------------------------------------------


def _clave_chrome() -> bytes | None:
    """Clave del llavero vía Secret Service. None si no se puede."""
    try:
        import secretstorage
    except ImportError:
        return None
    try:
        bus = secretstorage.dbus_init()
        coleccion = secretstorage.get_default_collection(bus)
        if coleccion.is_locked():
            coleccion.unlock()
        for item in coleccion.get_all_items():
            if item.get_attributes().get("application") == "chrome":
                return bytes(item.get_secret())
    except Exception:
        return None
    return None


def _aes_cbc(clave: bytes, blob: bytes) -> bytes | None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    if len(blob) % 16:
        return None
    descifrador = Cipher(algorithms.AES(clave), modes.CBC(b" " * 16)).decryptor()
    crudo = descifrador.update(blob) + descifrador.finalize()
    return crudo[: -crudo[-1]] if crudo else b""


def _descifrar(pw: bytes, host: str, valor: bytes) -> str | None:
    """Descifra `v11`/`v31`. Devuelve None si el esquema no se reconoce."""
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except ImportError:
        return None

    if valor[:3] == b"v10":  # sin cifrar (Linux antiguo / texto plano)
        return valor[3:].decode("utf-8", "replace")

    if valor[:3] == b"v11":
        clave = PBKDF2HMAC(
            algorithm=hashes.SHA1(), length=16, salt=SALT, iterations=ITERACIONES
        ).derive(pw)
        limpio = _aes_cbc(clave, valor[3:])
        if limpio is None:
            return None
        # Chrome moderno antepone sha256(host); las versiones viejas no.
        sello = hashlib.sha256(host.encode()).digest()
        if limpio.startswith(sello):
            limpio = limpio[len(sello) :]
        return limpio.decode("utf-8", "replace")

    if valor[:3] == b"v31":
        # AES-256-GCM: clave de 32 bytes, nonce de 12 tras el prefijo.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        clave = PBKDF2HMAC(
            algorithm=hashes.SHA1(), length=32, salt=SALT, iterations=ITERACIONES
        ).derive(pw)
        cuerpo = valor[3:]
        return AESGCM(clave).decrypt(cuerpo[:12], cuerpo[12:], host.encode()).decode(
            "utf-8", "replace"
        )

    return None


# --- lectura de perfiles -----------------------------------------------------


def _perfil_mozilla(nombre: str | None) -> Path | None:
    if nombre:
        return PERFILES_MOZILLA / nombre
    candidatos = [
        p for p in PERFILES_MOZILLA.glob("*") if (p / "cookies.sqlite").exists()
    ]
    if not candidatos:
        return None
    candidatos.sort(key=lambda p: (p / "cookies.sqlite").stat().st_mtime, reverse=True)
    return candidatos[0]


def _perfil_chrome(nombre: str | None) -> Path | None:
    if nombre:
        return Path(nombre).expanduser()
    for base in PERFILES_CHROME:
        for perfil in (base / "Default", base / "Profile 1", base / "Profile 2"):
            if (perfil / "Cookies").exists():
                return perfil
    return None


def _copia(origen: Path) -> Path:
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp:
        destino = Path(tmp.name)
    shutil.copy2(origen, destino)  # el navegador bloquea la base viva
    return destino


def _desde_mozilla(jar: Path, host: str) -> list[tuple[str, str, str, bool, int]]:
    copia = _copia(jar)
    try:
        con = sqlite3.connect(copia)
        filas = con.execute(
            "SELECT host, path, name, value, isSecure, expiry FROM moz_cookies "
            "WHERE host LIKE ? AND value != ''",
            (f"%{host}%",),
        ).fetchall()
        con.close()
    finally:
        copia.unlink(missing_ok=True)
    return [(h, p, n, v, bool(s), e) for h, p, n, v, s, e in filas]


def _desde_chrome(
    jar: Path, host: str, pw: bytes
) -> list[tuple[str, str, str, bool, int]]:
    copia = _copia(jar)
    try:
        con = sqlite3.connect(copia)
        filas = con.execute(
            "SELECT host_key, path, name, value, encrypted_value, is_secure, "
            "expires_utc FROM cookies WHERE host_key LIKE ?",
            (f"%{host}%",),
        ).fetchall()
        con.close()
    finally:
        copia.unlink(missing_ok=True)

    salida = []
    for h, p, n, valor, cifrado, secure, expira in filas:
        if not valor and cifrado:
            valor = _descifrar(pw, h, cifrado) or ""
        if valor:
            # expires_utc va en microsegundos desde 1601.
            segundos = int(expira / 1_000_000 - 11644473600) if expira else 0
            salida.append((h, p, n, valor, bool(secure), segundos))
    return salida


def _desde_cdp(puerto: int, host: str) -> list[tuple[str, str, str, bool, int]]:
    import json

    import httpx

    objetivo = httpx.get(f"http://127.0.0.1:{puerto}/json/list", timeout=10).json()
    pagina = next((o for o in objetivo if o.get("webSocketDebuggerUrl")), None)
    if pagina is None:
        raise SystemExit("CDP sin pestañas depurables.")
    # ws vía websocket-client si está; si no, se avisa.
    try:
        import websocket
    except ImportError:
        raise SystemExit("Falta websocket-client para la vía CDP.") from None
    ws = websocket.create_connection(pagina["webSocketDebuggerUrl"], timeout=20)
    ws.send(json.dumps({"id": 1, "method": "Network.getAllCookies"}))
    datos = json.loads(ws.recv())
    ws.close()
    salida = []
    for c in datos.get("result", {}).get("cookies", []):
        if host not in c.get("domain", ""):
            continue
        expira = int(c.get("expires", 0) or 0)
        salida.append(
            (
                c.get("domain", ""),
                c.get("path", "/"),
                c.get("name", ""),
                c.get("value", ""),
                bool(c.get("secure")),
                expira if expira > 0 else 0,
            )
        )
    return salida


def exportar(filas, salida: Path, host: str, marcadores=IMPORTANTES) -> int:
    lineas = ["# Netscape HTTP Cookie File", f"# {host} · {time.ctime()}", ""]
    total = 0
    for h, path, nombre, valor, secure, expira in filas:
        # Autocontenido: filtra host y nombre aunque el llamador ya acote.
        if host not in h or not nombre.startswith(marcadores):
            continue
        lineas.append(
            "\t".join(
                [
                    h,
                    "TRUE",
                    path or "/",
                    "TRUE" if secure else "FALSE",
                    str(expira or 0),
                    nombre,
                    valor,
                ]
            )
        )
        total += 1
    lineas.append("")
    salida.write_text("\n".join(lineas), encoding="utf-8")
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mictlybot.cookies")
    parser.add_argument("gate", choices=sorted(DESTINOS), help="marketplace de destino")
    parser.add_argument("--profile", help="perfil de navegador concreto")
    parser.add_argument("--out", help="ruta de salida del jar")
    parser.add_argument(
        "--cdp", type=int, help="puerto de depuración de un Chrome ya abierto"
    )
    args = parser.parse_args(argv)

    host, por_defecto = DESTINOS[args.gate]
    salida = Path(args.out) if args.out else Path(por_defecto)

    if args.cdp:
        filas = _desde_cdp(args.cdp, host)
        origen = f"CDP :{args.cdp}"
    else:
        chrome = _perfil_chrome(args.profile)
        if chrome is not None:
            pw = _clave_chrome()
            if pw is None:
                print(
                    "No pude leer la clave del llavero. Usa --cdp con un Chrome "
                    "abierto con --remote-debugging-port, o --profile de Firefox.",
                    file=sys.stderr,
                )
                return 2
            filas = _desde_chrome(chrome / "Cookies", host, pw)
            origen = str(chrome)
        else:
            mozilla = _perfil_mozilla(args.profile)
            if mozilla is None:
                print("No encontré perfil de Chrome ni de Firefox.", file=sys.stderr)
                return 2
            filas = _desde_mozilla(mozilla / "cookies.sqlite", host)
            origen = str(mozilla)

    marcadores = IMPORTANTES_VNC if args.gate == "vnc" else IMPORTANTES
    total = exportar(filas, salida, host, marcadores)
    print(f"origen:   {origen}")
    print(f"salida:   {salida}  ({total} cookies)")
    if total == 0:
        print(f"\nNo hay cookies de {host}. Inicia sesión y repite.", file=sys.stderr)
        return 1
    # El marcador de sesión depende del sitio: `at-*` en Amazon, `SID` en Google,
    # `__session` en Venice (Clerk).
    marcador = {"gpay": "SID", "vnc": "__session"}.get(args.gate, "at-")
    if marcador not in salida.read_text(encoding="utf-8"):
        print(
            f"\nAviso: falta `{marcador}`. Sin ella la sesión no vale.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
