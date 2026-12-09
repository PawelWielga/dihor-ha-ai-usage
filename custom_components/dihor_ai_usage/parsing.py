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
