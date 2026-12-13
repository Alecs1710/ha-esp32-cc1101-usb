"""Adding a transceiver (by hand, or found on USB), and its radio settings.

Everything else (remotes, buttons, signals, backups) is in the sidebar panel.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    Selector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.usb import UsbServiceInfo

from .client import serial_ports
from .const import (
    CONF_BANDWIDTH,
    CONF_BAUDRATE,
    CONF_FREQUENCY,
    CONF_MIN_REPEATS,
    CONF_MIN_RSSI,
    CONF_MODULATION,
    CONF_PORT,
    CONF_REPEATS,
    CONF_RX_MODE,
    CONF_TX_POWER,
    DEFAULT_BANDWIDTH,
    DEFAULT_BAUDRATE,
    DEFAULT_FREQUENCY,
    DEFAULT_MIN_REPEATS,
    DEFAULT_MIN_RSSI,
    DEFAULT_MODULATION,
    DEFAULT_PORT,
    DEFAULT_REPEATS,
    DEFAULT_RX_MODE,
    DEFAULT_TX_POWER,
    DOMAIN,
    FREQUENCY_PRESET_MAP,
    FREQUENCY_PRESETS,
    MODULATION_OPTIONS,
    RX_MODE_OPTIONS,
    get_preset_for_freq,
)


def _choice(options: list[Any], custom: bool = False) -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN, custom_value=custom))


def _number(low: float, high: float, unit: str | None = None, slider: bool = False) -> NumberSelector:
    config = NumberSelectorConfig(min=low, max=high, step=1, mode=NumberSelectorMode.SLIDER if slider else NumberSelectorMode.BOX)
    if unit:
        config["unit_of_measurement"] = unit
    return NumberSelector(config)


def _port_choice(ports: dict[str, str], port: str | None = None) -> SelectSelector:
    if port and port not in ports:
        ports = {port: port, **ports}
    return _choice([SelectOptionDict(value=p, label=label) for p, label in ports.items()], custom=True)


_RADIO_BASICS = {
    vol.Required(CONF_FREQUENCY, default=FREQUENCY_PRESETS[0]): _choice(FREQUENCY_PRESETS),
    vol.Required(CONF_MODULATION, default=DEFAULT_MODULATION): _choice(MODULATION_OPTIONS),
}


def current_settings(entry: ConfigEntry) -> dict[str, Any]:
    """The saved radio settings as the form below shows them."""
    saved = {
        CONF_FREQUENCY: DEFAULT_FREQUENCY,
        CONF_MODULATION: DEFAULT_MODULATION,
        CONF_TX_POWER: DEFAULT_TX_POWER,
        CONF_REPEATS: DEFAULT_REPEATS,
        CONF_MIN_RSSI: DEFAULT_MIN_RSSI,
        CONF_MIN_REPEATS: DEFAULT_MIN_REPEATS,
        CONF_BANDWIDTH: DEFAULT_BANDWIDTH,
        CONF_RX_MODE: DEFAULT_RX_MODE,
        **entry.data,
        **entry.options,
        CONF_PORT: entry.data[CONF_PORT],
    }
    saved.pop(CONF_BAUDRATE, None)
    return {**saved, CONF_FREQUENCY: get_preset_for_freq(float(saved[CONF_FREQUENCY]))}


def settings_fields(settings: dict[str, Any], ports: dict[str, str]) -> dict[str, Selector]:
    """The form for them; the panel shows the same one."""
    return {
        CONF_PORT: _port_choice(ports, settings[CONF_PORT]),
        CONF_FREQUENCY: _choice(FREQUENCY_PRESETS),
        CONF_MODULATION: _choice(MODULATION_OPTIONS),
        CONF_TX_POWER: _number(-30, 10, "dBm", slider=True),
        CONF_REPEATS: _number(1, 25),
        CONF_MIN_RSSI: _number(-100, -10, "dBm", slider=True),
        CONF_MIN_REPEATS: _number(1, 5),
        CONF_BANDWIDTH: _number(58, 812, "kHz"),
        CONF_RX_MODE: _choice(RX_MODE_OPTIONS),
    }


def settings_schema(settings: dict[str, Any], ports: dict[str, str]) -> vol.Schema:
    """That form, to check what was filled in."""
    return vol.Schema({vol.Required(name, default=settings[name]): field for name, field in settings_fields(settings, ports).items()})


def split_settings(settings: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A filled in form as (port, options to save)."""
    options = dict(settings)
    port = options.pop(CONF_PORT)
    options[CONF_FREQUENCY] = FREQUENCY_PRESET_MAP.get(options[CONF_FREQUENCY], DEFAULT_FREQUENCY)
    for name in (CONF_TX_POWER, CONF_REPEATS, CONF_MIN_RSSI, CONF_MIN_REPEATS):
        options[name] = int(options[name])
    return port, options


class Esp32Cc1101ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a transceiver."""

    VERSION = 1

    def __init__(self) -> None:
        self._found_port = ""
        self._found_name = ""

    def _create(self, port: str, baudrate: int, basics: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title=f"ESP32 CC1101 ({port})",
            data={
                CONF_PORT: port,
                CONF_BAUDRATE: baudrate,
                CONF_FREQUENCY: FREQUENCY_PRESET_MAP.get(basics[CONF_FREQUENCY], DEFAULT_FREQUENCY),
                CONF_MODULATION: basics[CONF_MODULATION],
                CONF_BANDWIDTH: DEFAULT_BANDWIDTH,
                CONF_TX_POWER: DEFAULT_TX_POWER,
                CONF_REPEATS: DEFAULT_REPEATS,
            },
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Added by hand."""
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_PORT])
            self._abort_if_unique_id_configured()
            return self._create(user_input[CONF_PORT], user_input[CONF_BAUDRATE], user_input)
        ports = await self.hass.async_add_executor_job(serial_ports)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PORT, default=next(iter(ports), DEFAULT_PORT)): _port_choice(ports),
                    vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.In([9600, 57600, 115200, 230400, 460800, 921600]),
                    **_RADIO_BASICS,
                }
            ),
        )

    async def async_step_usb(self, discovery_info: UsbServiceInfo) -> ConfigFlowResult:
        """Found on USB."""
        await self.async_set_unique_id(discovery_info.device)
        self._abort_if_unique_id_configured()
        self._found_port = discovery_info.device
        self._found_name = discovery_info.description or "ESP32 CC1101 USB RF"
        self.context["title_placeholders"] = {"name": f"{self._found_name} ({self._found_port})"}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm what was found on USB."""
        if user_input is not None:
            return self._create(self._found_port, DEFAULT_BAUDRATE, user_input)
        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=vol.Schema(_RADIO_BASICS),
            description_placeholders={"device": self._found_port, "description": self._found_name},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The radio settings."""
        return Esp32Cc1101OptionsFlow()


class Esp32Cc1101OptionsFlow(OptionsFlow):
    """The radio settings, also in the panel under Radio."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The only step."""
        if user_input is not None:
            port, options = split_settings(user_input)
            if port != self.config_entry.data[CONF_PORT]:
                self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, CONF_PORT: port})
            return self.async_create_entry(data=options)
        ports = await self.hass.async_add_executor_job(serial_ports)
        return self.async_show_form(step_id="init", data_schema=settings_schema(current_settings(self.config_entry), ports))
