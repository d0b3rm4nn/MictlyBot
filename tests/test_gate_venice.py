"""Gate de Venice.ai: clasificación de rechazos de Stripe y exigencia de sesión."""

from __future__ import annotations

import asyncio
import json

import pytest

from mictlybot.cardcheck import CardData
from mictlybot.gates import venice
from mictlybot.targets import Target


class _Respuesta:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload or {})

    def json(self):
        return self._payload


class _FakeClient:
    """Cliente falso: devuelve respuestas en orden por verbo y anota las llamadas."""

    def __init__(self, rutas: dict):
        self.rutas = rutas
        self.llamadas: list[tuple[str, str, dict]] = []

    async def get(self, url, headers=None, **_kw):
        self.llamadas.append(("GET", url, {}))
        return self.rutas["GET"]

    async def post(self, url, headers=None, data=None, json=None, **_kw):
        self.llamadas.append(("POST", url, data or json or {}))
        cola = self.rutas["POST"]
        return cola.pop(0) if isinstance(cola, list) else cola


class _FakeContexto:
    def __init__(self, cliente):
        self.cliente = cliente

    async def __aenter__(self):
        return self.cliente

    async def __aexit__(self, *_exc):
        return False


CARD = CardData.parse("4509953566233704|12|2030|123")

JAR = "\n".join(
    [
        "# Netscape HTTP Cookie File",
        ".venice.ai\tTRUE\t/\tTRUE\t0\tsession\tvalor-sesion",
        ".otro.com\tTRUE\t/\tTRUE\t0\tNADA\tzzz",
    ]
)


def _perfil(**extra) -> Target:
    return Target(
        name="venice",
        mode="venice",
        endpoint=venice.URL_INTENT,
        extra={"stripe_pk": "pk_live_abc", **extra},
    )


def test_veredicto_200_es_pm_creado():
    assert venice.verdict('{"id":"pm_1"}', 200) == ("success", "VIVA - METODO CREADO")


@pytest.mark.parametrize(
    "codigo,esperado",
    [
        ("incorrect_cvc", ("info", "VIVA - BAD CVV")),
        ("card_declined", ("info", "VIVA - RECHAZO")),
        ("incorrect_number", ("danger", "MUERTA - INCORRECT NUMBER")),
        ("expired_card", ("danger", "MUERTA - CARD EXPIRED")),
        ("insufficient_funds", ("info", "VIVA - SIN FONDOS")),
    ],
)
def test_codigos_de_stripe(codigo, esperado):
    cuerpo = json.dumps({"error": {"code": codigo, "message": "x"}})
    assert venice.verdict(cuerpo, 402) == esperado


def test_codigo_desconocido_cae_en_mensaje():
    cuerpo = json.dumps({"error": {"code": "raro", "message": "Your card was declined."}})
    assert venice.verdict(cuerpo, 402) == ("info", "VIVA - RECHAZO")


def test_401_es_sin_sesion():
    assert venice.verdict('{"error":"authenticationRequired"}', 401) == (
        "dead",
        "SIN SESION",
    )
    assert venice.is_dead("", 401) and venice.is_dead("", 403)
    assert not venice.is_dead("", 200)


def test_error_de_red():
    assert venice.verdict("", 0) == ("danger", "NETWORK ERROR")


def test_json_roto_no_revienta():
    assert venice.verdict("no soy json", 500) == ("unknown", "UNKNOWN ERROR")


def test_rate_limit_y_reintento():
    assert venice.is_rate_limited("", 429)
    assert venice.should_retry(502) and venice.should_retry(504)
    assert not venice.should_retry(400)


def test_sin_jar_se_queja(tmp_path):
    with pytest.raises(venice.SinSesion):
        venice.cookie_path(_perfil())


def test_jar_inexistente_se_queja(tmp_path):
    with pytest.raises(venice.SinSesion):
        venice.cookie_path(_perfil(cookies=str(tmp_path / "no-existe.txt")))


def test_jar_valido_se_devuelve(tmp_path):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR, encoding="utf-8")
    assert venice.cookie_path(_perfil(cookies=str(ruta))) == ruta


def test_jar_filtra_solo_venice(tmp_path):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR, encoding="utf-8")
    galletas = venice._jar(ruta)
    assert galletas == {"session": "valor-sesion"}


