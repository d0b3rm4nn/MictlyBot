"""Resuelve el challenge en un Chromium real con perfil persistente."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

from .models import Challenge, OtpOutcome, OtpSource
from .parsers import find_otp_input, submit
from .profiles import user_agent_for

DONE_TEXT = (
    "authentication complete",
    "authentication completed",
    "autenticación correcta",
    "autenticación completada",
    "authentication successful",
    "verified successfully",
    "verificación correcta",
    "operación exitosa",
    "completado",
    "success",
    "gracias",
)
FAIL_TEXT = (
    "código incorrecto",
    "codigo incorrecto",
    "incorrect code",
    "invalid code",
    "code is incorrect",
    "code is invalid",
    "incorrecto",
    "inválido",
    "invalid",
    "expirado",
    "expired",
)

# Texto de hojas visibles: ignora nodos ocultos, que es donde los ACS
# esconden los mensajes de éxito y error de los otros pasos.
_VISIBLE_TEXT_JS = """
() => {
  const out = [];
  for (const el of document.querySelectorAll("body *")) {
    if (el.children.length) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    const style = getComputedStyle(el);
    if (style.visibility === "hidden" || style.display === "none") continue;
    if (style.opacity === "0") continue;
    const text = (el.textContent || "").trim();
    if (text) out.push(text);
  }
  return out.join(" ").toLowerCase();
}
"""


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _norm(url: str) -> str:
    return url.split("#", 1)[0].rstrip("/")


def _left_acs(url: str, return_url: str, acs_host: str) -> bool:
    """¿La navegación ya salió del ACS?

    Solo cuenta el return_url del challenge (o cualquier host distinto al del
    ACS). El acs_url de un challenge redirect vive en el dominio del emisor,
    así que una lista negra de hosts de Stripe nunca acierta.
    """
    if return_url:
        if url.startswith(_norm(return_url)):
            return True
        if _host(url) == _host(return_url):
            return True
    host = _host(url)
    return bool(host) and host != acs_host and "3d_secure" not in url


async def _visible_text(page) -> str:
    try:
        return (await page.evaluate(_VISIBLE_TEXT_JS) or "").strip()
    except Exception:
        return ""


async def _wait_verdict(
    page,
    deadline: float,
    *,
    baseline: str,
    return_url: str,
    acs_host: str,
    grace: float = 2.5,
) -> OtpOutcome:
    started = time.monotonic()
    while time.monotonic() < deadline:
        url = page.url
        if _left_acs(url, return_url, acs_host):
            return OtpOutcome("authenticated", "salí del ACS", url)

        text = await _visible_text(page)
        settled = time.monotonic() - started >= grace
        if text and (text != baseline or settled):
            if any(marker in text for marker in FAIL_TEXT):
                return OtpOutcome("failed", "el ACS rechazó el código", url)
            if any(marker in text for marker in DONE_TEXT):
                return OtpOutcome("authenticated", "el ACS confirmó", url)
        await asyncio.sleep(0.5)
    return OtpOutcome("timeout", "sin veredicto del ACS", page.url)


async def solve(
    challenge: Challenge,
    *,
    source: OtpSource,
    profile_dir: Path,
    proxy_url: str | None,
    headless: bool = True,
    user_agent: str = "",
    platform: str = "Linux",
    locale: str = "es-MX",
    timezone_id: str = "America/Mexico_City",
    form_timeout: float = 25.0,
    otp_timeout: float = 120.0,
    verdict_timeout: float = 60.0,
    attempts: int = 2,
) -> OtpOutcome:
    from playwright.async_api import async_playwright

    await asyncio.to_thread(profile_dir.mkdir, parents=True, exist_ok=True)
    acs_host = challenge.acs_host
    if not user_agent:
        user_agent = await asyncio.to_thread(user_agent_for, profile_dir)

    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            user_agent=user_agent,
            locale=locale,
            timezone_id=timezone_id,
            viewport={"width": 1366, "height": 768},
            proxy={"server": proxy_url} if proxy_url else None,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        try:
            await context.add_init_script(
                "Object.defineProperty(navigator, 'platform', {get: () => "
                + json.dumps(platform)
                + "});"
            )
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(
                challenge.acs_url, wait_until="domcontentloaded", timeout=45_000
            )

            for attempt in range(attempts):
                frame, locator = await find_otp_input(page, form_timeout)
                if frame is None:
                    if attempt == 0:  # sin formulario: frictionless o ya resuelto
                        baseline = await _visible_text(page)
                        return await _wait_verdict(
                            page,
                            time.monotonic() + min(verdict_timeout, 20),
                            baseline=baseline,
                            return_url=challenge.return_url,
                            acs_host=acs_host,
                        )
                    return OtpOutcome("no_form", "no encontré input de OTP", page.url)

                code = await source.next_code(otp_timeout)
                if code is None:
                    return OtpOutcome("timeout", "sin OTP en el plazo", page.url)

                baseline = await _visible_text(page)
                await locator.fill(code)
                await submit(frame, locator)
                verdict = await _wait_verdict(
                    page,
                    time.monotonic() + verdict_timeout,
                    baseline=baseline,
                    return_url=challenge.return_url,
                    acs_host=acs_host,
                )
                if verdict.ok:
                    return verdict
                if verdict.kind != "failed":
                    # timeout del veredicto: reintentar a ciegas gasta otro OTP
                    return verdict
            return OtpOutcome("failed", "se agotaron los intentos", page.url)
        finally:
            with suppress(Exception):
                await context.close()
