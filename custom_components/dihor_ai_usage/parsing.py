"""Pure parsers that turn provider payloads into normalized usage windows.

No Home Assistant imports here, so the module can be unit-tested standalone.

A normalized window looks like::

    {
        "label": "5h",            # short human label
        "kind": "session",        # session | weekly | monthly | other
        "percent": 42.0,          # 0-100, percent USED
        "resets_at": "2026-12-09T15:00:00+00:00" | None,
        "window_minutes": 300 | None,
    }
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

SESSION_MAX_MINUTES = 6 * 60
WEEKLY_MIN_MINUTES = 6 * 24 * 60


def parse_claude_usage(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Normalize the Claude ``/api/oauth/usage`` payload."""
    windows = _parse_claude_limits(raw.get("limits"))
    if not windows:
        windows = _parse_claude_flat(raw)

    extra = _parse_claude_extra(raw)
    if extra:
        windows["extra_usage"] = extra
    return windows


def _parse_claude_limits(limits: Any) -> dict[str, dict[str, Any]]:
    """Newer payloads expose live meters in a ``limits[]`` array."""
    parsed: dict[str, dict[str, Any]] = {}
    if not isinstance(limits, list):
        return parsed

    for entry in limits:
        if not isinstance(entry, dict) or not entry.get("kind"):
            continue
        kind_raw = str(entry["kind"])
        scope = entry.get("scope") if isinstance(entry.get("scope"), dict) else {}
        model_info = scope.get("model") if isinstance(scope.get("model"), dict) else {}
        model = model_info.get("display_name")
        surface = scope.get("surface")

        if kind_raw == "session":
            kind, label = "session", "5h"
        elif kind_raw == "weekly_all":
            kind, label = "weekly", "Weekly"
        elif kind_raw.startswith("weekly"):
            kind, label = "weekly", "Weekly"
        else:
            kind, label = "other", kind_raw.replace("_", " ").title()

        key_parts = [kind_raw]
        if model:
            key_parts.append(slug(str(model)))
            label = f"{label} {model}"
        if surface:
            key_parts.append(slug(str(surface)))
            label = f"{label} ({surface})"

        key = "_".join(key_parts)
        if key in parsed:
            continue
        parsed[key] = _window(
            label=label,
            kind=kind,
            percent=entry.get("percent", entry.get("utilization")),
            resets_at=entry.get("resets_at"),
            window_minutes=300 if kind == "session" else 7 * 24 * 60 if kind == "weekly" else None,
        )
    return parsed


