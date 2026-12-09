"""Config flow: log in to Claude (OAuth code) or Codex (device code) from Home Assistant."""

from __future__ import annotations

import logging
import secrets
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import api
from .parsing import parse_claude_profile
from .const import (
    CODEX_DEVICE_VERIFY_URL,
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_EMAIL,
    CONF_ACCOUNT_ID,
    CONF_EXPIRES_AT,
    CONF_ID_TOKEN,
    CONF_PLAN,
    CONF_PROVIDER,
    CONF_REFRESH_TOKEN,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MAX_UPDATE_INTERVAL,
    MIN_UPDATE_INTERVAL,
    PROVIDER_CLAUDE,
    PROVIDER_CODEX,
    PROVIDER_NAMES,
)

_LOGGER = logging.getLogger(__name__)


class AiUsageConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Claude or Codex account."""

    VERSION = 1

    def __init__(self) -> None:
        self._verifier: str | None = None
        self._state: str | None = None
        self._authorize_url: str | None = None
        self._device: dict[str, Any] | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=[PROVIDER_CLAUDE, PROVIDER_CODEX])

    # ------------------------------------------------------------------ Claude

    async def async_step_claude(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if self._verifier is None:
            self._verifier, challenge = api.generate_pkce()
            self._state = secrets.token_urlsafe(32)
            self._authorize_url = api.claude_authorize_url(challenge, self._state)

        if user_input is not None:
            session = async_get_clientsession(self.hass)
            try:
                tokens = await api.claude_exchange_code(
                    session, user_input["auth_code"], self._verifier, self._state or ""
                )
                profile = parse_claude_profile(await api.claude_profile(session, tokens["access_token"]))
                return await self._async_finish(PROVIDER_CLAUDE, tokens, profile)
            except api.AuthError:
                errors["auth_code"] = "invalid_code"
            except api.ApiError:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="claude",
            data_schema=vol.Schema({vol.Required("auth_code"): str}),
            description_placeholders={"url": self._authorize_url or ""},
            errors=errors,
        )

    # ------------------------------------------------------------------ Codex

    async def async_step_codex(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        session = async_get_clientsession(self.hass)

        if self._device is not None and user_input is not None:
            try:
                tokens = await api.codex_poll_device_token(
                    session, self._device["device_auth_id"], self._device["user_code"]
                )
                identity = api.codex_identity(tokens.get("id_token", ""), tokens["access_token"])
                return await self._async_finish(PROVIDER_CODEX, tokens, identity)
            except api.PendingError:
                errors["base"] = "authorization_pending"
            except api.AuthError:
                errors["base"] = "device_failed"
                self._device = None
            except api.ApiError:
                errors["base"] = "cannot_connect"

        if self._device is None:
            try:
                self._device = await api.codex_request_device_code(session)
            except api.ApiError:
                return self.async_abort(reason="device_code_unavailable")

        return self.async_show_form(
            step_id="codex",
            data_schema=vol.Schema({}),
            description_placeholders={"url": CODEX_DEVICE_VERIFY_URL, "code": self._device["user_code"]},
            errors=errors,
        )

    # ------------------------------------------------------------------ Common

    async def _async_finish(
        self, provider: str, tokens: dict[str, Any], identity: dict[str, Any]
    ) -> ConfigFlowResult:
        account_id = identity.get("account_id") or identity.get("email")
        data = {
            CONF_PROVIDER: provider,
            CONF_ACCESS_TOKEN: tokens["access_token"],
            CONF_REFRESH_TOKEN: tokens.get("refresh_token", ""),
            CONF_ID_TOKEN: tokens.get("id_token", ""),
            CONF_EXPIRES_AT: tokens["expires_at"],
            CONF_ACCOUNT_ID: account_id,
            CONF_ACCOUNT_EMAIL: identity.get("email"),
            CONF_PLAN: identity.get("plan"),
        }

        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(entry, data_updates=data)

        await self.async_set_unique_id(f"{provider}_{account_id or secrets.token_hex(4)}")
        self._abort_if_unique_id_configured()

        title = PROVIDER_NAMES[provider]
        if identity.get("email"):
            title = f"{title} ({identity['email']})"
        return self.async_create_entry(
            title=title, data=data, options={CONF_UPDATE_INTERVAL: DEFAULT_UPDATE_INTERVAL}
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        if entry_data.get(CONF_PROVIDER) == PROVIDER_CODEX:
            return await self.async_step_codex()
        return await self.async_step_claude()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AiUsageOptionsFlow()


class AiUsageOptionsFlow(OptionsFlow):
    """Polling interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_UPDATE_INTERVAL, default=current): vol.All(
                        vol.Coerce(int), vol.Range(min=MIN_UPDATE_INTERVAL, max=MAX_UPDATE_INTERVAL)
                    )
                }
            ),
        )
