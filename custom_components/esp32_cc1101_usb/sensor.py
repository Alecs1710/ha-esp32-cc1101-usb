"""Support for ESP32 CC1101 USB RF sensors."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import codes
from .client import Esp32Cc1101Client
from .const import CONF_PORT, DOMAIN
from .hub import RfHub
from .texts import say


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ESP32 CC1101 sensor entities."""
    hub: RfHub = hass.data[DOMAIN][entry.entry_id]
    client = hub.client

    @callback
    def add(device: str) -> None:
        sensor = hub.sensor_entities[codes.slug(device)] = Esp32DeviceLastButtonSensor(hub, device)
        async_add_entities([sensor])

    async_add_entities([
        Esp32LastCodeSensor(entry, client),
        Esp32RssiSensor(entry, client),
        Esp32ActiveFrequencySensor(entry, client),
        Esp32RadioStatusSensor(entry, client),
        Esp32LearningSensor(entry, hub),
    ])
    for device in hub.devices():
        add(device)
    hub.add_sensor = add


class Esp32LastCodeSensor(SensorEntity):
    """Sensor displaying the last captured RF signal."""

    _attr_has_entity_name = True
    _attr_name = "Last Code"
    _attr_icon = "mdi:radio-tower"
    _attr_force_update = True

    def __init__(self, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.entry = entry
        self.client = client
        self._attr_unique_id = f"esp32_cc1101_last_code_{entry.entry_id}"
        self._attr_native_value = "No signal"
        self._timestamp = ""
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=client.version,
        )

    async def async_added_to_hass(self) -> None:
        """Register client listener."""
        self.async_on_remove(
            self.client.register_listener(self._handle_client_update)
        )

    def _handle_client_update(self, data: dict[str, Any]) -> None:
        event_type = data.get("type")
        if event_type in ("rx_code", "rx_raw"):
            self._timestamp = datetime.now().strftime("%H:%M:%S")
            if self.client.last_decoded_code is not None:
                self._attr_native_value = (
                    f"Code: {self.client.last_decoded_code} "
                    f"(P{self.client.last_protocol}, {self.client.last_bit_length}b)"
                )
            elif self.client.last_code:
                pulses = len(self.client.last_code.split(","))
                self._attr_native_value = f"Captured ({pulses} pulses) at {self._timestamp}"
            self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return rich signal telemetry attributes."""
        raw = self.client.last_code
        pulses_count = len(raw.split(",")) if raw else 0
        return {
            "raw_code": raw,
            "decoded_code": self.client.last_decoded_code,
            "protocol": self.client.last_protocol,
            "bits": self.client.last_bit_length,
            "pulse_length_us": self.client.last_pulse_length,
            "rssi_dbm": self.client.last_rssi,
            "frequency_mhz": self.client.frequency,
            "pulses_count": pulses_count,
            "timestamp": self._timestamp,
        }


class Esp32RssiSensor(SensorEntity):
    """Sensor reporting the received signal strength (RSSI)."""

    _attr_has_entity_name = True
    _attr_name = "Signal RSSI"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "dBm"

    def __init__(self, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.entry = entry
        self.client = client
        self._attr_unique_id = f"esp32_cc1101_rssi_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=client.version,
        )

    async def async_added_to_hass(self) -> None:
        """Register client listener."""
        self.async_on_remove(
            self.client.register_listener(self._handle_client_update)
        )

    def _handle_client_update(self, data: dict[str, Any]) -> None:
        if self.client.last_rssi is not None or self.client.rssi is not None:
            self.async_write_ha_state()

    @property
    def native_value(self) -> int | None:
        """Return the last measured RSSI."""
        return self.client.last_rssi if self.client.last_rssi is not None else self.client.rssi


class Esp32ActiveFrequencySensor(SensorEntity):
    """Sensor displaying the currently tuned radio frequency."""

    _attr_has_entity_name = True
    _attr_name = "Active Frequency"
    _attr_native_unit_of_measurement = "MHz"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:sine-wave"

    def __init__(self, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.entry = entry
        self.client = client
        self._attr_unique_id = f"esp32_cc1101_active_freq_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=client.version,
        )

    async def async_added_to_hass(self) -> None:
        """Register client listener."""
        self.async_on_remove(
            self.client.register_listener(self._handle_client_update)
        )

    def _handle_client_update(self, data: dict[str, Any]) -> None:
        if data.get("type") in ("telemetry", "connection"):
            self.async_write_ha_state()

    @property
    def native_value(self) -> float:
        """Return the active tuned frequency."""
        return round(self.client.frequency, 2)


class Esp32RadioStatusSensor(SensorEntity):
    """Diagnostic sensor reporting hardware radio state."""

    _attr_has_entity_name = True
    _attr_name = "Radio State"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:chip"

    def __init__(self, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.entry = entry
        self.client = client
        self._attr_unique_id = f"esp32_cc1101_radio_status_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=client.version,
        )

    async def async_added_to_hass(self) -> None:
        """Register client listener."""
        self.async_on_remove(
            self.client.register_listener(self._handle_client_update)
        )

    def _handle_client_update(self, data: dict[str, Any]) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        """Return human-readable status string."""
        if not self.client.connected:
            return "Disconnected"
        if self.client.radio_state == 13:
            return "Listening (RX)"
        if self.client.radio_state == 19:
            return "Transmitting (TX)"
        if self.client.radio_state == 1:
            return "Idle"
        return f"State {self.client.radio_state}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes."""
        return {
            "usb_connected": self.client.connected,
            "chip_detected": self.client.chip_detected,
            "firmware_version": self.client.version,
            "radio_state_code": self.client.radio_state,
            "bandwidth_khz": self.client.bandwidth,
            "tx_power_dbm": self.client.tx_power,
            "modulation": self.client.modulation,
        }


