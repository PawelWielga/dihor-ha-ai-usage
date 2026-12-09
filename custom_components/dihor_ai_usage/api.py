"""HTTP helpers for the Claude and Codex (ChatGPT) usage endpoints."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp

from .const import (
    CLAUDE_AUTHORIZE_URL,
    CLAUDE_BETA_HEADER,
    CLAUDE_CLIENT_ID,
    CLAUDE_PROFILE_URL,
    CLAUDE_REDIRECT_URI,
    CLAUDE_SCOPES,
    CLAUDE_TOKEN_URL,
    CLAUDE_USAGE_URL,
    CODEX_AUTH_BASE_URL,
    CODEX_CLIENT_ID,
    CODEX_USAGE_URL,
    HTTP_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=HTTP_TIMEOUT)


class AuthError(Exception):
    """Credentials are invalid or expired and cannot be refreshed."""


class ApiError(Exception):
    """Temporary API / network failure."""


class PendingError(Exception):
    """Device authorization is not finished yet."""


def generate_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def _json(resp: aiohttp.ClientResponse) -> dict[str, Any]:
    try:
        data = await resp.json(content_type=None)
    except (aiohttp.ContentTypeError, json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _token_result(data: dict[str, Any], previous_refresh: str | None = None) -> dict[str, Any]:
    access = data.get("access_token")
    if not isinstance(access, str) or not access:
        raise AuthError("Token response missing access_token")
    refresh = data.get("refresh_token") or previous_refresh or ""
    expires_in = data.get("expires_in")
    return {
        "access_token": access,
        "refresh_token": refresh,
        "id_token": data.get("id_token") if isinstance(data.get("id_token"), str) else "",
        "expires_at": time.time() + (float(expires_in) if isinstance(expires_in, (int, float)) else 3600),
    }


# --------------------------------------------------------------------------- Claude


def claude_authorize_url(challenge: str, state: str) -> str:
    params = {
        "code": "true",
        "client_id": CLAUDE_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": CLAUDE_REDIRECT_URI,
        "scope": CLAUDE_SCOPES,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    return f"{CLAUDE_AUTHORIZE_URL}?{urlencode(params)}"


async def claude_exchange_code(
    session: aiohttp.ClientSession, pasted: str, verifier: str, expected_state: str
) -> dict[str, Any]:
    """Exchange the ``code#state`` string shown after authorizing."""
    code, _, state = pasted.strip().partition("#")
    if state and state != expected_state:
        raise AuthError("OAuth state mismatch")
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "state": state or expected_state,
        "client_id": CLAUDE_CLIENT_ID,
        "redirect_uri": CLAUDE_REDIRECT_URI,
        "code_verifier": verifier,
    }
    try:
        async with session.post(CLAUDE_TOKEN_URL, json=payload, timeout=_TIMEOUT) as resp:
            data = await _json(resp)
            if resp.status >= 400:
                raise AuthError(f"Claude code exchange failed ({resp.status})")
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err
    return _token_result(data)


async def claude_refresh(session: aiohttp.ClientSession, refresh_token: str) -> dict[str, Any]:
    payload = {"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": CLAUDE_CLIENT_ID}
    try:
        async with session.post(CLAUDE_TOKEN_URL, json=payload, timeout=_TIMEOUT) as resp:
            data = await _json(resp)
            if resp.status in (400, 401, 403):
                raise AuthError(f"Claude token refresh rejected ({resp.status})")
            if resp.status >= 400:
                raise ApiError(f"Claude token refresh failed ({resp.status})")
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err
    return _token_result(data, refresh_token)


def _claude_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}", "anthropic-beta": CLAUDE_BETA_HEADER}


async def claude_profile(session: aiohttp.ClientSession, access_token: str) -> dict[str, Any]:
    """Return {account_id, email, plan}; best effort."""
    try:
        async with session.get(CLAUDE_PROFILE_URL, headers=_claude_headers(access_token), timeout=_TIMEOUT) as resp:
            if resp.status >= 400:
                return {}
            data = await _json(resp)
    except aiohttp.ClientError:
        return {}
    account = data.get("account") if isinstance(data.get("account"), dict) else {}
    plan = "Max" if account.get("has_claude_max") else "Pro" if account.get("has_claude_pro") else None
    return {
        "account_id": account.get("uuid") or account.get("id") or account.get("email"),
        "email": account.get("email"),
        "plan": plan,
    }


async def claude_usage(session: aiohttp.ClientSession, access_token: str) -> dict[str, Any]:
    try:
        async with session.get(CLAUDE_USAGE_URL, headers=_claude_headers(access_token), timeout=_TIMEOUT) as resp:
            if resp.status in (401, 403):
                raise AuthError(f"Claude usage unauthorized ({resp.status})")
            if resp.status >= 400:
                raise ApiError(f"Claude usage failed ({resp.status})")
            return await _json(resp)
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err


