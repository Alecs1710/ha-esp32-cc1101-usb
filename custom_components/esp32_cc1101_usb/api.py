"""The websocket commands of the sidebar panel (frontend/rf-remotes-panel.js). For administrators only.

Every command takes an optional entry_id, for when there is more than one transceiver. Codes go to the panel as
text ("0x5A3C4F43"): JavaScript cannot hold a 64-bit number.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import codes
from .client import serial_ports
from .config_flow import current_settings, settings_fields, settings_schema, split_settings
from .const import CONF_PORT, DOMAIN, EXPORTS, FIRMWARE_VERSION
from .hub import RfHub
from .texts import error

# ---------------------------------------------------------------- what the panel shows


def _status(hub: RfHub) -> dict[str, Any]:
    client = hub.client
    return {
        "connected": client.connected,
        "chip": client.chip_detected,
        "port": client.port,
        "firmware": None if client.version in ("Unknown", "None", "") else client.version,
        "firmware_latest": FIRMWARE_VERSION,
        "update_entity": er.async_get(hub.hass).async_get_entity_id("update", DOMAIN, f"{hub.entry.entry_id}_firmware_update"),
    }


def _button(hub: RfHub, key: str, button: dict[str, Any]) -> dict[str, Any]:
    bits = button.get("bits")
    return {
        "key": key,
        "name": button["command"],
        "entity_id": er.async_get(hub.hass).async_get_entity_id("button", DOMAIN, hub.button_uid(key)),
        "codes": [codes.hex_code(c, bits) for c in codes.own_codes(button)],
        "bits": bits,
        "protocol": button.get("protocol"),
        "pulse_length": button.get("pulse_length"),
        "repeats": button.get("repeats"),
        "send_mode": button.get("send_mode") or ("raw" if button.get("code") is None else "code"),
        "recording": len(codes.pulses(button.get("raw"))),
        "unsure": bool(button.get("unsure")),
        "same": codes.same_code_as(hub.saved, key),
    }


def _devices(hub: RfHub) -> list[dict[str, Any]]:
    everyone = codes.buttons(hub.saved)
    out = []
    for name in hub.devices():
        mine = [_button(hub, k, v) for k, v in everyone.items() if codes.slug(v["device"]) == codes.slug(name)]
        out.append({"name": name, "buttons": sorted(mine, key=lambda b: b["name"].lower())})
    return out


def signal(hub: RfHub, s: dict[str, Any]) -> dict[str, Any]:
    """A received or sent signal. "similar" is the button it could be another press of, if it is not known."""
    unknown = s["key"] is None and s["code"] is not None
    return {
        **{k: s.get(k) for k in ("id", "time", "direction", "key", "count", "bits", "protocol", "rssi")},
        "code": codes.hex_code(s["code"], s.get("bits")),
        "pulses": len(codes.pulses(s.get("raw"))),
        "similar": codes.similar(hub.saved, s["code"], s.get("bits")) if unknown else None,
    }


def _learning(hub: RfHub) -> dict[str, Any] | None:
    heard = hub.heard()
    if heard is None:
        return None
    button, replacing = heard.pop("button"), hub.learning["replacing"]
    same = codes.same_code_as({**hub.saved, "": button}, "") if button else []
    return {
        **heard,
        "why": None if heard["ok"] else hub.why(heard),
        "rolling": bool(button and len(codes.own_codes(button)) > 1),
        "recording": bool(button and button["type"] == "raw"),
        "same": [k for k in same if k != replacing],  # then the wrong button was pressed, now or when learning those
        "min_rssi": hub.learning["min_rssi"],
    }


async def _get(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {
        "entry_id": hub.entry.entry_id,
        "transceivers": [{"id": h.entry.entry_id, "name": h.entry.title} for h in hub.hass.data[DOMAIN].values()],
        "status": _status(hub),
        "devices": _devices(hub),
        "virtual": [device.overview() for device in hub.virtual.values()],
        "signals": [signal(hub, s) for s in reversed(hub.signals)],
        "learning": _learning(hub),
    }


# ---------------------------------------------------------------- commands


def _hub(hass: HomeAssistant, msg: dict[str, Any]) -> RfHub:
    hubs = hass.data.get(DOMAIN, {})
    hub = hubs.get(msg.get("entry_id")) or next(iter(hubs.values()), None)
    if hub is None:
        raise error(hass, "no_transceiver")
    return hub


async def _send(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {"confirmed": await hub.async_send(msg["key"], msg.get("repeats"), msg.get("mode"), codes.to_int(msg.get("code")))}


async def _signal_send(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {"confirmed": await hub.async_send_signal(msg["signal"])}


async def _signal_save(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {"key": await hub.async_save_signal(msg["signal"], msg["device"], msg["name"])}


async def _signal_add(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.async_add_signal(msg["signal"], msg["key"])


async def _learn_start(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any] | None:
    await hub.async_start_learning(msg.get("min_rssi"), msg.get("key"))
    return _learning(hub)


async def _learn_stop(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.async_stop_learning()


async def _learn_save(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {"key": await hub.async_save_learned(msg.get("device", ""), msg.get("name", ""))}


async def _button_edit(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    change = {k: msg[k] for k in ("device", "repeats", "send_mode") if k in msg}
    if "name" in msg:
        change["command"] = msg["name"]
    if "codes" in msg:
        change["codes"] = [codes.to_int(c) for c in msg["codes"]]
    return {"key": await hub.async_edit_button(msg["key"], change)}


async def _button_delete(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.async_delete_button(msg["key"])


async def _device_rename(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.async_rename_device(msg["device"], msg["name"])


async def _device_delete(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.async_delete_device(msg["device"])


async def _virtual_save(hub, msg):
    return {"id": await hub.async_save_virtual(msg["config"], msg.get("replacing_id"))}


async def _virtual_delete(hub, msg):
    await hub.async_delete_virtual(msg["virtual_id"])


async def _virtual_sync(hub, msg):
    await hub.virtual_device(msg["virtual_id"]).sync(msg["state"])


async def _virtual_send(hub, msg):
    await hub.virtual_device(msg["virtual_id"]).send(msg["state"])


async def _export(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return {"content": hub.export(msg["what"])}


async def _import(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return await hub.async_import(msg["content"], msg["replace"])


async def _import_preview(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    return hub.import_preview(msg["content"], msg["replace"])


async def _radio_get(hub: RfHub, msg: dict[str, Any]) -> dict[str, Any]:
    settings = current_settings(hub.entry)
    fields = settings_fields(settings, await hub.hass.async_add_executor_job(serial_ports))
    return {"schema": [{"name": name, "required": True, "default": settings[name], **field.serialize()} for name, field in fields.items()]}


async def _radio_set(hub: RfHub, msg: dict[str, Any]) -> None:
    schema = settings_schema(current_settings(hub.entry), {})
    port, options = split_settings(schema(msg["settings"]))
    hub.hass.config_entries.async_update_entry(hub.entry, data={**hub.entry.data, CONF_PORT: port}, options=options)


async def _radio_reset(hub: RfHub, msg: dict[str, Any]) -> None:
    await hub.client.async_reset()


_COMMANDS: dict[str, tuple[Callable[[RfHub, dict[str, Any]], Awaitable[Any]], dict[Any, Any]]] = {
    "get": (_get, {}),
    "virtual/save": (_virtual_save, {vol.Required("config"): dict, vol.Optional("replacing_id"): str}),
    "virtual/delete": (_virtual_delete, {vol.Required("virtual_id"): str}),
    "virtual/set_state": (_virtual_sync, {vol.Required("virtual_id"): str, vol.Required("state"): dict}),
    "virtual/send": (_virtual_send, {vol.Required("virtual_id"): str, vol.Required("state"): dict}),
    "send": (_send, {
        vol.Required("key"): str,
        vol.Optional("repeats"): vol.All(int, vol.Range(min=1, max=100)),
        vol.Optional("mode"): vol.In(["code", "raw"]),
        vol.Optional("code"): str,
    }),
    "signal/send": (_signal_send, {vol.Required("signal"): int}),
    "signal/save": (_signal_save, {vol.Required("signal"): int, vol.Required("device"): str, vol.Required("name"): str}),
    "signal/add": (_signal_add, {vol.Required("signal"): int, vol.Required("key"): str}),
    "learn/start": (_learn_start, {vol.Optional("key"): str, vol.Optional("min_rssi"): vol.All(vol.Coerce(int), vol.Range(min=-110, max=0))}),
    "learn/stop": (_learn_stop, {}),
    "learn/save": (_learn_save, {vol.Optional("device"): str, vol.Optional("name"): str}),
    "button/edit": (_button_edit, {
        vol.Required("key"): str,
        vol.Optional("name"): str,
        vol.Optional("device"): str,
        vol.Optional("repeats"): vol.Any(None, vol.All(vol.Coerce(int), vol.Range(min=1, max=100))),
        vol.Optional("send_mode"): vol.In(["code", "raw"]),
        vol.Optional("codes"): [str],
    }),
    "button/delete": (_button_delete, {vol.Required("key"): str}),
    "device/rename": (_device_rename, {vol.Required("device"): str, vol.Required("name"): str}),
    "device/delete": (_device_delete, {vol.Required("device"): str}),
    "export": (_export, {vol.Optional("what", default="complete"): vol.In(EXPORTS)}),
    "import": (_import, {vol.Required("content"): str, vol.Optional("replace", default=False): bool}),
    "import/preview": (_import_preview, {vol.Required("content"): str, vol.Optional("replace", default=False): bool}),
    "radio/get": (_radio_get, {}),
    "radio/set": (_radio_set, {vol.Required("settings"): dict}),
    "radio/reset": (_radio_reset, {}),
}


def _handler(run: Callable[[RfHub, dict[str, Any]], Awaitable[Any]]) -> websocket_api.WebSocketCommandHandler:
    @websocket_api.require_admin
    @websocket_api.async_response
    async def handle(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        try:
            result = await run(_hub(hass, msg), msg)
        except HomeAssistantError as e:  # told to the person, who can do something about it; not for the log
            connection.send_error(msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, str(e))
        else:
            connection.send_result(msg["id"], result)

    return handle


@websocket_api.require_admin
@callback
def _subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Tell the panel what changed: the newest signal, the learning or status as it is now, or that buttons changed."""
    hub = _hub(hass, msg)

    @callback
    def changed(what: str) -> None:
        data = None
        if what == "signals" and hub.signals:
            data = signal(hub, hub.signals[-1])
        elif what == "virtual":
            data = [device.overview() for device in hub.virtual.values()]
        elif what == "learning":
            data = _learning(hub)
        elif what == "status":
            data = _status(hub)
        connection.send_message(websocket_api.event_message(msg["id"], {"what": what, "data": data}))

    connection.subscriptions[msg["id"]] = hub.listen(changed)
    connection.send_result(msg["id"])


@callback
def register(hass: HomeAssistant) -> None:
    """Make the commands available."""
    def add(name: str, handler: websocket_api.WebSocketCommandHandler, fields: dict[Any, Any]) -> None:
        command = f"{DOMAIN}/{name}"
        schema = websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend({vol.Required("type"): command, vol.Optional("entry_id"): str, **fields})
        websocket_api.async_register_command(hass, command, handler, schema)

    for name, (run, fields) in _COMMANDS.items():
        add(name, _handler(run), fields)
    add("subscribe", _subscribe, {})
