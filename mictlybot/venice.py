"""Valida API keys de Venice.ai.

Portado a `httpx` desde el checker de Mr Black (@mr_blackk1): el original
dependia de `requests`, que no esta en el venv del proyecto. Se conservan la
logica de clasificacion y los endpoints; se descartan el banner, los hilos y la
escritura a archivo, que son de la CLI suelta y aqui los maneja `keycheck`.

Flujo (base https://api.venice.ai/api/v1):
    GET /api_keys/rate_limits   -> valida la key (sirve con INFERENCE y ADMIN)
    GET /api_keys               -> metadatos de la key (solo ADMIN)
    GET /billing/balance        -> balances DIEM/USD/bundled/earned (solo ADMIN)
    GET /billing/usage-history  -> ultimas cargas de uso (solo ADMIN)

Clasificacion:
    valid      -> key viva; `balance` dice si tiene saldo (0.0 = sin fondos)
    restricted -> 403, allowlist de IP que no incluye al cliente
    invalid    -> 401
    error      -> red, 429 agotado, 5xx o JSON roto
"""

from __future__ import annotations

import time

import httpx

BASE = "https://api.venice.ai/api/v1"
TIMEOUT = 20.0
REINTENTOS = 2
UA = "venice-key-checker/1.0 (+tg:@mr_blackk1)"


def _get(cliente: httpx.Client, ruta: str, llave: str) -> httpx.Response | None:
    """GET con reintentos para 429 y fallos de red. None si no hubo respuesta."""
    encabezados = {
        "Authorization": f"Bearer {llave}",
        "Accept": "application/json",
        "User-Agent": UA,
    }
    for intento in range(REINTENTOS + 1):
        try:
            respuesta = cliente.get(
                BASE + ruta, headers=encabezados, timeout=TIMEOUT
            )
        except httpx.HTTPError:
            time.sleep(1 + intento)
            continue
        if respuesta.status_code == 429 and intento < REINTENTOS:
            time.sleep(2 + intento * 2)
            continue
        return respuesta
    return None


def _float(valor) -> float:
    try:
        return float(valor or 0)
    except (TypeError, ValueError):
        return 0.0


def check_venice_key(llave: str, cliente: httpx.Client | None = None) -> dict:
    """Consulta una key y devuelve el veredicto normalizado.

    Nunca lanza: cualquier fallo se reporta como `status: "error"` para que el
    llamador no tenga que distinguir entre red caida y JSON invalido.
    """
    llave = (llave or "").strip()
    if not llave:
        return {"status": "invalid"}

    propio = cliente is None
    if propio:
        cliente = httpx.Client(timeout=TIMEOUT)
    try:
        # 1. Validacion + rate limits (acepta INFERENCE y ADMIN)
        respuesta = _get(cliente, "/api_keys/rate_limits", llave)
        if respuesta is None:
            return {"status": "error"}
        if respuesta.status_code == 401:
            return {"status": "invalid"}
        if respuesta.status_code == 403:
            return {"status": "restricted"}
        if respuesta.status_code != 200:
            return {"status": "error"}

        try:
            carga = (respuesta.json() or {}).get("data") or {}
        except ValueError:
            return {"status": "error"}

        balances = carga.get("balances") or {}
        usd = _float(balances.get("USD"))
        diem = _float(balances.get("DIEM"))
        empaquetado = _float(balances.get("BUNDLED_CREDITS"))
        total = usd + diem + empaquetado

        # La UI puede mostrar creditos y aun asi negar la API: este campo es el
        # que manda, y el panel no lo expone.
        acceso = carga.get("accessPermitted")

        tipo = "INFERENCE"
        identificador = "-"
        creada = None
        expira = carga.get("keyExpiration") or "never"
        ultimo_uso = None
        allowlist: list[str] = []
        uso_7d: dict = {}

        # 2. Metadatos (solo ADMIN)
        metadatos = _get(cliente, "/api_keys", llave)
        if metadatos is not None and metadatos.status_code == 200:
            try:
                listado = (metadatos.json() or {}).get("data") or []
            except ValueError:
                listado = []
            sufijo = llave[-6:]
            elegida = next(
                (k for k in listado if k.get("last6Chars") == sufijo), None
            )
            if elegida:
                tipo = elegida.get("apiKeyType", "INFERENCE")
                identificador = elegida.get("id", "-")
                creada = elegida.get("createdAt")
                expira = elegida.get("expiresAt") or "never"
                ultimo_uso = elegida.get("lastUsedAt")
                allowlist = elegida.get("ipAllowlist") or []
                uso_7d = elegida.get("usage") or {}

        es_admin = tipo == "ADMIN"
        asignacion_epoca = None
        historial: list[dict] = []

        # 3. Billing (solo ADMIN): los saldos de rate_limits no son los reales
        if es_admin:
            saldo = _get(cliente, "/billing/balance", llave)
            if saldo is not None and saldo.status_code == 200:
                try:
                    cuerpo = saldo.json() or {}
                except ValueError:
                    cuerpo = {}
                b = cuerpo.get("balances") or {}
                usd = _float(b.get("usd"))
                diem = _float(b.get("diem"))
                empaquetado = _float(b.get("bundledCredits"))
                ganado = _float(b.get("earnedCredits"))
                total = usd + diem + empaquetado + ganado
                asignacion_epoca = cuerpo.get("diemEpochAllocation")

            uso = _get(cliente, "/billing/usage-history?pageSize=10", llave)
            if uso is not None and uso.status_code == 200:
                try:
                    historial = (uso.json() or {}).get("data") or []
                except ValueError:
                    historial = []

        return {
            "status": "valid",
            "admin": es_admin,
            "access_permitted": acceso,
            "type": tipo,
            "id": identificador,
            "created": creada,
            "expires": expira,
            "last_used": ultimo_uso,
            "allowlist": allowlist,
            "balance": total,
            "usd": usd,
            "diem": diem,
            "bundled": empaquetado,
            "epoch_allocation": asignacion_epoca,
            "usage_7d": uso_7d,
            "usage_history": historial,
        }
    finally:
        if propio:
            cliente.close()


def resume(resultado: dict) -> str:
    """Linea corta para la CLI, sin volcar el detalle completo."""
    estado = resultado.get("status", "error")
    if estado == "invalid":
        return "invalida (401)"
    if estado == "restricted":
        return "restringida (403, allowlist de IP)"
    if estado == "error":
        return "error de red / 429 / 5xx"
    etiqueta = "ADMIN" if resultado.get("admin") else resultado.get("type", "?")
    saldo = resultado.get("balance", 0.0)
    if resultado.get("access_permitted") is False:
        # Saldo visible pero API cerrada: es el sintoma del panel que muestra
        # creditos que no habilitan consumo.
        return f"VIVA [{etiqueta}] saldo={saldo:.4f} · SIN ACCESO A LA API"
    return f"VIVA [{etiqueta}] saldo={saldo:.4f}"
