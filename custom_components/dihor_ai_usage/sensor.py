"""Usage sensors: one per limit window reported by the provider."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_INTEGRATION,
    CONF_ACCOUNT_EMAIL,
    CONF_PROVIDER,
    DOMAIN,
    PROVIDER_CLAUDE,
    PROVIDER_NAMES,
)
from .coordinator import AiUsageCoordinator

ICONS = {"session": "mdi:timer-sand", "weekly": "mdi:calendar-week", "monthly": "mdi:credit-card-outline"}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: AiUsageCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        windows = (coordinator.data or {}).get("windows") or {}
        new = [UsageWindowSensor(coordinator, entry, key) for key in windows if key not in known]
        known.update(windows)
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
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=PROVIDER_NAMES[self._provider],
            manufacturer="Anthropic" if self._provider == PROVIDER_CLAUDE else "OpenAI",
            model=entry.data.get(CONF_ACCOUNT_EMAIL) or PROVIDER_NAMES[self._provider],
            entry_type=DeviceEntryType.SERVICE,
        )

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
            "window_minutes": window.get("window_minutes"),
            "plan": (self.coordinator.data or {}).get("plan"),
        }
