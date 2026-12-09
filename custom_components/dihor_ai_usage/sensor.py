"""Usage sensors: one per limit window reported by the provider."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_INTEGRATION,
    PROVIDER_CODEX,
    CONF_ACCOUNT_EMAIL,
    CONF_PROVIDER,
    DOMAIN,
    PROVIDER_CLAUDE,
    PROVIDER_NAMES,
)
from .coordinator import AiUsageCoordinator

ICONS = {"session": "mdi:timer-sand", "weekly": "mdi:calendar-week", "monthly": "mdi:credit-card-outline"}


@dataclass(frozen=True, kw_only=True)
class AiUsageSensorDescription(SensorEntityDescription):
    """Account-level sensor fed from coordinator data."""

    providers: tuple[str, ...]
    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any]] = lambda data: {}
    unit_fn: Callable[[dict[str, Any]], str | None] | None = None


def _extra(data: dict[str, Any]) -> dict[str, Any]:
    extra = data.get("extra")
    return extra if isinstance(extra, dict) and extra.get("enabled") else {}


def _status(data: dict[str, Any]) -> dict[str, Any]:
    status = data.get("status")
    return status if isinstance(status, dict) else {}


ACCOUNT_SENSORS: tuple[AiUsageSensorDescription, ...] = (
    AiUsageSensorDescription(
        key="plan",
        name="Plan",
        icon="mdi:card-account-details-outline",
        providers=(PROVIDER_CLAUDE, PROVIDER_CODEX),
        value_fn=lambda data: data.get("plan"),
        attrs_fn=lambda data: {
            "tier": (data.get("profile") or {}).get("tier"),
            "organization_type": (data.get("profile") or {}).get("organization_type"),
        },
    ),
    AiUsageSensorDescription(
        key="extra_usage_spent",
        name="Extra usage spent",
        icon="mdi:cash-multiple",
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=2,
        providers=(PROVIDER_CLAUDE,),
        value_fn=lambda data: _extra(data).get("used"),
        unit_fn=lambda data: _extra(data).get("currency"),
        attrs_fn=lambda data: {
            "limit": _extra(data).get("limit"),
            "percent": _extra(data).get("percent"),
            "currency": _extra(data).get("currency"),
        },
    ),
    AiUsageSensorDescription(
        key="credits",
        name="Credits",
        icon="mdi:wallet-outline",
        suggested_display_precision=2,
        providers=(PROVIDER_CODEX,),
        value_fn=lambda data: _status(data).get("credits_balance")
        if _status(data).get("credits_present")
        else None,
        attrs_fn=lambda data: {
            "unlimited": _status(data).get("credits_unlimited"),
            "has_credits": _status(data).get("has_credits"),
        },
    ),
    AiUsageSensorDescription(
        key="reset_credits",
        name="Rate limit reset credits",
        icon="mdi:restart",
        providers=(PROVIDER_CODEX,),
        value_fn=lambda data: _status(data).get("reset_credits"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: AiUsageCoordinator = entry.runtime_data
    known: set[str] = set()

    provider = entry.data[CONF_PROVIDER]

    @callback
    def _add_new() -> None:
        data = coordinator.data or {}
        windows = data.get("windows") or {}
        new: list[SensorEntity] = [
            UsageWindowSensor(coordinator, entry, key) for key in windows if key not in known
        ]
        known.update(windows)
        for description in ACCOUNT_SENSORS:
            marker = f"account:{description.key}"
            if marker in known or provider not in description.providers:
                continue
            if description.value_fn(data) is None:
                continue
            new.append(AccountSensor(coordinator, entry, description))
            known.add(marker)
        if new:
            async_add_entities(new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class UsageWindowSensor(CoordinatorEntity[AiUsageCoordinator], SensorEntity):
    """Percent of a limit window already used."""

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: AiUsageCoordinator, entry: ConfigEntry, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._provider = entry.data[CONF_PROVIDER]
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        window = self._window or {}
        self._attr_name = window.get("label") or key
        self._attr_icon = ICONS.get(window.get("kind"), "mdi:gauge")
        self._attr_device_info = device_info(entry)

    @property
    def _window(self) -> dict[str, Any] | None:
        return ((self.coordinator.data or {}).get("windows") or {}).get(self._key)

    @property
    def available(self) -> bool:
        return super().available and self._window is not None and self._window.get("percent") is not None

    @property
    def native_value(self) -> float | None:
        window = self._window
        return window.get("percent") if window else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        window = self._window or {}
        return {
            ATTR_INTEGRATION: DOMAIN,
            "provider": self._provider,
            "label": window.get("label"),
            "kind": window.get("kind"),
            "resets_at": window.get("resets_at"),
            "remaining_percent": None if window.get("percent") is None else round(100 - window["percent"], 1),
            "window_minutes": window.get("window_minutes"),
            "plan": (self.coordinator.data or {}).get("plan"),
        }


def device_info(entry: ConfigEntry) -> DeviceInfo:
    provider = entry.data[CONF_PROVIDER]
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=PROVIDER_NAMES[provider],
        manufacturer="Anthropic" if provider == PROVIDER_CLAUDE else "OpenAI",
        model=entry.data.get(CONF_ACCOUNT_EMAIL) or PROVIDER_NAMES[provider],
        entry_type=DeviceEntryType.SERVICE,
    )


class AccountSensor(CoordinatorEntity[AiUsageCoordinator], SensorEntity):
    """Plan, extra usage spend, credits. No `integration` marker, so cards ignore it."""

    _attr_has_entity_name = True
    entity_description: AiUsageSensorDescription

    def __init__(
        self, coordinator: AiUsageCoordinator, entry: ConfigEntry, description: AiUsageSensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = device_info(entry)

    @property
    def _data(self) -> dict[str, Any]:
        return self.coordinator.data or {}

    @property
    def available(self) -> bool:
        return super().available and self.entity_description.value_fn(self._data) is not None

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.unit_fn:
            return self.entity_description.unit_fn(self._data)
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {k: v for k, v in self.entity_description.attrs_fn(self._data).items() if v is not None}
