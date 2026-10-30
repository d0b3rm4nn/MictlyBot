import asyncio
from pathlib import Path

import pytest

from mictlybot.otp.locks import ProfileBusy, ProfileLocks
from mictlybot.otp.profiles import profile_for, prune


def test_profile_for_es_estable_y_de_16_hex(tmp_path: Path):
    uno = profile_for(tmp_path, "4571736012345678")
    otro = profile_for(tmp_path, "4571736012345678")
    assert uno == otro
    assert len(uno.name) == 16
    assert uno.parent == tmp_path
    assert profile_for(tmp_path, "4571736000000000") != uno


def test_prune_conserva_los_mas_usados(tmp_path: Path):
    for indice in range(5):
        (tmp_path / f"{indice:016x}").mkdir()
        (tmp_path / f"{indice:016x}").touch()
    # el 0 es el mas viejo, el 4 el mas nuevo
    for indice, ruta in enumerate(sorted(tmp_path.iterdir())):
        ruta.touch()
        ruta.chmod(0o755)
        import os

        os.utime(ruta, (1_000_000 + indice, 1_000_000 + indice))

    assert prune(tmp_path, keep=2) == 3
    quedan = sorted(p.name for p in tmp_path.iterdir())
    assert quedan == [f"{3:016x}", f"{4:016x}"]


def test_prune_ignora_directorios_ajenos(tmp_path: Path):
    (tmp_path / "no-es-un-perfil").mkdir()
    (tmp_path / f"{0:016x}").mkdir()
    assert prune(tmp_path, keep=1) == 0
    assert (tmp_path / "no-es-un-perfil").exists()


def test_prune_sin_directorio(tmp_path: Path):
    assert prune(tmp_path / "noexiste", keep=5) == 0


async def test_lock_serializa_y_no_filtra_entradas(tmp_path: Path):
    locks = ProfileLocks()
    perfil = profile_for(tmp_path, "4571736012345678")
    orden: list[str] = []

    async def tarea(nombre: str, espera: float) -> None:
        async with locks.hold(perfil):
            orden.append(f"in-{nombre}")
            await asyncio.sleep(espera)
            orden.append(f"out-{nombre}")

    await asyncio.gather(tarea("a", 0.05), tarea("b", 0.0))
    assert orden == ["in-a", "out-a", "in-b", "out-b"]
    assert locks._locks == {}
    assert locks._users == {}


async def test_lock_agotado_lanza_profile_busy(tmp_path: Path):
    locks = ProfileLocks()
    perfil = profile_for(tmp_path, "4571736012345678")

    async def retener() -> None:
        async with locks.hold(perfil):
            await asyncio.sleep(0.3)

    tarea = asyncio.create_task(retener())
    await asyncio.sleep(0.05)
    with pytest.raises(ProfileBusy):
        async with locks.hold(perfil, timeout=0.05):
            pass
    await tarea
