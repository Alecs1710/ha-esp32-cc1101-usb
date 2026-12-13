"""ESP32 + CC1101 RF transceiver over USB: learn the buttons of RF remotes, send them, and see what is received.

Adds a sidebar panel (frontend/rf-remotes-panel.js, over the commands in api.py). hub.py holds a transceiver's
buttons, codes.py decides which code a button sends, client.py talks to the ESP32.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import pathlib

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, persistent_notification
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import api
from .client import Esp32Cc1101Client
from .const import (
    CONF_BANDWIDTH,
    CONF_FREQUENCY,
    CONF_MIN_REPEATS,
    CONF_MIN_RSSI,
    CONF_MODULATION,
    CONF_PORT,
    CONF_REPEATS,
    CONF_RX_MODE,
    CONF_TX_POWER,
    DEFAULT_BANDWIDTH,
    DEFAULT_FREQUENCY,
    DEFAULT_MIN_REPEATS,
    DEFAULT_MIN_RSSI,
    DEFAULT_MODULATION,
    DEFAULT_REPEATS,
    DEFAULT_RX_MODE,
    DEFAULT_TX_POWER,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_URL_PATH,
    STATIC_URL,
)
from .flasher import get_default_firmware_path
from .hub import RfHub
from .texts import error, say

_LOGGER = logging.getLogger(__name__)

FRONTEND = pathlib.Path(__file__).parent / "frontend"
PLATFORMS = ["remote", "sensor", "select", "number", "button", "update", "switch", "light", "fan", "cover"]

# The radio settings: option name -> (argument of the client's async_set_config, default)
RADIO = {
    CONF_FREQUENCY: ("freq", DEFAULT_FREQUENCY),
    CONF_MODULATION: ("mod", DEFAULT_MODULATION),
    CONF_BANDWIDTH: ("bw", DEFAULT_BANDWIDTH),
    CONF_TX_POWER: ("pa", DEFAULT_TX_POWER),
    CONF_MIN_RSSI: ("min_rssi", DEFAULT_MIN_RSSI),
    CONF_MIN_REPEATS: ("min_repeats", DEFAULT_MIN_REPEATS),
    CONF_RX_MODE: ("rx_mode", DEFAULT_RX_MODE),
}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a transceiver."""
    client = Esp32Cc1101Client(hass, entry)
    hub = RfHub(hass, entry, client)
    await hub.async_load()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub

    _remove_old_entities(hass, entry)
    registry = dr.async_get(hass)
    registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"ESP32 CC1101 USB ({entry.data.get(CONF_PORT, 'USB')})",
        manufacturer="Texas Instruments / ESP32",
        model="CC1101 + ESP32-WROOM-32",
    )
    for device in hub.devices():
        hub.register_device(device)

    entry.async_on_unload(client.register_listener(hub.handle_client_event))
    await client.async_start()
    entry.async_on_unload(entry.add_update_listener(async_update_options))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _register_services(hass)
    api.register(hass)
    await _register_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a transceiver; the panel goes with the last one."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await hass.data[DOMAIN].pop(entry.entry_id).async_close()
    if not hass.data[DOMAIN]:
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    return True


