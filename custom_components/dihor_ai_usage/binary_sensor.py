"""Binary sensor: is the subscription currently blocked by a usage limit."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import AiUsageCoordinator
from .sensor import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([LimitReachedBinarySensor(entry.runtime_data, entry)])


class LimitReachedBinarySensor(CoordinatorEntity[AiUsageCoordinator], BinarySensorEntity):
    """On when a 5h / weekly limit blocks usage (Codex: API flag; Claude: a window at 100%)."""

    _attr_has_entity_name = True
    _attr_name = "Limit reached"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:speedometer"

    def __init__(self, coordinator: AiUsageCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_limit_reached"
        self._attr_device_info = device_info(entry)

    @property
    def _status(self) -> dict[str, Any]:
        status = (self.coordinator.data or {}).get("status")
        return status if isinstance(status, dict) else {}

    @property
    def is_on(self) -> bool | None:
        value = self._status.get("limit_reached")
        return value if isinstance(value, bool) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "reached_type": self._status.get("reached_type"),
            "allowed": self._status.get("allowed"),
        }
