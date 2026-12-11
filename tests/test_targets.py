import textwrap

import pytest

from mictlybot.targets import KeyRing, TargetError, TargetRegistry


@pytest.fixture
def registry(tmp_path):
    path = tmp_path / "targets.toml"
    path.write_text(
        textwrap.dedent(
            """
            default = "uno"

            [targets.uno]
            auth = "bearer"
            keys = ["sk_live_AAA", "sk_live_BBB"]
            origin = "https://ejemplo.com"
            referer = "https://ejemplo.com/donar"

            [targets.dos]
            auth = "key"
            keys = ["pk_live_CCC"]
            """
        ),
        encoding="utf-8",
    )
    return TargetRegistry(str(path))


def test_names(registry):
    assert registry.names() == ["dos", "uno"]


def test_default(registry):
    target = registry.get()
    assert target.name == "uno"
    assert target.auth == "bearer"
    assert target.origin == "https://ejemplo.com"


def test_por_nombre(registry):
    assert registry.get("dos").auth == "key"


def test_desconocido(registry):
    with pytest.raises(TargetError):
        registry.get("nope")
    assert registry.get_or_none("nope") is None


def test_masked_key(registry):
    assert registry.get().masked_key().startswith("sk_live_AAA")


def test_rotacion_de_claves():
    ring = KeyRing(["a", "b"])
    assert ring.current() == "a"
    ring.mark_dead("a")
    assert ring.current() == "b"
    assert ring.alive == 1
    assert ring.rotate() is False


def test_sin_toml(tmp_path):
    reg = TargetRegistry(str(tmp_path / "nada.toml"))
    assert reg.names() == []
    with pytest.raises(TargetError):
        reg.get()


def test_expande_variables_de_entorno(tmp_path, monkeypatch):
    """`keys = ["${VAR}"]`: el secreto vive en `.env`, no en el TOML."""
    from mictlybot.targets import TargetRegistry

    monkeypatch.setenv("CONEKTA_KEY_1", "key_secreta_123")
    archivo = tmp_path / "t.toml"
    archivo.write_text(
        '[targets.c]\nmode = "conekta"\nkeys = ["${CONEKTA_KEY_1}"]\n',
        encoding="utf-8",
    )
    assert TargetRegistry(str(archivo)).get("c").keys == ("key_secreta_123",)


def test_variable_ausente_no_deja_credencial(tmp_path, monkeypatch):
    """Sin la variable el perfil queda sin clave y el gate dice SIN CREDENCIALES."""
    from mictlybot.targets import TargetRegistry

    monkeypatch.delenv("NO_EXISTE_ESTA_VAR", raising=False)
    archivo = tmp_path / "t.toml"
    archivo.write_text(
        '[targets.c]\nmode = "conekta"\nkeys = ["${NO_EXISTE_ESTA_VAR}"]\n',
        encoding="utf-8",
    )
    perfil = TargetRegistry(str(archivo)).get("c")
    assert perfil.keys == ()
    assert not perfil.has_key


def test_expande_dentro_de_extra(tmp_path, monkeypatch):
    from mictlybot.targets import TargetRegistry

    monkeypatch.setenv("VENICE_PK", "pk_live_x")
    archivo = tmp_path / "t.toml"
    archivo.write_text(
        '[targets.v]\nmode = "venice"\nauth = "none"\n'
        'extra = { stripe_pk = "${VENICE_PK}" }\n',
        encoding="utf-8",
    )
    assert TargetRegistry(str(archivo)).get("v").extra["stripe_pk"] == "pk_live_x"
