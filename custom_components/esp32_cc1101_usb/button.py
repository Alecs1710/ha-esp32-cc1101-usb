"""Buttons: one for every saved remote button, and one that repeats the last received signal."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import codes
from .client import Esp32Cc1101Client
from .const import CONF_PORT, DEFAULT_REPEATS, DOMAIN
from .hub import RfHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ESP32 CC1101 button entities."""
    hub: RfHub = hass.data[DOMAIN][entry.entry_id]

    @callback
    def add(key: str) -> None:
        hub.button_entities[key] = Esp32SavedCommandButton(hub, key)
        async_add_entities([hub.button_entities[key]])

    async_add_entities([Esp32RepeatButton(entry, hub.client)])
    for key in codes.buttons(hub.saved):
        add(key)
    hub.add_button = add


class Esp32RepeatButton(ButtonEntity):
    """Button to repeat the last captured RF code."""

    _attr_has_entity_name = True
    _attr_name = "Repeat Last Code"
    _attr_icon = "mdi:replay"

    def __init__(self, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.entry = entry
        self.client = client
        self._attr_unique_id = f"esp32_cc1101_repeat_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=client.version,
        )

    async def async_press(self) -> None:
        """Transmit the last decoded or raw code captured."""
        c = self.client
        if c.last_decoded_code is not None:
            await c.async_send_code(c.last_decoded_code, c.last_bit_length or 24, c.last_protocol or 1, c.last_pulse_length or 350, inverted=c.last_inverted)
        elif c.last_code:
            await c.async_send_raw(c.last_code)
        else:
            raise HomeAssistantError("No RF code has been captured yet to repeat")


class Esp32SavedCommandButton(ButtonEntity):
    """A saved button of a remote. Its name, device and code are read from the hub, which adds it again when renamed."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:remote-tv"

    def __init__(self, hub: RfHub, key: str) -> None:
        self.hub = hub
        self.key = key
        button = hub.button(key)
        self._attr_name = button["command"]
        self._attr_unique_id = hub.button_uid(key)
        self._attr_device_info = DeviceInfo(
            identifiers={hub.device_ident(button["device"])},
            name=button["device"],
            manufacturer="ESP32 CC1101 RF",
            model="Learned RF Device",
            via_device=(DOMAIN, hub.entry.entry_id),
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """What this button sends."""
        button = codes.buttons(self.hub.saved).get(self.key)
        if button is None:
            return {}
        bits, code, own = button.get("bits"), button.get("code"), codes.own_codes(button)
        attrs: dict[str, Any] = {
            "command_name": self.key,
            "device": button["device"],
            "type": button.get("type"),
            "send_mode": button.get("send_mode") or ("raw" if code is None else "code"),
            "repeats": button.get("repeats", DEFAULT_REPEATS),
        }
        if code is not None:
            attrs |= {"code": code, "code_hex": codes.hex_code(code, bits), "bits": bits, "protocol": button.get("protocol"), "pulse_length_us": button.get("pulse_length")}
        if len(own) > 1:
            attrs["codes_hex"] = [codes.hex_code(c, bits) for c in own]
        if button.get("raw"):
            attrs["raw_pulse_count"] = len(codes.pulses(button["raw"]))
        return attrs

    async def async_press(self) -> None:
        """Send it."""
        await self.hub.async_send(self.key)

    async def async_removed_from_registry(self) -> None:
        """Deleting the entity in Home Assistant deletes the saved button."""
        if self.hub.button_entities.get(self.key) is self:
            await self.hub.async_delete_button(self.key)
