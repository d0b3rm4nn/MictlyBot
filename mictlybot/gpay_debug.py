"""Depuración puntual: por qué `_marco_alta` no encuentra el frame."""

from __future__ import annotations

import asyncio
import sys

from .gates import gpay


async def main(jar: str) -> None:
    from pathlib import Path

    from playwright.async_api import async_playwright

    from .config import resolve_path

    crudo = await asyncio.to_thread(Path(resolve_path(jar)).read_text)
    cookies = []
    for linea in crudo.splitlines():
        if not linea or linea.startswith("#"):
            continue
        p = linea.split("\t")
        if len(p) < 7 or not p[5]:
            continue
        cookies.append(
            {
                "name": p[5],
                "value": p[6],
                "domain": p[0],
                "path": p[2] or "/",
                "secure": p[3].upper() == "TRUE",
                "httpOnly": False,
                "expires": int(p[4]) if p[4].isdigit() else -1,
            }
        )

    async with async_playwright() as pw:
        nav = await pw.chromium.launch(headless=True)
        ctx = await nav.new_context(locale="es-MX")
        await ctx.add_cookies(cookies)
        page = await ctx.new_page()
        await page.goto(gpay.URL_WALLET, wait_until="domcontentloaded", timeout=45_000)
        await page.wait_for_timeout(6_000)

        print("frames:", len(page.frames))
        for i, m in enumerate(page.frames):
            print(f"  [{i}] {m.url[:80]!r} == main: {m == page.main_frame}")
            if m == page.main_frame:
                continue
            for sel in (gpay.SEL_NUMERO, "input"):
                try:
                    n = await m.locator(sel).count()
                    print(f"       locator({sel[:28]!r}).count() = {n}")
                except Exception as exc:
                    print(f"       locator({sel[:28]!r}) -> {type(exc).__name__}")

        print("--- _marco_alta ---")
        marco = await gpay._marco_alta(page, 10)
        print("resultado:", "None" if marco is None else marco.url[:70])
        await nav.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "cookies_gpay.txt"))
