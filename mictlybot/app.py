"""Arranque de la aplicación."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from telegram.error import NetworkError, TimedOut
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .bincheck import BinCheckClient
from .binlist import BinListClient
from .binsource import BinSourceChain
from .cache import TTLCache
from .commands import register_commands
from .config import load_config
from .gates import registry as gates
from .handlers import (
    bin_checker,
    check_cmd,
    gate_cmd,
    gen_cmd,
    help_cmd,
    luhn_checker,
    otp_cmd,
    otp_code_catcher,
    start,
    target_cmd,
)
from .otp.locks import ProfileLocks
from .otp.profiles import prune as prune_profiles
from .proxy import ProxyPool
from .ratelimit import RateLimiter
from .sqlite_cache import SQLiteCache
from .targets import TargetRegistry


def build_application() -> Application:
    config = load_config()
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO,
    )
    # httpx registra la URL completa de cada request, incluida la del token
    # de Telegram (/bot<TOKEN>/getUpdates). Silenciamos su logger.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cache = SQLiteCache(config.cache_db_path, config.cache_ttl_seconds)
    pool = ProxyPool(config.proxy_file, config.use_proxy)
    # BinCheck primero por su cuota; binlist de respaldo si falta clave o se
    # agota el plan. La caché SQLite es compartida, así que un acierto de
    # binlist también queda servido.
    bin_client = BinSourceChain(
        [
            BinCheckClient(
                cache=cache,
                user_agent=config.user_agent,
                proxy_provider=pool.random,
            ),
            BinListClient(
                cache=TTLCache(config.cache_ttl_seconds),
                user_agent=config.user_agent,
                proxy_provider=pool.random,
            ),
        ]
    )

    # Con concurrencia, un /otp esperando OTP deja de bloquear /bin y /check.
    app = Application.builder().token(config.token).concurrent_updates(16).build()
    app.bot_data["bin_client"] = bin_client
    app.bot_data["rate_limiter"] = RateLimiter(config.rate_limit_per_minute)
    app.bot_data["check_limiter"] = RateLimiter(config.check_rate_limit_per_minute)
    app.bot_data["targets"] = TargetRegistry.from_config(config)
    app.bot_data["proxy_pool"] = pool
    app.bot_data["http_timeout"] = config.http_timeout
    app.bot_data["footer"] = config.footer
    app.bot_data["otp_mode"] = config.otp_mode
    app.bot_data["otp_timeout"] = config.otp_timeout_seconds
    app.bot_data["otp_profile_dir"] = config.otp_profile_dir
    app.bot_data["otp_user_agent"] = config.otp_user_agent
    app.bot_data["otp_headless"] = config.otp_headless
    app.bot_data["otp_platform"] = config.otp_platform
    app.bot_data["fivesim_token"] = config.fivesim_token
    app.bot_data["otp_locks"] = ProfileLocks()
    app.bot_data["otp_profiles_keep"] = config.otp_profiles_keep
    app.bot_data["otp_waiters"] = {}

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("bin", bin_checker))
    app.add_handler(CommandHandler("gen", gen_cmd))
    app.add_handler(CommandHandler("luhn", luhn_checker))
    app.add_handler(CommandHandler("check", check_cmd))
    for gate in gates.GATE_COMMANDS:
        app.add_handler(CommandHandler(gate.command, check_cmd))
    app.add_handler(CommandHandler("target", target_cmd))
    app.add_handler(CommandHandler("gate", gate_cmd))
    app.add_handler(CommandHandler("otp", otp_cmd))
    app.add_handler(MessageHandler(filters.Regex(r"^\.bin\s+"), bin_checker))
    app.add_handler(MessageHandler(filters.Regex(r"^\.gen\s+"), gen_cmd))
    app.add_handler(MessageHandler(filters.Regex(r"^\.luhn\s+"), luhn_checker))
    app.add_handler(MessageHandler(filters.Regex(r"^\.check\s+"), check_cmd))
    for gate in gates.GATE_COMMANDS:
        patron = rf"^\.{gate.command}\+?\s+"
        app.add_handler(MessageHandler(filters.Regex(patron), check_cmd))
    app.add_handler(MessageHandler(filters.Regex(r"^\.otp\s+"), otp_cmd))
    app.add_handler(MessageHandler(filters.Regex(r"^\.gate$"), gate_cmd))
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.Regex(r"^\d{4,8}$"),
            otp_code_catcher,
        )
    )

    async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        err = context.error
        if isinstance(err, (NetworkError, TimedOut)):
            logging.getLogger("mictlybot").warning("Red: %s", err)
            return
        logging.getLogger("mictlybot").exception("Error en handler", exc_info=err)

    app.add_error_handler(on_error)

    async def post_shutdown(_: Application) -> None:
        await bin_client.aclose()
        cache.close()

    async def on_startup(application: Application) -> None:
        await register_commands(application)
        podados = await asyncio.to_thread(
            prune_profiles,
            Path(application.bot_data["otp_profile_dir"]),
            application.bot_data["otp_profiles_keep"],
        )
        if podados:
            logging.getLogger("mictlybot").info("Perfiles 3DS podados: %d", podados)

    app.post_init = on_startup
    app.post_shutdown = post_shutdown

    return app


def run() -> None:
    app = build_application()
    logging.info(
        "Bot iniciado: BinCheck + caché persistente + checker (%d proxies)",
        app.bot_data["proxy_pool"].count(),
    )
    app.run_polling()
