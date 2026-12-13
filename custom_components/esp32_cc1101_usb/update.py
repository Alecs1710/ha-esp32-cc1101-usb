"""Update platform for ESP32 CC1101 USB."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_PORT, DOMAIN, FIRMWARE_VERSION
from .flasher import get_default_firmware_path
from .hub import RfHub

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ESP32 CC1101 USB update entity."""
    async_add_entities([Esp32Cc1101FirmwareUpdate(entry, hass.data[DOMAIN][entry.entry_id])])


class Esp32Cc1101FirmwareUpdate(UpdateEntity):
    """Update entity for ESP32 CC1101 USB firmware."""

    _attr_has_entity_name = True
    _attr_name = "Firmware"
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_icon = "mdi:chip"
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    @property
    def entity_picture(self) -> str | None:
        """Return None so Home Assistant renders the standard MDI icon instead of a broken brand image."""
        return None

    def __init__(self, entry: ConfigEntry, hub: RfHub) -> None:
        """Initialize the update entity."""
        self._hub = hub
        self._client = client = hub.client
        self._attr_unique_id = f"{entry.entry_id}_firmware_update"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / Espressif",
            model="CC1101 + ESP32",
            sw_version=client.version if client.version != "Unknown" else None,
        )

    async def async_added_to_hass(self) -> None:
        """Register client listener."""
        self.async_on_remove(
            self._client.register_listener(self._handle_client_update)
        )

    def _handle_client_update(self, data: dict[str, Any]) -> None:
        if data.get("type") in ("telemetry", "connection"):
            self.async_write_ha_state()

    @property
    def installed_version(self) -> str | None:
        """Version currently installed on device."""
        if not self._client.version or self._client.version in ("Unknown", "None", ""):
            return None
        return self._client.version

    @property
    def latest_version(self) -> str | None:
        """Latest available version bundled in the integration."""
        return FIRMWARE_VERSION

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Flash latest firmware to ESP32."""
        def progress(line: str) -> None:  # called from a worker thread
            percent = re.search(r"(\d{1,3})\s*%", line)
            if percent:
                self._attr_update_percentage = min(100, int(percent.group(1)))
                self.hass.loop.call_soon_threadsafe(self.async_write_ha_state)

        _LOGGER.info("Installing firmware %s on %s", FIRMWARE_VERSION, self._client.port)
        self._attr_in_progress = True
        self._attr_update_percentage = 0
        self.async_write_ha_state()
        try:
            await self._hub.async_flash(get_default_firmware_path(), progress)
        except Exception as e:
            raise HomeAssistantError(
                f"Firmware flash failed: {e}. "
                "Tip for VM USB passthrough: Click Install again and immediately hold the physical BOOT button for 2 seconds (or use a 10µF capacitor between EN and GND)."
            ) from e
        finally:
            self._attr_in_progress = False
            self._attr_update_percentage = None
            self.async_write_ha_state()