def _parse_claude_flat(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Older payloads: five_hour / seven_day / seven_day_<model> objects."""
    parsed: dict[str, dict[str, Any]] = {}
    for key, value in raw.items():
        if not isinstance(value, dict) or value.get("utilization") is None:
            continue
        if key == "five_hour":
            parsed["session"] = _window("5h", "session", value.get("utilization"), value.get("resets_at"), 300)
        elif key == "seven_day":
            parsed["weekly_all"] = _window("Weekly", "weekly", value.get("utilization"), value.get("resets_at"), 10080)
        elif key.startswith("seven_day_"):
            suffix = key[len("seven_day_"):]
            if suffix == "oauth_apps":
                label = "Weekly OAuth apps"
            else:
                label = f"Weekly {suffix.replace('_', ' ').title()}"
            parsed[f"weekly_{slug(suffix)}"] = _window(
                label, "weekly", value.get("utilization"), value.get("resets_at"), 10080
            )
    return parsed


def _parse_claude_extra(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Monthly extra usage (old ``extra_usage`` or newer ``spend`` schema)."""
    extra = raw.get("extra_usage")
    if isinstance(extra, dict) and extra.get("is_enabled") and extra.get("utilization") is not None:
        return _window("Extra usage", "monthly", extra.get("utilization"), None, None)
    spend = raw.get("spend")
    if isinstance(spend, dict) and spend.get("enabled") and spend.get("percent") is not None:
        return _window("Extra usage", "monthly", spend.get("percent"), None, None)
    return None


def parse_codex_usage(raw: dict[str, Any], now: float | None = None) -> dict[str, dict[str, Any]]:
    """Normalize the ChatGPT ``/backend-api/wham/usage`` payload."""
    now = time.time() if now is None else now
    parsed: dict[str, dict[str, Any]] = {}

    _add_codex_rate_limit(parsed, raw.get("rate_limit") or raw.get("rateLimit"), "", "", now)
    _add_codex_rate_limit(
        parsed,
        raw.get("code_review_rate_limit") or raw.get("codeReviewRateLimit"),
        "code_review_",
        "Code review ",
        now,
    )

    additional = raw.get("additional_rate_limits") or raw.get("additionalRateLimits")
    if isinstance(additional, list):
        for item in additional:
            if not isinstance(item, dict):
                continue
            name = item.get("limit_name") or item.get("limitName") or item.get("metered_feature")
            if not isinstance(name, str) or not name:
                continue
            _add_codex_rate_limit(
                parsed,
                item.get("rate_limit") or item.get("rateLimit"),
                f"{slug(name)}_",
                f"{name} ",
                now,
            )
    return parsed


def _add_codex_rate_limit(
    parsed: dict[str, dict[str, Any]],
    rate: Any,
    key_prefix: str,
    label_prefix: str,
    now: float,
) -> None:
    if not isinstance(rate, dict):
        return
    for slot in ("primary", "secondary"):
        window = rate.get(f"{slot}_window") or rate.get(slot)
        if not isinstance(window, dict):
            continue
        percent = window.get("used_percent", window.get("usedPercent"))
        if percent is None:
            continue

        minutes = _codex_window_minutes(window)
        kind = window_kind(minutes) if minutes else ("session" if slot == "primary" else "weekly")
        reset = window.get("reset_at", window.get("resetsAt", window.get("resetAt")))
        if reset is None:
            after = window.get("reset_after_seconds", window.get("resetAfterSeconds"))
            if isinstance(after, (int, float)):
                reset = now + after

        parsed[f"{key_prefix}{slot}"] = _window(
            label=f"{label_prefix}{window_label(minutes, kind)}".strip(),
            kind=kind,
            percent=percent,
            resets_at=reset,
            window_minutes=minutes,
        )


def _codex_window_minutes(window: dict[str, Any]) -> int | None:
    seconds = window.get("limit_window_seconds", window.get("limitWindowSeconds"))
    if isinstance(seconds, (int, float)) and seconds > 0:
        return int(seconds // 60)
    minutes = window.get("window_minutes", window.get("windowDurationMins"))
    if isinstance(minutes, (int, float)) and minutes > 0:
        return int(minutes)
    return None


def window_kind(minutes: int) -> str:
    if minutes <= SESSION_MAX_MINUTES:
        return "session"
    if minutes >= WEEKLY_MIN_MINUTES:
        return "weekly"
    return "other"


def window_label(minutes: int | None, kind: str) -> str:
    if kind == "weekly":
        return "Weekly"
    if minutes:
        if minutes % 1440 == 0:
            return f"{minutes // 1440}d"
        if minutes % 60 == 0:
            return f"{minutes // 60}h"
        return f"{minutes}m"
    return "5h" if kind == "session" else "Limit"


def _window(
    label: str,
    kind: str,
    percent: Any,
    resets_at: Any,
    window_minutes: int | None,
) -> dict[str, Any]:
    return {
        "label": label,
        "kind": kind,
        "percent": to_percent(percent),
        "resets_at": to_iso(resets_at),
        "window_minutes": window_minutes,
    }


def to_percent(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(max(0.0, min(number, 100.0)), 1)


def to_iso(value: Any) -> str | None:
    """Accept ISO strings or unix seconds; return ISO-8601 UTC or None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    return None


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "x"


# --------------------------------------------------------------------------- extras


def parse_claude_extra_usage(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Monthly extra usage as money: {enabled, percent, used, limit, currency}.

    Old schema: ``extra_usage`` with credits in minor units (``decimal_places``).
    New schema (mid-2026): ``spend`` with money objects ``{amount_minor, currency, exponent}``.
    Returns None when the payload carries neither.
    """
    extra = raw.get("extra_usage")
    spend = raw.get("spend")

    if isinstance(extra, dict) and extra.get("is_enabled"):
        divisor = 10 ** _int(extra.get("decimal_places"), 2)
        return {
            "enabled": True,
            "percent": to_percent(extra.get("utilization")),
            "used": _money(extra.get("used_credits"), divisor),
            "limit": _money(extra.get("monthly_limit"), divisor),
            "currency": extra.get("currency") if isinstance(extra.get("currency"), str) else "USD",
        }
    if isinstance(spend, dict) and spend.get("enabled"):
        used = spend.get("used") if isinstance(spend.get("used"), dict) else {}
        limit = spend.get("limit") if isinstance(spend.get("limit"), dict) else {}
        currency = used.get("currency") or limit.get("currency") or "USD"
        return {
            "enabled": True,
            "percent": to_percent(spend.get("percent")),
            "used": _money(used.get("amount_minor"), 10 ** _int(used.get("exponent"), 2)),
            "limit": _money(limit.get("amount_minor"), 10 ** _int(limit.get("exponent"), 2)),
            "currency": currency if isinstance(currency, str) else "USD",
        }
    if extra is not None or spend is not None:
        return {"enabled": False, "percent": None, "used": None, "limit": None, "currency": None}
    return None


def parse_claude_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Account id, email and plan (incl. Max 5x / 20x tier) from ``/api/oauth/profile``."""
    account = profile.get("account") if isinstance(profile.get("account"), dict) else {}
    org = profile.get("organization") if isinstance(profile.get("organization"), dict) else {}
    tier = org.get("rate_limit_tier") if isinstance(org.get("rate_limit_tier"), str) else None
    org_type = org.get("organization_type") if isinstance(org.get("organization_type"), str) else None

    plan = None
    tier_l = (tier or "").lower()
    if "max_20x" in tier_l:
        plan = "Max 20x"
    elif "max_5x" in tier_l:
        plan = "Max 5x"
    elif account.get("has_claude_max") or "max" in tier_l or org_type == "claude_max":
        plan = "Max"
    elif account.get("has_claude_pro") or "pro" in tier_l or org_type == "claude_pro":
        plan = "Pro"
    elif org_type in ("claude_team", "claude_enterprise"):
        plan = org_type.split("_", 1)[1].title()

    return {
        "account_id": account.get("uuid") or account.get("id") or account.get("email"),
        "email": account.get("email"),
        "plan": plan,
        "tier": tier,
        "organization_type": org_type,
    }


def claude_limit_reached(windows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Claude has no explicit flag; a 5h/weekly window at 100% means blocked."""
    blocking = [
        w["label"]
        for w in windows.values()
        if w.get("kind") in ("session", "weekly") and (w.get("percent") or 0) >= 100
    ]
    return {"limit_reached": bool(blocking), "reached_type": ", ".join(blocking) or None, "allowed": not blocking}


def parse_codex_status(raw: dict[str, Any]) -> dict[str, Any]:
    """Limit flag, plan, credits and reset credits from ``/backend-api/wham/usage``."""
    rate = raw.get("rate_limit") or raw.get("rateLimit")
    rate = rate if isinstance(rate, dict) else {}
    allowed = rate.get("allowed")
    reached = rate.get("limit_reached")
    reached_type = rate.get("rateLimitReachedType") or rate.get("rate_limit_reached_type")
    if isinstance(reached, str):
        reached_type, reached = reached_type or reached, True
    limit_reached = bool(reached) or allowed is False or bool(reached_type)

    credits = raw.get("credits") if isinstance(raw.get("credits"), dict) else {}
    balance = credits.get("balance")
    try:
        balance = float(balance) if balance is not None else None
    except (TypeError, ValueError):
        balance = None

    reset_raw = raw.get("rate_limit_reset_credits") or raw.get("rateLimitResetCredits")
    reset_credits = None
    if isinstance(reset_raw, dict):
        for key in ("available_count", "availableCount", "applicable_available_count", "applicableAvailableCount"):
            if key in reset_raw:
                reset_credits = _int(reset_raw.get(key), None)
                break

    plan = raw.get("plan_type") or rate.get("plan_type") or rate.get("planType")
    return {
        "limit_reached": limit_reached,
        "reached_type": reached_type if isinstance(reached_type, str) else None,
        "allowed": allowed if isinstance(allowed, bool) else not limit_reached,
        "plan": plan if isinstance(plan, str) else None,
        "credits_present": bool(credits),
        "credits_balance": balance,
        "credits_unlimited": credits.get("unlimited") if isinstance(credits.get("unlimited"), bool) else None,
        "has_credits": credits.get("has_credits") if isinstance(credits.get("has_credits"), bool) else None,
        "reset_credits": reset_credits,
    }


def _int(value: Any, default: Any) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _money(value: Any, divisor: int) -> float | None:
    try:
        return round(float(value) / divisor, 2)
    except (TypeError, ValueError):
        return None
