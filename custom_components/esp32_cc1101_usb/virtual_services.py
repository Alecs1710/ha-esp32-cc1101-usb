"""Virtual device actions resolve the user's entity IDs through Home Assistant's registries."""

from __future__ import annotations

import asyncio

import voluptuous as vol

from homeassistant.core import ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import codes, virtual
from .const import DOMAIN
from .texts import error


def _integer(value):
    """Reject fractional values instead of silently selecting a different level."""
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        raise vol.Invalid("expected an integer")
    return vol.Coerce(int)(value)


SAVE = vol.Schema({
    vol.Required("name"): cv.string,
    vol.Required("type"): vol.In((*virtual.POWER, "cover", "number")),
    vol.Optional("virtual_device"): cv.entity_id,
    vol.Optional("features"): [dict],
    vol.Optional("remote"): cv.string,
    **{vol.Optional(role): cv.entity_id for role in virtual.BUTTON_ROLES},
    vol.Optional("levels"): vol.All(cv.ensure_list, [cv.entity_id], vol.Length(min=1)),
    vol.Optional("steps"): vol.All(_integer, vol.Range(min=2)),
    vol.Optional("temperature_steps"): vol.All(_integer, vol.Range(min=2)),
    vol.Optional("cycle_presets"): vol.All([_integer], vol.Length(min=1)),
    vol.Optional("min_kelvin"): vol.All(_integer, vol.Range(min=1)),
    vol.Optional("max_kelvin"): vol.All(_integer, vol.Range(min=1)),
    vol.Optional("wrap"): cv.boolean,
    vol.Optional("min"): vol.Coerce(float),
    vol.Optional("max"): vol.Coerce(float),
    vol.Optional("unit"): cv.string,
    vol.Optional("travel_time"): vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False)),
    vol.Optional("power_entity"): cv.entity_id,
    vol.Optional("power_on_state"): vol.In(("on", "off")),
    vol.Optional("restore_state"): cv.boolean,
    vol.Optional("restore_delay"): vol.All(_integer, vol.Range(min=0, max=600000)),
    vol.Optional("ignore_cuts_below"): vol.All(_integer, vol.Range(min=0, max=600000)),
    vol.Optional("delay", default=600): vol.All(_integer, vol.Range(min=0)),
})
DELETE = vol.Schema({vol.Required("entity_id"): cv.entity_id})
SYNC = DELETE.extend({
    vol.Optional("state"): dict,
    vol.Optional("on"): cv.boolean,
    vol.Optional("level"): vol.All(_integer, vol.Range(min=1)),
    vol.Optional("color_temp_kelvin"): vol.All(_integer, vol.Range(min=1)),
    vol.Optional("position"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
})


def _unknown(value):
    return ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_rf_reference",
                                  translation_placeholders={"reference": value})


def _entity(hass, entity_id):
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform != DOMAIN:
        raise _unknown(entity_id)
    hub = hass.data.get(DOMAIN, {}).get(entity.config_entry_id)
    if hub is None:
        raise _unknown(entity_id)
    return hub, entity


def _device(hass, entity_id):
    hub, entity = _entity(hass, entity_id)
    for device in hub.virtual.values():
        if device.uid == entity.unique_id and device.config["type"] == entity.domain:
            return device
    raise _unknown(entity_id)


def _remote(hass, device_id):
    entry = dr.async_get(hass).async_get(device_id)
    if entry:
        for hub in hass.data.get(DOMAIN, {}).values():
            for name in hub.devices():
                if hub.device_ident(name) in entry.identifiers:
                    return hub, name
    raise _unknown(device_id)


def _mapping(hass, data):
    """Every selected button, attachment and edited entity must share a transceiver."""
    hubs = set()
    device = remote = None
    if "virtual_device" in data:
        device = _device(hass, data["virtual_device"])
        hubs.add(device.hub)
    if "remote" in data:
        hub, remote = _remote(hass, data["remote"])
        hubs.add(hub)

    def button(entity_id):
        hub, entity = _entity(hass, entity_id)
        hubs.add(hub)
        if entity.domain == "button":
            for key in codes.buttons(hub.saved):
                if hub.button_uid(key) == entity.unique_id:
                    return key
        raise _unknown(entity_id)

    try:
        config = virtual.service_config(data, button, remote)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise error(hass, "virtual_invalid") from exc
    if len(hubs) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="mixed_transceivers")
    if not hubs:
        raise error(hass, "virtual_invalid")
    return hubs.pop(), config, device.id if device else None


async def _entity_id(device):
    """Adding a platform entity is scheduled. Wait for HA to assign its actual ID."""
    hass = device.hub.hass
    registry = er.async_get(hass)
    kind = device.config["type"]
    if eid := registry.async_get_entity_id(kind, DOMAIN, device.uid):
        return eid
    ready = asyncio.Event()

    @callback
    def changed(event):
        if registry.async_get_entity_id(kind, DOMAIN, device.uid):
            ready.set()

    unsubscribe = hass.bus.async_listen("entity_registry_updated", changed)
    try:
        await asyncio.wait_for(ready.wait(), 10)
    except TimeoutError as exc:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="virtual_registration") from exc
    finally:
        unsubscribe()
    return registry.async_get_entity_id(kind, DOMAIN, device.uid)


async def save(call: ServiceCall):
    hub, config, replacing = _mapping(call.hass, call.data)
    ident = await hub.async_save_virtual(config, replacing)
    if call.return_response:
        return {"id": ident, "entity_id": await _entity_id(hub.virtual_device(ident))}
    return None


async def delete(call: ServiceCall) -> None:
    device = _device(call.hass, call.data["entity_id"])
    await device.hub.async_delete_virtual(device.id)


async def sync(call: ServiceCall) -> None:
    device = _device(call.hass, call.data["entity_id"])
    state = {k: v for k, v in call.data.items() if k != "entity_id"}
    if "state" in state:
        if len(state) != 1:
            raise error(call.hass, "virtual_target")
        await device.sync(state["state"])
        return
    if "color_temp_kelvin" in state:
        temp = virtual.feature(device.config, "color_temp")
        if not temp:
            raise error(call.hass, "virtual_target")
        state["color_temp"] = virtual.temperature_level(temp, state.pop("color_temp_kelvin"))
    await device.sync(state)
