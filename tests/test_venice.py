"""Validador de API keys de Venice.ai: clasificación y rutas por tipo de key."""

from __future__ import annotations

import httpx

from mictlybot import venice


class _Respuesta:
    def __init__(self, status_code: int, payload=None, roto: bool = False):
        self.status_code = status_code
        self._payload = payload
        self._roto = roto

    def json(self):
        if self._roto:
            raise ValueError("json roto")
        return self._payload


class _Cliente:
    """Cliente falso: enruta por ruta y deja ver qué se pidió."""

    def __init__(self, rutas: dict):
        self.rutas = rutas
        self.llamadas: list[str] = []

    def get(self, url, headers=None, timeout=None):
        ruta = url.split("/api/v1", 1)[-1]
        self.llamadas.append(ruta)
        valor = self.rutas.get(ruta)
        if valor is None:
            return _Respuesta(404, {})
        if isinstance(valor, Exception):
            raise valor
        return valor

    def close(self):
        pass


def test_key_vacia_es_invalida():
    assert venice.check_venice_key("   ")["status"] == "invalid"


def test_401_es_invalida():
    cliente = _Cliente({"/api_keys/rate_limits": _Respuesta(401, {})})
    assert venice.check_venice_key("k", cliente)["status"] == "invalid"


def test_403_es_restringida_por_allowlist():
    cliente = _Cliente({"/api_keys/rate_limits": _Respuesta(403, {})})
    assert venice.check_venice_key("k", cliente)["status"] == "restricted"


def test_500_es_error():
    cliente = _Cliente({"/api_keys/rate_limits": _Respuesta(500, {})})
    assert venice.check_venice_key("k", cliente)["status"] == "error"


def test_json_roto_es_error():
    cliente = _Cliente({"/api_keys/rate_limits": _Respuesta(200, roto=True)})
    assert venice.check_venice_key("k", cliente)["status"] == "error"


def test_fallo_de_red_es_error(monkeypatch):
    monkeypatch.setattr(venice.time, "sleep", lambda *_: None)
    cliente = _Cliente(
        {"/api_keys/rate_limits": httpx.ConnectError("sin red")}
    )
    assert venice.check_venice_key("k", cliente)["status"] == "error"


def test_inference_usa_balance_de_rate_limits():
    cliente = _Cliente(
        {
            "/api_keys/rate_limits": _Respuesta(
                200,
                {
                    "data": {
                        "balances": {"USD": 5.0, "DIEM": 1.0, "BUNDLED_CREDITS": 0},
                        "rateLimits": [{"x": 1}],
                    }
                },
            ),
            "/api_keys": _Respuesta(200, {"data": []}),
        }
    )
    resultado = venice.check_venice_key("abc123", cliente)
    assert resultado["status"] == "valid"
    assert resultado["admin"] is False
    assert resultado["type"] == "INFERENCE"
    assert resultado["balance"] == 6.0
    # Una key INFERENCE no debe tocar los endpoints de billing.
    assert not any("billing" in r for r in cliente.llamadas)


def test_admin_consulta_billing_y_suma_ganado(monkeypatch):
    cliente = _Cliente(
        {
            "/api_keys/rate_limits": _Respuesta(
                200, {"data": {"balances": {"USD": 0, "DIEM": 0}}}
            ),
            "/api_keys": _Respuesta(
                200,
                {
                    "data": [
                        {
                            "last6Chars": "abcdef",
                            "apiKeyType": "ADMIN",
                            "id": "kid-1",
                            "ipAllowlist": ["10.0.0.1"],
                        }
                    ]
                },
            ),
            "/billing/balance": _Respuesta(
                200,
                {
                    "balances": {
                        "usd": 1.5,
                        "diem": 2.0,
                        "bundledCredits": 3.0,
                        "earnedCredits": 4.0,
                    },
                    "diemEpochAllocation": 100,
                },
            ),
            "/billing/usage-history?pageSize=10": _Respuesta(
                200, {"data": [{"amount": 1, "currency": "USD", "sku": "x"}]}
            ),
        }
    )
    resultado = venice.check_venice_key("llave-abcdef", cliente)
    assert resultado["status"] == "valid"
    assert resultado["admin"] is True
    assert resultado["type"] == "ADMIN"
    assert resultado["id"] == "kid-1"
    assert resultado["allowlist"] == ["10.0.0.1"]
    # El saldo real sale de billing, no de rate_limits.
    assert resultado["balance"] == 10.5
    assert resultado["epoch_allocation"] == 100
    assert resultado["usage_history"]


def test_key_sin_saldo_sigue_siendo_valida():
    cliente = _Cliente(
        {
            "/api_keys/rate_limits": _Respuesta(
                200, {"data": {"balances": {"USD": 0, "DIEM": 0}}}
            ),
            "/api_keys": _Respuesta(200, {"data": []}),
        }
    )
    resultado = venice.check_venice_key("k", cliente)
    assert resultado["status"] == "valid"
    assert resultado["balance"] == 0.0


def test_expone_access_permitted_aunque_haya_saldo():
    """El panel puede mostrar creditos y la API negarse: el campo manda."""
    cliente = _Cliente(
        {
            "/api_keys/rate_limits": _Respuesta(
                200,
                {
                    "data": {
                        "balances": {"USD": 505.0, "DIEM": 0},
                        "accessPermitted": False,
                    }
                },
            ),
            "/api_keys": _Respuesta(200, {"data": []}),
        }
    )
    resultado = venice.check_venice_key("k", cliente)
    assert resultado["status"] == "valid"
    assert resultado["balance"] == 505.0
    assert resultado["access_permitted"] is False
    assert "SIN ACCESO A LA API" in venice.resume(resultado)


def test_resume_etiqueta_admin_y_saldo():
    assert venice.resume({"status": "valid", "admin": True, "balance": 2.5}) == (
        "VIVA [ADMIN] saldo=2.5000"
    )
    assert "401" in venice.resume({"status": "invalid"})
    assert "allowlist" in venice.resume({"status": "restricted"})
    assert "SIN ACCESO" not in venice.resume(
        {"status": "valid", "balance": 1.0, "access_permitted": True}
    )