JAR_CLERK = "\n".join(
    [
        ".venice.ai\tTRUE\t/\tTRUE\t0\t__client\tcliente-largo",
        ".venice.ai\tTRUE\t/\tTRUE\t0\t__session\tjwt-vencido",
        ".venice.ai\tTRUE\t/\tTRUE\t0\t__client_uat\t123",
    ]
)


def test_clientes_solo_exporta_la_cookie_de_larga_vida(tmp_path):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    assert venice._clientes(ruta) == "__client=cliente-largo; __client_uat=123"


def test_jwt_sale_del_fapi_aunque_el_jar_venga_vencido(tmp_path):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    cliente = _FakeClient(
        {
            "GET": _Respuesta(
                200,
                {"response": {"sessions": [{"last_active_token": {"jwt": "fresco"}}]}},
            )
        }
    )
    assert asyncio.run(venice._jwt_fresco(cliente, ruta)) == "fresco"


def test_jwt_cae_al_jar_si_el_fapi_falla(tmp_path):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    cliente = _FakeClient({"GET": _Respuesta(401, {})})
    assert asyncio.run(venice._jwt_fresco(cliente, ruta)) == "jwt-vencido"


def test_attempt_confirma_el_intent_con_payment_method_data(tmp_path, monkeypatch):
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    perfil = _perfil(cookies=str(ruta))
    cliente = _FakeClient(
        {
            "GET": _Respuesta(
                200,
                {"response": {"sessions": [{"last_active_token": {"jwt": "fresco"}}]}},
            ),
            "POST": [
                _Respuesta(200, {"data": {"clientSecret": "seti_1_secret_x"}}),
                _Respuesta(200, {"status": "succeeded", "id": "seti_1"}),
            ],
        }
    )
    monkeypatch.setattr(venice, "_cliente", lambda *_: _FakeContexto(cliente))
    raw, status = asyncio.run(venice.attempt(CARD, {}, perfil, "", None, 5.0))
    assert status == 200
    confirmacion = cliente.llamadas[-1]
    assert "/setup_intents/seti_1/confirm" in confirmacion[1]
    assert confirmacion[2]["payment_method_data[card][number]"] == "4509953566233704"
    assert "payment_method" not in confirmacion[2]


def test_veredicto_200_succeeded_es_metodo_creado():
    assert venice.verdict('{"status":"succeeded"}', 200) == (
        "success",
        "VIVA - METODO CREADO",
    )


def test_veredicto_200_con_next_action_pide_3ds():
    cuerpo = json.dumps(
        {"status": "requires_action", "next_action": {"type": "use_stripe_sdk"}}
    )
    assert venice.verdict(cuerpo, 200) == ("info", "VIVA - REQUIERE 3DS")


def test_veredicto_200_sin_campos_no_finge_rechazo():
    assert venice.verdict('{"id":"seti_1"}', 200) == ("success", "VIVA - METODO CREADO")


def test_veredicto_429_no_dice_sin_sesion():
    assert venice.verdict('{"error":"Rate limit exceeded"}', 429) == (
        "info",
        "RATE LIMIT VENICE",
    )


def test_veredicto_lee_last_setup_error():
    cuerpo = json.dumps({"last_setup_error": {"code": "incorrect_cvc"}})
    assert venice.verdict(cuerpo, 400) == ("info", "VIVA - BAD CVV")


def test_sin_stripe_pk_se_queja():
    perfil = Target(name="venice", mode="venice", endpoint=venice.URL_INTENT, extra={})
    import asyncio

    with pytest.raises(venice.SinSesion):
        asyncio.run(venice.attempt(CARD, {}, perfil, "", None, 5.0))


def test_cookie_cruda_excluye_la_session_vencida(tmp_path):
    """Enviar `__session` caducado tira 401 aunque el Bearer sea fresco."""
    ruta = tmp_path / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    galletas = venice._cookie_cruda(ruta)
    assert "__session" not in galletas
    assert "__client=cliente-largo" in galletas


def test_ua_fijo_no_es_del_pool_viejo():
    """Cloudflare banea Chrome/41 (error 1010); el gate fija un UA actual."""
    assert "Chrome/142" in venice.UA_FIJO
    assert "Chrome/41" not in venice.UA_FIJO


