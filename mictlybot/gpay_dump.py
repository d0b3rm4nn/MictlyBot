"""Volcado del DOM de la página de pago de Google, para calibrar selectores."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from .config import resolve_path


async def main(url: str, jar: str) -> None:
    from playwright.async_api import async_playwright

    cookies = []
    crudo = await asyncio.to_thread(Path(resolve_path(jar)).read_text, "utf-8", "ignore")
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
        ctx = await nav.new_context(
            locale="es-MX", viewport={"width": 1366, "height": 900}
        )
        await ctx.add_cookies(cookies)
        page = await ctx.new_page()
        # Google nunca queda en networkidle: hay sondeos permanentes.
        await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        await page.wait_for_timeout(6_000)
        print("URL:", page.url)
        print("TITULO:", await page.title())
        print("IFRAMES:", [f.url for f in page.frames if f != page.main_frame])
        for marco in page.frames:
            if marco == page.main_frame:
                continue
            try:
                suyos = await marco.eval_on_selector_all(
                    "input", "els => els.length"
                )
                print(f"  inputs en {marco.url[:60]}: {suyos}")
            except Exception as exc:
                print(f"  marco {marco.url[:60]}: {type(exc).__name__}")
        inputs = await page.eval_on_selector_all(
            "input",
            "els => els.map(e => ({name: e.name, id: e.id, type: e.type, "
            "ac: e.autocomplete, ph: e.placeholder}))",
        )
        print(f"INPUTS ({len(inputs)}):")
        for i in inputs:
            print("  ", i)
        botones = await page.eval_on_selector_all(
            "button, a[role=button]",
            "els => els.slice(0,40).map(e => (e.innerText||'').trim().slice(0,40))",
        )
        print("BOTONES:", [b for b in botones if b])
        texto = (await page.inner_text("body"))[:600]
        print("TEXTO:", texto.replace("\n", " | "))
        await nav.close()


if __name__ == "__main__":
    url = (
        sys.argv[1]
        if len(sys.argv) > 1
        else "https://pay.google.com/gp/w/u/0/home/paymentmethods"
    )
    jar = sys.argv[2] if len(sys.argv) > 2 else "cookies_gpay.txt"
    asyncio.run(main(url, jar))
