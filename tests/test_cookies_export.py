"""Exportación de cookies: filtrado, formato Netscape y descifrado de Chrome."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from mictlybot.cookies import exportar

ESQUEMA = (
    "CREATE TABLE moz_cookies(host TEXT, path TEXT, name TEXT, value TEXT, "
    "isSecure INT, expiry INT);"
)

FILAS = [
    (".amazon.com.mx", "/", "at-acbmx", "SECRETO", 1, 0),
    (".amazon.com.mx", "/", "session-id", "111-222", 1, 0),
    (".amazon.com.mx", "/", "csm-hit", "ruido", 0, 0),
    (".google.com", "/", "at-acb", "de-google", 0, 0),
    (".amazon.com.mx", "/", "x-acbmx", "vale", 1, 0),
]


@pytest.fixture
def filas():
    return [
        (h, p, n, v, bool(s), e) for h, p, n, v, s, e in FILAS
    ]


def test_solo_exporta_claves_utiles(filas, tmp_path):
    salida = tmp_path / "out.txt"
    total = exportar(filas, salida, "amazon.com.mx")
    texto = salida.read_text(encoding="utf-8")

    assert total == 3
    assert "at-acbmx\tSECRETO" in texto
    assert "session-id" in texto
    assert "csm-hit" not in texto


def test_cabecera_netscape_y_columnas(filas, tmp_path):
    salida = tmp_path / "out2.txt"
    exportar(filas, salida, "amazon.com.mx")
    lineas = salida.read_text(encoding="utf-8").splitlines()
    assert lineas[0].startswith("# Netscape HTTP Cookie File")
    # 7 columnas separadas por tabulador, como exige el formato.
    assert len(lineas[3].split("\t")) == 7


def test_host_sin_coincidencias(filas, tmp_path):
    salida = tmp_path / "vacio.txt"
    assert exportar(filas, salida, "amazon.es") == 0
    assert Path(salida).exists()


# --- descifrado de Chrome (v11 con sha256(host) delante) ---


def _cifrar_v11(clave: bytes, host: str, valor: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    sello = hashlib.sha256(host.encode()).digest()
    crudo = sello + valor.encode()
    relleno = 16 - len(crudo) % 16
    crudo += bytes([relleno]) * relleno
    cifrador = Cipher(algorithms.AES(clave), modes.CBC(b" " * 16)).encryptor()
    return b"v11" + cifrador.update(crudo) + cifrador.finalize()


def test_descifra_v11_quitando_el_sello_de_host(tmp_path):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    from mictlybot.cookies import _descifrar

    pw = b"clave-de-prueba"
    clave = PBKDF2HMAC(
        algorithm=hashes.SHA1(), length=16, salt=b"saltysalt", iterations=1
    ).derive(pw)
    host = ".amazon.com.mx"
    blob = _cifrar_v11(clave, host, "146-8252804-4791953")

    assert _descifrar(pw, host, blob) == "146-8252804-4791953"


def test_v10_va_en_claro():
    from mictlybot.cookies import _descifrar

    assert _descifrar(b"x", ".amazon.com", b"v10valor") == "valor"


def test_esquema_desconocido_devuelve_none():
    from mictlybot.cookies import _descifrar

    assert _descifrar(b"x", ".amazon.com", b"zzz") is None


def test_lee_cookies_cifradas_del_sqlite(tmp_path):
    """Camino completo: sqlite de Chrome -> descifrado -> jar."""
    from mictlybot.cookies import _desde_chrome

    base = tmp_path / "Cookies"
    con = sqlite3.connect(base)
    con.executescript(
        "CREATE TABLE cookies(host_key TEXT, path TEXT, name TEXT, value TEXT, "
        "encrypted_value BLOB, is_secure INT, expires_utc INT);"
    )
    con.execute(
        "INSERT INTO cookies VALUES (?,?,?,?,?,?,?)",
        (
            ".amazon.com.mx",
            "/",
            "at-acbmx",
            "",
            b"v11inservible",
            1,
            0,
        ),
    )
    con.commit()
    con.close()

    filas = _desde_chrome(base, "amazon.com.mx", b"pw")
    # Con blob inválido se descarta en vez de romper.
    assert filas == []