class Esp32LearningSensor(SensorEntity):
    """Whether a button is being learned."""

    _attr_has_entity_name = True
    _attr_name = "Learning Status"
    _attr_icon = "mdi:remote"

    def __init__(self, entry: ConfigEntry, hub: RfHub) -> None:
        self.hub = hub
        self._attr_unique_id = f"esp32_cc1101_learning_{entry.entry_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
            manufacturer="Texas Instruments / ESP32",
            model="CC1101 + ESP32-WROOM-32",
            sw_version=hub.client.version,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the hub."""
        self.async_on_remove(self.hub.listen(self._hub_changed))

    @callback
    def _hub_changed(self, what: str) -> None:
        if what in ("learning", "buttons"):
            self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        """Return learning state."""
        learning = self.hub.learning
        if learning:
            return say(self.hass, "state_learning", name=learning["name"], n=len(learning["frames"]))
        return say(self.hass, "state_idle", n=len(codes.buttons(self.hub.saved)))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return learning metadata."""
        learning = self.hub.learning
        saved_commands = list(codes.buttons(self.hub.saved))
        return {
            "learning_active": learning is not None,
            "target_command": learning["name"] if learning else "",
            "bursts_captured": len(learning["frames"]) if learning else 0,
            "saved_commands_count": len(saved_commands),
            "saved_commands": saved_commands,
        }


class Esp32DeviceLastButtonSensor(SensorEntity):
    """Sensor displaying which button of this device was last pressed over the air."""

    _attr_has_entity_name = True
    _attr_name = "Last Button Pressed"
    _attr_icon = "mdi:remote"
    _attr_force_update = True

    def __init__(self, hub: RfHub, device: str) -> None:
        self._device_name = device
        self._last_button = "None"
        self._last_rssi: int | None = None
        self._last_code: Any = None
        self._reception_count = 0
        self._last_received_time = "Never"
        self._attr_unique_id = hub.sensor_uid(device)
        self._attr_device_info = DeviceInfo(
            identifiers={hub.device_ident(device)},
            name=device,
            manufacturer="ESP32 CC1101 RF",
            model="Learned RF Device",
            via_device=(DOMAIN, hub.entry.entry_id),
        )
        self._attr_native_value = "None"

    @callback
    def on_button_received(self, cmd_name: str, rssi: int | None, code: Any) -> None:
        """Handle signal received over the air for this device."""
        self._last_button = cmd_name
        self._last_rssi = rssi
        self._last_code = code
        self._reception_count += 1
        now = datetime.now()
        # High-resolution timestamp (%H:%M:%S.%f formatted to hundredths of a second)
        # guarantees that rapid consecutive presses in the same calendar second produce
        # distinct states and immediate visual updates in Home Assistant frontend and automations.
        self._last_received_time = now.strftime("%H:%M:%S.%f")[:-4]
        self._attr_native_value = f"{cmd_name} ({self._last_received_time})"
        if self.hass:
            self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return rich metadata about the last over-the-air button capture."""
        return {
            "device": self._device_name,
            "last_button": self._last_button,
            "button": self._last_button,
            "command": self._last_button,
            "rssi_dbm": self._last_rssi,
            "code": self._last_code,
            "reception_count": self._reception_count,
            "last_received": self._last_received_time,
        }
