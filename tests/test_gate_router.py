"""Router de comandos de gate: cada comando fija su pasarela."""

from __future__ import annotations

import asyncio

from mictlybot.gates import registry


def test_mp_apunta_a_territorio():
    gate = registry.find("mp")
    assert gate is not None
    assert gate.target == "territorio"


def test_str1_apunta_a_stripe_v1():
    gate = registry.find("str1")
    assert gate is not None
    assert gate.target == "cinemex"


def test_desconocido():
    assert registry.find("nope") is None


def test_comandos_sin_duplicados():
    nombres = [g.command for g in registry.GATE_COMMANDS]
    assert len(nombres) == len(set(nombres))


# --- handler: el comando fija el target y el «+» pide cobrar ---


class _Msg:
    def __init__(self, texto):
        self.text = texto
        self.sent = []

    async def reply_text(self, text, **_kw):
        self.sent.append(text)

        sent = self.sent

        class _W:
            async def edit_text(self, t, **_k):
                sent.append(t)

        return _W()


class _Update:
    def __init__(self, texto):
        self.message = _Msg(texto)
        self.effective_user = type("U", (), {"id": 7})()


class _Registro:
    def __init__(self, visto):
        self.visto = visto

    def get(self, nombre):
        self.visto["target"] = nombre
        return type("T", (), {"name": "cinemex", "has_key": True, "mode": "stripe"})()


def _ctx(visto):
    from mictlybot.ratelimit import RateLimiter

    return type(
        "C",
        (),
        {
            "bot_data": {
                "check_limiter": RateLimiter(10),
                "targets": _Registro(visto),
                "bin_client": object(),
                "proxy_pool": None,
                "footer": "",
                "http_timeout": 5.0,
            }
        },
    )()


def _correr(texto, visto, monkeypatch):
    from mictlybot import cardcheck, handlers

    async def fake_check(*_a, **kw):
        visto["level"] = kw.get("level")
        return cardcheck.CheckResult(kind="info", label="OK", target="cinemex")

    monkeypatch.setattr(handlers, "check_stripe", fake_check)
    asyncio.run(handlers.check_cmd(_Update(texto), _ctx(visto)))


def test_mp_usa_su_target(monkeypatch):
    visto = {}
    _correr("/mp 5303460000000009|12|2030|123", visto, monkeypatch)
    assert visto["target"] == "territorio"


def test_el_mas_cobra(monkeypatch):
    visto = {}
    _correr("/mp+ 5303460000000009|12|2030|123", visto, monkeypatch)
    assert visto["target"] == "territorio"
    assert visto["level"] == "charge"


def test_sin_mas_no_cobra(monkeypatch):
    visto = {}
    _correr(".mp 5303460000000009|12|2030|123", visto, monkeypatch)
    assert visto["level"] is None


def test_str1_no_cobra_por_defecto(monkeypatch):
    visto = {}
    _correr("/str1 4571736012345678|12|2028|123", visto, monkeypatch)
    assert visto["target"] == "cinemex"
    assert visto["level"] is None


def test_uso_sin_argumentos(monkeypatch):
    visto = {}
    update = _Update("/mp")
    mod = __import__("mictlybot.handlers", fromlist=["check_cmd"])
    asyncio.run(mod.check_cmd(update, _ctx(visto)))
    assert "Uso" in " ".join(update.message.sent)