# --------------------------------------------------------------------------- Codex


async def codex_request_device_code(session: aiohttp.ClientSession) -> dict[str, Any]:
    url = f"{CODEX_AUTH_BASE_URL}/api/accounts/deviceauth/usercode"
    try:
        async with session.post(url, json={"client_id": CODEX_CLIENT_ID}, timeout=_TIMEOUT) as resp:
            data = await _json(resp)
            if resp.status >= 400:
                raise ApiError(f"Device code request failed ({resp.status})")
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err
    user_code = data.get("user_code") or data.get("usercode")
    device_auth_id = data.get("device_auth_id")
    if not isinstance(user_code, str) or not isinstance(device_auth_id, str):
        raise ApiError("Device code response missing fields")
    return {"user_code": user_code, "device_auth_id": device_auth_id}


async def codex_poll_device_token(
    session: aiohttp.ClientSession, device_auth_id: str, user_code: str
) -> dict[str, Any]:
    """Return tokens when the user finished authorizing; raise PendingError otherwise."""
    url = f"{CODEX_AUTH_BASE_URL}/api/accounts/deviceauth/token"
    try:
        async with session.post(
            url, json={"device_auth_id": device_auth_id, "user_code": user_code}, timeout=_TIMEOUT
        ) as resp:
            data = await _json(resp)
            status = resp.status
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err

    if status in (403, 404) or _is_pending(data):
        raise PendingError
    if status >= 400:
        raise AuthError(f"Device authorization failed ({status})")

    code = data.get("authorization_code")
    verifier = data.get("code_verifier")
    if isinstance(code, str) and isinstance(verifier, str):
        return await _codex_token_request(
            session,
            {
                "grant_type": "authorization_code",
                "client_id": CODEX_CLIENT_ID,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": f"{CODEX_AUTH_BASE_URL}/deviceauth/callback",
            },
        )
    if data.get("access_token"):
        return _token_result(data)
    raise PendingError


def _is_pending(data: dict[str, Any]) -> bool:
    err = data.get("error")
    code = err.get("code") if isinstance(err, dict) else err
    if code in ("authorization_pending", "slow_down"):
        return True
    status = data.get("status")
    return isinstance(status, str) and status.lower() in ("pending", "authorization_pending")


async def codex_refresh(session: aiohttp.ClientSession, refresh_token: str) -> dict[str, Any]:
    return await _codex_token_request(
        session,
        {"grant_type": "refresh_token", "client_id": CODEX_CLIENT_ID, "refresh_token": refresh_token},
        refresh_token,
    )


async def _codex_token_request(
    session: aiohttp.ClientSession, payload: dict[str, str], previous_refresh: str | None = None
) -> dict[str, Any]:
    try:
        async with session.post(
            f"{CODEX_AUTH_BASE_URL}/oauth/token",
            data=urlencode(payload),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=_TIMEOUT,
        ) as resp:
            data = await _json(resp)
            if resp.status in (400, 401, 403):
                raise AuthError(f"Codex token request rejected ({resp.status})")
            if resp.status >= 400:
                raise ApiError(f"Codex token request failed ({resp.status})")
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err
    return _token_result(data, previous_refresh)


def jwt_claims(token: str) -> dict[str, Any]:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return {}
    return claims if isinstance(claims, dict) else {}


def codex_identity(id_token: str, access_token: str = "") -> dict[str, Any]:
    """Extract {account_id, email, plan} from the OpenAI JWTs."""
    result: dict[str, Any] = {}
    for token in (id_token, access_token):
        if not token:
            continue
        claims = jwt_claims(token)
        auth = claims.get("https://api.openai.com/auth")
        auth = auth if isinstance(auth, dict) else {}
        result.setdefault("account_id", auth.get("chatgpt_account_id") or claims.get("chatgpt_account_id"))
        result.setdefault("plan", auth.get("chatgpt_plan_type"))
        profile = claims.get("https://api.openai.com/profile")
        email = claims.get("email") or (profile.get("email") if isinstance(profile, dict) else None)
        result.setdefault("email", email)
        result = {k: v for k, v in result.items() if v}
    return result


async def codex_usage(session: aiohttp.ClientSession, access_token: str, account_id: str | None) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {access_token}", "User-Agent": "codex_cli_rs"}
    if account_id:
        headers["ChatGPT-Account-Id"] = account_id
    try:
        async with session.get(CODEX_USAGE_URL, headers=headers, timeout=_TIMEOUT) as resp:
            if resp.status in (401, 403):
                raise AuthError(f"Codex usage unauthorized ({resp.status})")
            if resp.status >= 400:
                raise ApiError(f"Codex usage failed ({resp.status})")
            return await _json(resp)
    except aiohttp.ClientError as err:
        raise ApiError(str(err)) from err