def test_rechazo_del_emisor_es_viva_no_muerta():
    """Un rechazo no descarta el PAN: el emisor llego a responderle."""
    cuerpo = json.dumps(
        {"error": {"code": "card_declined", "decline_code": "generic_decline"}}
    )
    kind, etiqueta = venice.verdict(cuerpo, 402)
    assert kind == "info"
    assert etiqueta.startswith("VIVA")
    assert "MUERTA" not in etiqueta


def test_numero_malo_se_marca_muerta():
    cuerpo = json.dumps({"error": {"code": "incorrect_number"}})
    kind, etiqueta = venice.verdict(cuerpo, 402)
    assert kind == "danger"
    assert etiqueta == "MUERTA - INCORRECT NUMBER"


def test_mensaje_de_muerte_sin_codigo_tambien_muere():
    cuerpo = json.dumps({"error": {"message": "Your card number is incorrect."}})
    assert venice.verdict(cuerpo, 400) == ("danger", "MUERTA - INCORRECT NUMBER")


def test_el_generico_no_tapa_al_especifico():
    """Stripe manda `card_declined` junto al motivo; gana el motivo."""
    cuerpo = json.dumps(
        {"error": {"code": "card_declined", "decline_code": "incorrect_cvc"}}
    )
    assert venice.verdict(cuerpo, 402) == ("info", "VIVA - BAD CVV")
    cuerpo = json.dumps(
        {"error": {"code": "card_declined", "decline_code": "live_mode_test_card"}}
    )
    assert venice.verdict(cuerpo, 400) == ("info", "VIVA - TARJETA DE PRUEBA")


def _confirmacion(ident: dict[str, str]) -> dict[str, str]:
    """Corre `attempt` con un cliente falso y devuelve el cuerpo del confirm."""
    cliente = _FakeClient(
        {
            "GET": _Respuesta(
                200, {"response": {"sessions": [{"last_active_token": {"jwt": "j"}}]}}
            ),
            "POST": [
                _Respuesta(200, {"data": {"clientSecret": "seti_1_secret_x"}}),
                _Respuesta(200, {"status": "succeeded", "id": "seti_1"}),
            ],
        }
    )
    import tempfile
    from pathlib import Path

    ruta = Path(tempfile.mkdtemp()) / "c.txt"
    ruta.write_text(JAR_CLERK, encoding="utf-8")
    perfil = _perfil(cookies=str(ruta))
    original = venice._cliente
    venice._cliente = lambda *_: _FakeContexto(cliente)
    try:
        asyncio.run(venice.attempt(CARD, ident, perfil, "", None, 5.0))
    finally:
        venice._cliente = original
    return cliente.llamadas[-1][2]


def test_usa_el_campo_street_no_address():
    """`_identity` produce `street`; leer `address` mandaba siempre el relleno."""
    forma = _confirmacion(
        {
            "firstname": "Ana",
            "lastname": "Ruiz",
            "street": "Av. Reforma 12",
            "city": "Tampico",
            "zip": "89000",
            "country": "MX",
        }
    )
    assert forma["payment_method_data[billing_details][address][line1]"] == (
        "Av. Reforma 12"
    )
    assert forma["payment_method_data[billing_details][name]"] == "Ana Ruiz"


def test_el_pais_sale_del_ident_no_es_mx_fijo():
    forma = _confirmacion({"firstname": "J", "lastname": "D", "country": "US"})
    assert forma["payment_method_data[billing_details][address][country]"] == "US"


def test_sin_pais_cae_en_mx():
    forma = _confirmacion({"firstname": "J", "lastname": "D"})
    assert forma["payment_method_data[billing_details][address][country]"] == "MX"


def test_sin_direccion_no_manda_relleno():
    """Media direccion inventada es peor que ninguna: no debe aparecer line1."""
    forma = _confirmacion({"firstname": "J", "lastname": "D", "country": "MX"})
    assert "payment_method_data[billing_details][address][line1]" not in forma
    assert "payment_method_data[billing_details][address][postal_code]" not in forma
    assert "TITULAR PRUEBA" not in forma.values()