async def async_remove_config_entry_device(hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """Deleting a learned device in Home Assistant deletes its buttons too. The transceiver itself cannot be deleted."""
    hub: RfHub | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if hub is None or (DOMAIN, entry.entry_id) in device.identifiers:
        return False
    for ident, item in list(hub.virtual.items()):
        if (DOMAIN, item.uid) in device.identifiers:
            await hub.async_delete_virtual(ident, remove_device=False)
    for name in hub.devices():
        if hub.device_ident(name) in device.identifiers:
            await hub.async_delete_device(name, registry=False)
    return True


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply changed settings to the radio."""
    hub: RfHub = hass.data[DOMAIN][entry.entry_id]
    client = hub.client
    settings = {**entry.data, **entry.options}
    client.repeats = int(settings.get(CONF_REPEATS, DEFAULT_REPEATS))
    if client.port != entry.data[CONF_PORT]:
        _LOGGER.info("Serial port changed from %s to %s", client.port, entry.data[CONF_PORT])
        await client.async_stop()
        client.port = entry.data[CONF_PORT]
        await client.async_start()
    radio = {argument: settings.get(option, default) for option, (argument, default) in RADIO.items()}
    if hub.learning:  # these two are set for learning now, and put back after it
        hub.learning["previous"] = {k: radio.pop(k) for k in ("min_rssi", "rx_mode")}
    with contextlib.suppress(HomeAssistantError):  # not connected: sent when the ESP32 is back
        await client.async_set_config(**radio)


async def _register_panel(hass: HomeAssistant) -> None:
    """The sidebar panel, shared by all transceivers."""
    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    script = FRONTEND / "rf-remotes-panel.js"
    digest = await hass.async_add_executor_job(lambda: hashlib.sha256(script.read_bytes()).hexdigest()[:10])
    if not hass.data.get(f"{DOMAIN}_static"):
        hass.data[f"{DOMAIN}_static"] = True
        await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(FRONTEND), cache_headers=False)])
    integration = await async_get_integration(hass, DOMAIN)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="RF",
        sidebar_icon="mdi:remote",
        module_url=f"{STATIC_URL}/rf-remotes-panel.js?v={digest}",
        require_admin=True,
        config={"version": str(integration.version)},
        # The page leaves room for a phone's notch itself. Older versions do not know this, and never add any.
        **({"handle_safe_area": True} if hasattr(panel_custom, "CONF_HANDLE_SAFE_AREA") else {}),
    )


def _remove_old_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Entities made by versions before 3.8 that no longer exist."""
    registry = er.async_get(hass)
    eid = entry.entry_id
    numbers = {f"esp32_cc1101_{n}_{eid}" for n in ("tx_power", "repeats", "sensitivity", "min_repeats")}
    for e in er.async_entries_for_config_entry(registry, eid):
        uid = e.unique_id
        if uid.startswith(f"esp32_cc1101_virtual_{eid}_"):
            continue
        if (
            (e.domain == "button" and uid != f"esp32_cc1101_repeat_{eid}" and not uid.startswith(f"esp32_cc1101_cmd_{eid}_"))
            or (e.domain == "number" and uid not in numbers)
            or e.domain in ("fan", "light", "text")
            or uid.startswith((f"esp32_cc1101_target_dev_select_{eid}", f"esp32_cc1101_delete_select_{eid}"))
        ):
            _LOGGER.info("Removing an entity of an earlier version: %s", e.entity_id)
            registry.async_remove(e.entity_id)


def _hub(hass: HomeAssistant, call: ServiceCall) -> RfHub:
    """The transceiver an action is for: the one asked for, or the first."""
    hubs = hass.data.get(DOMAIN, {})
    wanted = call.data.get("config_entry_id")
    hub = hubs.get(wanted) if wanted else next(iter(hubs.values()), None)
    if hub is None:
        raise error(hass, "no_transceiver")
    return hub


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "send_raw"):
        return

    async def send_raw(call: ServiceCall) -> None:
        await _hub(hass, call).client.async_send_raw(call.data["code"], call.data.get("repeats"), call.data["gap"])

    async def send_code(call: ServiceCall) -> None:
        d = call.data
        await _hub(hass, call).client.async_send_code(d["code"], d["bits"], d["protocol"], d["pulse_length"], d.get("repeats"))

    async def set_config(call: ServiceCall) -> None:
        await _hub(hass, call).client.async_set_config(**{argument: call.data[option] for option, (argument, _) in RADIO.items() if option in call.data})

    async def learn_command(call: ServiceCall) -> None:
        d = call.data
        hub = _hub(hass, call)
        hub.entry.async_create_background_task(hass, hub.async_learn(d["name"], d.get("device"), d.get("repeats"), d.get("min_rssi")), f"{DOMAIN} learning")

    async def send_command(call: ServiceCall) -> None:
        hub = _hub(hass, call)
        await hub.async_send(hub.find(call.data["name"], call.data.get("device")), call.data.get("repeats"))

    async def delete_command(call: ServiceCall) -> None:
        hub = _hub(hass, call)
        await hub.async_delete_button(hub.find(call.data["name"], call.data.get("device")))

    async def ping(call: ServiceCall) -> None:
        await _hub(hass, call).client.async_ping()

    async def flash_firmware(call: ServiceCall) -> None:
        hub = _hub(hass, call)
        path = call.data.get("file_path") or get_default_firmware_path()
        note = (say(hass, "flash_title"), f"{DOMAIN}_flash_{hub.entry.entry_id}")
        persistent_notification.async_create(hass, say(hass, "flash_start", file=os.path.basename(path), port=hub.client.port), *note)
        try:
            await hub.async_flash(path)
        except Exception as e:
            persistent_notification.async_create(hass, say(hass, "flash_failed", error=e), *note)
            raise error(hass, "flash_failed", error=e) from e
        persistent_notification.async_create(hass, say(hass, "flash_done"), *note)

    entry_id = {vol.Optional("config_entry_id"): cv.string}
    repeats = {vol.Optional("repeats"): vol.All(vol.Coerce(int), vol.Range(min=1))}
    button = {vol.Required("name"): cv.string, vol.Optional("device"): cv.string}
    for name, handler, schema in (
        ("send_raw", send_raw, {vol.Required("code"): cv.string, vol.Optional("gap", default=8250): vol.Coerce(int), **repeats}),
        ("send_code", send_code, {
            vol.Required("code"): vol.Coerce(int),
            vol.Optional("bits", default=24): vol.All(vol.Coerce(int), vol.Range(min=1, max=64)),
            vol.Optional("protocol", default=1): vol.Coerce(int),
            vol.Optional("pulse_length", default=350): vol.Coerce(int),
            **repeats,
        }),
        ("set_config", set_config, {
            vol.Optional(CONF_FREQUENCY): vol.Coerce(float),
            vol.Optional(CONF_MODULATION): cv.string,
            vol.Optional(CONF_BANDWIDTH): vol.Coerce(float),
            vol.Optional(CONF_TX_POWER): vol.Coerce(int),
            vol.Optional(CONF_MIN_RSSI): vol.Coerce(int),
            vol.Optional(CONF_MIN_REPEATS): vol.Coerce(int),
            vol.Optional(CONF_RX_MODE): cv.string,
        }),
        ("learn_command", learn_command, {**button, vol.Optional("min_rssi"): vol.Coerce(int), **repeats}),
        ("send_command", send_command, {**button, **repeats}),
        ("delete_command", delete_command, button),
        ("ping", ping, {}),
        ("flash_firmware", flash_firmware, {vol.Optional("file_path"): cv.string}),
    ):
        hass.services.async_register(DOMAIN, name, handler, vol.Schema({**schema, **entry_id}))
