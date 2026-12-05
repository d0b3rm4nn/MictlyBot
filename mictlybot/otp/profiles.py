"""Perfiles persistentes de Chromium, uno por PAN, con poda."""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
from pathlib import Path

from ..useragents import random_ua

NAME_LEN = 16
_HEX = frozenset("0123456789abcdef")


def profile_for(root: Path, card_number: str) -> Path:
    # SHA256 y no SHA1: aqui solo dispersa el PAN para nombrar el directorio,
    # pero no hay razon para usar un algoritmo con colisiones conocidas.
    # Efecto: los perfiles creados antes quedan huerfanos y la poda los borra.
    digest = hashlib.sha256(card_number.encode()).hexdigest()[:NAME_LEN]
    return root / digest


def user_agent_for(profile: Path) -> str:
    """UA estable por perfil: cambiarlo entre corridas delata el perfil."""
    marker = profile / ".ua"
    with contextlib.suppress(OSError):
        existing = marker.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    agent = random_ua()
    with contextlib.suppress(OSError):
        marker.write_text(agent, encoding="utf-8")
    return agent


def touch_profile(path: Path) -> None:
    """Marca el perfil como usado para que la poda lo respete."""
    with contextlib.suppress(OSError):
        os.utime(path, None)


def _is_profile(path: Path) -> bool:
    return (
        path.is_dir()
        and len(path.name) == NAME_LEN
        and set(path.name) <= _HEX
    )


def prune(root: Path, keep: int = 50) -> int:
    """Borra los perfiles menos usados y devuelve cuántos se fueron."""
    if keep <= 0 or not root.is_dir():
        return 0
    try:
        profiles = sorted(
            (p for p in root.iterdir() if _is_profile(p)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return 0
    removed = 0
    for stale in profiles[keep:]:
        shutil.rmtree(stale, ignore_errors=True)
        removed += 1
    return removed
