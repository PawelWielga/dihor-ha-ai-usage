"""Data coordinator: refreshes tokens and polls the usage endpoint."""

from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import api
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_EXPIRES_AT,
    CONF_ID_TOKEN,
    CONF_PLAN,
    CONF_PROVIDER,
    CONF_REFRESH_TOKEN,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    PROVIDER_CLAUDE,
)
from .parsing import parse_claude_usage, parse_codex_usage

_LOGGER = logging.getLogger(__name__)


class AiUsageCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch normalized usage windows for one provider account."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.data[CONF_PROVIDER]}",
            update_interval=timedelta(seconds=entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)),
            config_entry=entry,
        )
        self.provider: str = entry.data[CONF_PROVIDER]

    async def _async_update_data(self) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        try:
            if self.provider == PROVIDER_CLAUDE:
                windows, plan = await self._fetch_claude(session)
            else:
                windows, plan = await self._fetch_codex(session)
        except api.AuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except api.ApiError as err:
            raise UpdateFailed(str(err)) from err
        return {"windows": windows, "plan": plan or self.config_entry.data.get(CONF_PLAN)}

    async def _fetch_claude(self, session) -> tuple[dict[str, Any], str | None]:
        data = self.config_entry.data
        if time.time() > float(data.get(CONF_EXPIRES_AT, 0)) - 120:
            await self._refresh(session)
        try:
            raw = await api.claude_usage(session, self.config_entry.data[CONF_ACCESS_TOKEN])
        except api.AuthError:
            await self._refresh(session)
            raw = await api.claude_usage(session, self.config_entry.data[CONF_ACCESS_TOKEN])
        return parse_claude_usage(raw), None

    async def _fetch_codex(self, session) -> tuple[dict[str, Any], str | None]:
        data = self.config_entry.data
        if time.time() > float(data.get(CONF_EXPIRES_AT, 0)) - 120:
            await self._refresh(session)
        try:
            raw = await api.codex_usage(
                session, self.config_entry.data[CONF_ACCESS_TOKEN], self.config_entry.data.get(CONF_ACCOUNT_ID)
            )
        except api.AuthError:
            await self._refresh(session)
            raw = await api.codex_usage(
                session, self.config_entry.data[CONF_ACCESS_TOKEN], self.config_entry.data.get(CONF_ACCOUNT_ID)
            )
        plan = raw.get("plan_type")
        return parse_codex_usage(raw), plan if isinstance(plan, str) else None

    async def _refresh(self, session) -> None:
        refresh_token = self.config_entry.data.get(CONF_REFRESH_TOKEN)
        if not refresh_token:
            raise api.AuthError("No refresh token")
        if self.provider == PROVIDER_CLAUDE:
            tokens = await api.claude_refresh(session, refresh_token)
        else:
            tokens = await api.codex_refresh(session, refresh_token)

        new_data = {
            **self.config_entry.data,
            CONF_ACCESS_TOKEN: tokens["access_token"],
            CONF_REFRESH_TOKEN: tokens["refresh_token"] or refresh_token,
            CONF_EXPIRES_AT: tokens["expires_at"],
        }
        if tokens.get("id_token"):
            new_data[CONF_ID_TOKEN] = tokens["id_token"]
        self.hass.config_entries.async_update_entry(self.config_entry, data=new_data)
