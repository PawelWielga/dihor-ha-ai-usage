"""Parser tests; run with `python -m pytest tests` or `python tests/test_parsing.py`."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "parsing", Path(__file__).parent.parent / "custom_components" / "dihor_ai_usage" / "parsing.py"
)
parsing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(parsing)


def test_claude_flat_payload():
    raw = {
        "five_hour": {"utilization": 37.0, "resets_at": "2026-12-09T15:00:00.000000+00:00"},
        "seven_day": {"utilization": 61.5, "resets_at": "2026-12-12T09:00:00Z"},
        "seven_day_opus": None,
        "seven_day_sonnet": {"utilization": 3.0, "resets_at": "2026-12-12T09:00:00Z"},
        "extra_usage": {"is_enabled": False},
    }
    w = parsing.parse_claude_usage(raw)
    assert set(w) == {"session", "weekly_all", "weekly_sonnet"}
    assert w["session"] == {
        "label": "5h", "kind": "session", "percent": 37.0,
        "resets_at": "2026-12-09T15:00:00+00:00", "window_minutes": 300,
    }
    assert w["weekly_all"]["label"] == "Weekly"
    assert w["weekly_sonnet"]["label"] == "Weekly Sonnet"


def test_claude_limits_array_wins_and_extra_spend():
    raw = {
        "five_hour": {"utilization": 1.0, "resets_at": None},
        "limits": [
            {"kind": "session", "percent": 12, "resets_at": "2026-12-09T15:00:00Z", "scope": {}},
            {"kind": "weekly_all", "percent": 40, "resets_at": "2026-12-12T09:00:00Z"},
            {"kind": "weekly_scoped", "percent": 80, "resets_at": "2026-12-12T09:00:00Z",
             "scope": {"model": {"display_name": "Opus"}}},
        ],
        "spend": {"enabled": True, "percent": 25},
    }
    w = parsing.parse_claude_usage(raw)
    assert set(w) == {"session", "weekly_all", "weekly_scoped_opus", "extra_usage"}
    assert w["session"]["percent"] == 12.0
    assert w["weekly_scoped_opus"]["label"] == "Weekly Opus"
    assert w["extra_usage"]["kind"] == "monthly"


def test_codex_payload():
    raw = {
        "plan_type": "plus",
        "rate_limit": {
            "allowed": True,
            "primary_window": {"used_percent": 39, "limit_window_seconds": 18000, "reset_at": 1765300000},
            "secondary_window": {"used_percent": 15, "limit_window_seconds": 604800, "reset_after_seconds": 3600},
        },
        "code_review_rate_limit": {
            "primary_window": {"used_percent": 9, "limit_window_seconds": 604800, "reset_at": 1765900000},
            "secondary_window": None,
        },
    }
    w = parsing.parse_codex_usage(raw, now=1765000000)
    assert set(w) == {"primary", "secondary", "code_review_primary"}
    assert w["primary"]["label"] == "5h" and w["primary"]["kind"] == "session"
    assert w["primary"]["resets_at"].startswith("2025-12-09T")
    assert w["secondary"]["label"] == "Weekly" and w["secondary"]["kind"] == "weekly"
    assert w["secondary"]["resets_at"] == parsing.to_iso(1765003600)
    assert w["code_review_primary"]["label"] == "Code review Weekly"


def test_codex_missing_windows():
    assert parsing.parse_codex_usage({"rate_limit": None}) == {}


def test_claude_extra_usage_both_schemas():
    old = {"extra_usage": {"is_enabled": True, "utilization": 24.8, "used_credits": 1240, "monthly_limit": 5000, "decimal_places": 2}}
    assert parsing.parse_claude_extra_usage(old) == {
        "enabled": True, "percent": 24.8, "used": 12.4, "limit": 50.0, "currency": "USD",
    }
    new = {"spend": {"enabled": True, "percent": 10,
                     "used": {"amount_minor": 500, "currency": "EUR", "exponent": 2}, "limit": None}}
    assert parsing.parse_claude_extra_usage(new) == {
        "enabled": True, "percent": 10.0, "used": 5.0, "limit": None, "currency": "EUR",
    }
    assert parsing.parse_claude_extra_usage({"extra_usage": {"is_enabled": False}})["enabled"] is False
    assert parsing.parse_claude_extra_usage({}) is None


def test_claude_profile_tier():
    p = parsing.parse_claude_profile({
        "account": {"uuid": "u1", "email": "a@b.c", "has_claude_max": True},
        "organization": {"rate_limit_tier": "default_claude_max_20x", "organization_type": "claude_max"},
    })
    assert p["plan"] == "Max 20x" and p["tier"] == "default_claude_max_20x" and p["account_id"] == "u1"
    assert parsing.parse_claude_profile({"account": {"has_claude_pro": True}})["plan"] == "Pro"
    assert parsing.parse_claude_profile({})["plan"] is None


def test_claude_limit_reached():
    windows = parsing.parse_claude_usage({
        "five_hour": {"utilization": 100, "resets_at": None},
        "seven_day": {"utilization": 40, "resets_at": None},
    })
    assert parsing.claude_limit_reached(windows) == {"limit_reached": True, "reached_type": "5h", "allowed": False}
    windows["session"]["percent"] = 99.0
    assert parsing.claude_limit_reached(windows)["limit_reached"] is False


def test_codex_status():
    s = parsing.parse_codex_status({
        "plan_type": "plus",
        "rate_limit": {"allowed": False, "limit_reached": True},
        "credits": {"has_credits": True, "unlimited": False, "balance": "12.5"},
        "rate_limit_reset_credits": {"available_count": 2},
    })
    assert s["limit_reached"] is True and s["allowed"] is False and s["plan"] == "plus"
    assert s["credits_present"] and s["credits_balance"] == 12.5 and s["credits_unlimited"] is False
    assert s["reset_credits"] == 2
    ok = parsing.parse_codex_status({"rate_limit": {"allowed": True, "limit_reached": False}})
    assert ok["limit_reached"] is False and ok["allowed"] is True
    assert ok["credits_present"] is False and ok["credits_balance"] is None and ok["reset_credits"] is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
