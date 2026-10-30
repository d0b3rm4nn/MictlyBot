"""Une check + challenge + solver. Lo que llama el handler."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..cardcheck import CardData, CheckResult, check_card
from ..targets import Target
from .detect import find_challenge
from .locks import ProfileBusy, ProfileLocks
from .models import OtpOutcome, OtpSource
from .profiles import profile_for, touch_profile
from .solver import solve


@dataclass(slots=True)
class OtpRun:
    check: CheckResult
    outcome: OtpOutcome | None = None


async def check_then_solve(
    card: CardData,
    *,
    target: Target,
    source_factory,
    proxy_pool,
    locks: ProfileLocks,
    bin_lookup=None,
    timeout: float = 30.0,
    otp_timeout: float = 120.0,
    profile_root: Path,
    user_agent: str,
    headless: bool = True,
    platform: str = "Linux",
    lock_timeout: float = 90.0,
) -> OtpRun:
    check = await check_card(
        card,
        target=target,
        bin_lookup=bin_lookup,
        proxy=proxy_pool,
        timeout=timeout,
    )
    challenge = find_challenge(200, check.raw) if check.raw else None
    if challenge is None:
        return OtpRun(check)

    source: OtpSource = source_factory()
    profile = profile_for(profile_root, card.number)
    try:
        async with locks.hold(profile, lock_timeout):
            touch_profile(profile)
            outcome = await solve(
                challenge,
                source=source,
                profile_dir=profile,
                proxy_url=proxy_pool.random() if proxy_pool else None,
                headless=headless,
                user_agent=user_agent,
                platform=platform,
                otp_timeout=otp_timeout,
            )
    except ProfileBusy:
        return OtpRun(
            check,
            OtpOutcome("error", "el perfil de este PAN está ocupado por otro /otp"),
        )
    return OtpRun(check, outcome)
