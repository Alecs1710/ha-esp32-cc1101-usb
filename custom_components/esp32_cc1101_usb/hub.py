"""One transceiver and its saved buttons: sending, receiving, learning and keeping Home Assistant's devices in step.

Everything that sends a saved button (its entity, the remote, the actions, the panel) goes through async_send, and
everything that changes one through the methods below. codes.py decides which code that is.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
import copy
from datetime import datetime
import json
import logging
import os
import time
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from . import codes, virtual
from .client import Esp32Cc1101Client
from .const import DOMAIN, LEARN_MIN_RSSI, RX_MODE_LEARN, STORAGE_KEY, STORAGE_VERSION
from .flasher import flash_firmware_sync
from .texts import error, say
from .virtual_device import VirtualDevice

_LOGGER = logging.getLogger(__name__)

# What learning sets on a button; the rest (repeats, send_mode, names) is the user's.
SIGNAL_KEYS = ("type", "code", "codes", "last", "bits", "protocol", "pulse_length", "inverted", "raw", "guess", "unsure")
LEARN_TIMEOUT = 120
LEARN_PRESSES = 4  # 5 are asked for; one may be missed
SAME_PRESS_S = 1.0


class RfHub:
    """A transceiver, its buttons and what it received lately."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: Esp32Cc1101Client) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        self.store: Store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}_{entry.entry_id}")
        self.saved: dict[str, Any] = {}
        self.signals: deque[dict[str, Any]] = deque(maxlen=100)
        self.learning: dict[str, Any] | None = None
        self.add_button: Callable[[str], None] | None = None  # set by the button and sensor platforms
        self.add_sensor: Callable[[str], None] | None = None
        self.button_entities: dict[str, Any] = {}  # by button key
        self.sensor_entities: dict[str, Any] = {}  # by device slug
        self._listeners: list[Callable[[str], None]] = []
        self._signal_id = 0
        self.virtual: dict[str, VirtualDevice] = {}
        self.add_virtual: dict[str, Callable] = {}
        self._sent: dict[str, float] = {}

    # ---------------------------------------------------------------- storage

    async def async_load(self) -> None:
        """Read the saved buttons, and repair those saved by versions before 4.0."""
        self.saved = await self.store.async_load() or {}
        migrated = False
        for ident, old in self.saved.get(virtual.KEY, {}).items():
            config = virtual.migrate(old)
            migrated |= config != old
            self.saved[virtual.KEY][ident] = config
            self.virtual[ident] = VirtualDevice(self, ident, config)
        if migrated:
            await self._save()
        if self.saved.get(codes.FORMAT_KEY) == codes.FORMAT:
            return
        before = copy.deepcopy(self.saved)
        changed = codes.upgrade(self.saved)
        if before:
            await Store(self.hass, STORAGE_VERSION, f"{STORAGE_KEY}_{self.entry.entry_id}_before_4").async_save(before)
        await self._save()
        unsure = [k for k, v in codes.buttons(self.saved).items() if v.get("unsure")]
        for c in changed:
            _LOGGER.warning("Button '%s' is back to the code it was learned with: %X instead of %X", c["key"], c["new"], c["old"])
        text = []
        if changed:
            text.append(say(self.hass, "repaired", buttons="\n".join(f"- {c['key']}" for c in changed)))
        if unsure:
            text.append(say(self.hass, "relearn", buttons=", ".join(unsure)))
        if text:
            persistent_notification.async_create(self.hass, "\n\n".join(text), say(self.hass, "repaired_title"), f"{DOMAIN}_repaired_{self.entry.entry_id}")

    async def _save(self) -> None:
        await self.store.async_save(self.saved)

    async def async_close(self) -> None:
        """Home Assistant unloads the transceiver."""
        for device in self.virtual.values():
            device.close()
        await self.async_stop_learning()
        await self._save()
        await self.client.async_stop()
        self._changed("closed")

    # ---------------------------------------------------------------- telling the panel and the sensors

    @callback
    def listen(self, listener: Callable[[str], None]) -> Callable[[], None]:
        """Calls listener("buttons" | "signals" | "learning" | "status") when that changed, and "closed" at the end."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener) if listener in self._listeners else None

    @callback
    def _changed(self, what: str) -> None:
        for listener in list(self._listeners):
            listener(what)

    def _log(self, direction: str, frame: dict[str, Any], key: str | None) -> None:
        """Keep a signal in the list. A held button is one signal, counted."""
        last = self.signals[-1] if self.signals else None
        now = time.monotonic()
        if last and last["direction"] == direction == "rx" and last["code"] == frame["code"] and last["key"] == key and now - last["at"] < SAME_PRESS_S:
            last |= {"at": now, "count": last["count"] + 1, "rssi": frame.get("rssi")}
        else:
            self._signal_id += 1
            self.signals.append({**frame, "id": self._signal_id, "at": now, "time": datetime.now().astimezone().isoformat(), "direction": direction, "key": key, "count": 1})
        self._changed("signals")

    # ---------------------------------------------------------------- receiving

    @callback
    def handle_client_event(self, data: dict[str, Any]) -> None:
        """Everything the ESP32 reports."""
        if data["type"] not in ("rx_code", "rx_raw"):
            self._changed("status")
            return
        payload = data["payload"]
        frame = {
            "code": codes.to_int(payload.get("code")),
            "bits": payload.get("bits"),
            "protocol": payload.get("protocol"),
            "pulse_length": payload.get("pulse_length"),
            "inverted": bool(payload.get("inv")),
            "raw": payload.get("raw") or "",
            "rssi": payload.get("rssi"),
        }
        if self.learning:
            if frame["rssi"] is None or frame["rssi"] >= self.learning["min_rssi"]:
                self.learning["frames"].append({**frame, "time": time.monotonic()})
                self._changed("learning")
            return
        self._received(frame)

    def _received(self, frame: dict[str, Any]) -> None:
        """Find the button a signal belongs to, and report that it was pressed."""
        code = frame["code"]
        key = codes.match_code(self.saved, code, frame["bits"]) if code is not None else codes.match_raw(self.saved, frame["raw"])
        self._log("rx", frame, key)
        if not key:
            return
        if self.signals[-1]["count"] == 1 and not virtual.echo(self._sent, key, time.monotonic()):
            for device in self.virtual.values():
                device.press(key, received=True)
        button = self.saved[key]
        if code in (button.get("codes") or ()) and button.get("last") != code:
            button["last"] = code  # Home Assistant continues after the remote's last press
            self.store.async_delay_save(lambda: self.saved, 10)
        _LOGGER.debug("Remote button pressed: %s (%s dBm)", key, frame["rssi"])
        self.hass.bus.async_fire(
            f"{DOMAIN}_button_pressed",
            {
                "device": button["device"],
                "command": button["command"],
                "code": code if code is not None else frame["raw"],
                "rssi": frame["rssi"],
                "timestamp": datetime.now().isoformat(),
            },
        )
        sensor = self.sensor_entities.get(codes.slug(button["device"]))
        if sensor:
            sensor.on_button_received(button["command"], frame["rssi"], code if code is not None else frame["raw"])

    # ---------------------------------------------------------------- sending

    def find(self, name: str, device: str | None = None) -> str:
        """The button a name means: "Fan - Light", "Light" (if only one device has it) or its entity id."""
        found = codes.find(self.saved, name, device)
        if not found:
            registry = er.async_get(self.hass)
            for key in codes.buttons(self.saved):
                entity = registry.async_get(registry.async_get_entity_id("button", DOMAIN, self.button_uid(key)) or "")
                if entity and (entity.entity_id == name.strip() or (entity.name or "").lower() == name.strip().lower()):
                    found.append(key)
        if not found:
            raise error(self.hass, "no_button", name=f"{device} - {name}" if device else name)
        if len(found) > 1:
            raise error(self.hass, "which_button", name=name, buttons=", ".join(found))
        return found[0]

    def button(self, key: str) -> dict[str, Any]:
        """A saved button."""
        button = codes.buttons(self.saved).get(key)
        if button is None:
            raise error(self.hass, "no_button", name=key)
        return button

    async def async_send(self, key: str, repeats: int | None = None, mode: str | None = None, code: int | None = None) -> bool:
        """Send a saved button. Returns whether the ESP32 confirmed it. A code can be picked from the button's own."""
        button = self.button(key)
        repeats = repeats or button.get("repeats")
        mode = mode or button.get("send_mode") or ("code" if button.get("code") is not None else "raw")
        if mode == "raw":
            if not button.get("raw"):
                raise error(self.hass, "no_raw", name=key)
            frame = {"code": None, "bits": None, "raw": button["raw"]}
            send = self.client.async_send_raw(button["raw"], repeats)
        else:
            own = codes.own_codes(button)
            code = codes.next_code(button) if code is None else code
            if code is None:
                raise error(self.hass, "no_code", name=key)
            if code not in own:
                raise error(self.hass, "not_its_code", name=key)
            if len(own) > 1:
                button["last"] = code
                self.store.async_delay_save(lambda: self.saved, 10)
            frame = {"code": code, **{k: button.get(k) for k in ("bits", "protocol", "pulse_length", "inverted", "raw")}}
            send = self._send_code(frame, repeats)
        return await self._transmit(key, frame, send)

    async def _transmit(self, key, frame, send):
        # The receiver can report our signal before the send acknowledgement.
        if key:
            self._sent[key] = time.monotonic()
        ok = await send
        if key:
            self._sent[key] = time.monotonic()
            for device in self.virtual.values():
                device.press(key, received=False)
        self._log("tx", frame, key)
        return ok

    async def _send_code(self, frame: dict[str, Any], repeats: int | None = None) -> bool:
        return await self.client.async_send_code(
            frame["code"], frame.get("bits") or 24, frame.get("protocol") or 1, frame.get("pulse_length") or 350, repeats, bool(frame.get("inverted"))
        )

    def signal(self, signal_id: int) -> dict[str, Any]:
        """A signal of the list."""
        found = next((s for s in self.signals if s["id"] == signal_id), None)
        if found is None:
            raise error(self.hass, "no_signal")
        return found

    async def async_send_signal(self, signal_id: int) -> bool:
        """Send a received signal again, exactly as it was."""
        s = self.signal(signal_id)
        send = self._send_code(s) if s["code"] is not None else self.client.async_send_raw(s["raw"])
        frame = {k: s.get(k) for k in ("code", "bits", "protocol", "pulse_length", "inverted", "raw")}
        key = codes.match_code(self.saved, s["code"], s["bits"]) if s["code"] is not None else codes.match_raw(self.saved, s["raw"])
        return await self._transmit(key, frame, send)

    # ---------------------------------------------------------------- learning

    async def async_start_learning(self, min_rssi: int | None = None, replacing: str | None = None, name: str = "") -> None:
        """Collect signals until async_save_learned or async_stop_learning."""
        if replacing:
            self.button(replacing)
        if self.learning:
            self.learning["timer"].cancel()
            previous = self.learning["previous"]
        else:
            previous = {"min_rssi": self.client.min_rssi, "rx_mode": self.client.rx_mode}
        min_rssi = LEARN_MIN_RSSI if min_rssi is None else min_rssi
        timer = self.hass.loop.call_later(LEARN_TIMEOUT, lambda: self.hass.async_create_task(self.async_stop_learning()))
        self.learning = {"frames": [], "min_rssi": min_rssi, "replacing": replacing, "name": name or replacing or "", "previous": previous, "timer": timer}
        try:
            await self.client.async_set_config(min_rssi=min_rssi, rx_mode=RX_MODE_LEARN)
        except Exception:
            timer.cancel()
            self.learning = None
            self.client.min_rssi, self.client.rx_mode = previous["min_rssi"], previous["rx_mode"]
            raise
        self._changed("learning")

    async def async_stop_learning(self) -> None:
        """Back to normal receiving."""
        if not self.learning:
            return
        learning, self.learning = self.learning, None
        learning["timer"].cancel()
        if self.client.connected:
            await self.client.async_set_config(**learning["previous"])
        else:
            self.client.min_rssi, self.client.rx_mode = learning["previous"]["min_rssi"], learning["previous"]["rx_mode"]
        self._changed("learning")

    def heard(self) -> dict[str, Any] | None:
        """What was learned so far (codes.analyse), or None when not learning."""
        return codes.analyse(self.learning["frames"], self.saved, self.learning["replacing"]) if self.learning else None

    async def async_save_learned(self, device: str = "", command: str = "", repeats: int | None = None) -> str:
        """Save what was learned as a new button, or in the button being learned again."""
        heard = self.heard()
        if heard is None:
            raise error(self.hass, "not_learning")
        replacing = self.learning["replacing"]
        if not heard["ok"]:
            raise error(self.hass, "learn_failed", name=replacing or command, reason=self.why(heard))
        key = await self.async_save_button(device, command, heard["button"], repeats, replacing)
        await self.async_stop_learning()
        return key

    def why(self, heard: dict[str, Any]) -> str:
        """Why nothing could be learned."""
        return say(self.hass, heard["reason"], other=heard["other"])

    async def async_learn(self, command: str, device: str | None = None, repeats: int | None = None, min_rssi: int | None = None) -> None:
        """Learn a button without the panel (learn_command): guided by a notification, saved by itself."""
        device = (device or "").strip() or codes.DEFAULT_DEVICE
        name = f"{device} - {command.strip()}"
        existing = next((k for k in codes.buttons(self.saved) if codes.slug(k) == codes.slug(name)), None)
        note = f"{DOMAIN}_learning_{self.entry.entry_id}"
        title = say(self.hass, "learn_title", name=name)
        await self.async_start_learning(min_rssi, existing, name)
        persistent_notification.async_create(self.hass, say(self.hass, "learn_start"), title, note)
        try:
            for _ in range(40):
                await asyncio.sleep(0.5)
                if not self.learning:
                    return
                frames = self.learning["frames"]
                if frames and time.monotonic() - frames[-1]["time"] > 3:
                    heard = self.heard()
                    if heard["ok"] and heard["presses"] >= LEARN_PRESSES:
                        break
            heard = self.heard()
            if heard["ok"]:
                key = await self.async_save_learned(device, command, repeats)
                text = say(self.hass, "learn_done", name=key, codes=", ".join(heard["codes"]) or "raw")
                same = codes.same_code_as(self.saved, key)
                if same:
                    text += "\n\n" + say(self.hass, "same_code", buttons=", ".join(same))
            else:
                text = say(self.hass, "learn_failed", name=name, reason=self.why(heard))
            persistent_notification.async_create(self.hass, text, title, note)
        finally:
            await self.async_stop_learning()

    # ---------------------------------------------------------------- buttons

    def _names(self, device: str, command: str) -> tuple[str, str, str]:
        device, command = device.strip(), command.strip()
        if not device or not command:
            raise error(self.hass, "need_names")
        # One spelling per device: "fan" is the existing "Fan".
        device = next((d for d in self.saved[codes.DEVICES_KEY] if codes.slug(d) == codes.slug(device)), device)
        return device, command, f"{device} - {command}"

    def _check_free(self, key: str, but: str | None = None) -> None:
        if any(codes.slug(k) == codes.slug(key) for k in codes.buttons(self.saved) if k != but):
            raise error(self.hass, "button_exists", name=key)

    async def async_save_button(self, device: str, command: str, signal: dict[str, Any], repeats: int | None = None, replacing: str | None = None) -> str:
        """Save a learned signal as a new button, or replace the signal of an existing one."""
        if replacing:
            key, button = replacing, self.button(replacing)
            for k in (*SIGNAL_KEYS, "send_mode"):
                button.pop(k, None)
        else:
            device, command, key = self._names(device, command)
            self._check_free(key)
            button = self.saved[key] = {"device": device, "command": command}
        button.update({k: signal[k] for k in SIGNAL_KEYS if signal.get(k) is not None})
        if repeats:
            button["repeats"] = int(repeats)
        codes.claim(self.saved, key)
        await self._save()
        if not replacing:
            await self.async_add_device(button["device"])
            if self.add_button:
                self.add_button(key)
        self._buttons_changed()
        return key

    async def async_save_signal(self, signal_id: int, device: str, command: str) -> str:
        """Save a signal of the list as a new button."""
        s = self.signal(signal_id)
        return await self.async_save_button(device, command, {**s, "type": "raw" if s["code"] is None else "code"})

    async def async_add_signal(self, signal_id: int, key: str) -> None:
        """Tell that a signal of the list is another press of a button whose remote changes its code."""
        s, button = self.signal(signal_id), self.button(key)
        if s["code"] is None or button.get("code") is None or s["bits"] != button.get("bits"):
            raise error(self.hass, "different_remote", name=key)
        codes.set_codes(button, [*codes.own_codes(button), s["code"]])
        codes.claim(self.saved, key)
        for old in self.signals:
            if old["code"] == s["code"]:
                old["key"] = key
        await self._save()
        self._buttons_changed()
        self._changed("signals")

    async def async_edit_button(self, key: str, change: dict[str, Any]) -> str:
        """Change a button's device, command, repeats, send_mode or codes. Its entity keeps its id and history."""
        button = self.button(key)
        device, command, new = self._names(change.get("device", button["device"]), change.get("command", button["command"]))
        if device == button["device"] and command == button["command"]:
            new = key
        else:
            self._check_free(new, key)
        if change.get("repeats"):
            button["repeats"] = int(change["repeats"])
        elif "repeats" in change:
            button.pop("repeats", None)
        if change.get("send_mode") in ("code", "raw"):
            button["send_mode"] = change["send_mode"]
        if change.get("codes"):
            own = set(codes.own_codes(button))
            keep = [c for c in change["codes"] if c in own]
            if not keep:
                raise error(self.hass, "not_its_code", name=key)
            if set(keep) != own:
                codes.set_codes(button, keep)
        button |= {"device": device, "command": command}
        if new != key:
            self.saved = {new if k == key else k: v for k, v in self.saved.items()}
            await self.async_add_device(device)
            self._remap_virtual({key: new})
            await self._move_button(key, new)
        await self._save()
        self._buttons_changed()
        return new

    async def async_delete_button(self, key: str) -> None:
        """Delete a button and its entity."""
        self.button(key)
        del self.saved[key]
        self._remap_virtual({key: None})
        entity = self.button_entities.pop(key, None)
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("button", DOMAIN, self.button_uid(key))
        if entity_id:
            registry.async_remove(entity_id)
        elif entity and entity.hass:
            await entity.async_remove(force_remove=True)
        await self._save()
        self._buttons_changed()

    def _buttons_changed(self) -> None:
        for entity in self.button_entities.values():
            if entity.hass:
                entity.async_write_ha_state()
        self._changed("buttons")

    def button_uid(self, key: str) -> str:
        """The unique id of a button's entity."""
        return f"esp32_cc1101_cmd_{self.entry.entry_id}_{codes.slug(key)}"

    def sensor_uid(self, device: str) -> str:
        """The unique id of a device's "last button pressed" sensor."""
        return f"esp32_cc1101_dev_last_btn_{self.entry.entry_id}_{codes.slug(device)}"

    def device_ident(self, device: str) -> tuple[str, str]:
        """A device's identifier in the device registry."""
        return (DOMAIN, f"{self.entry.entry_id}_dev_{codes.slug(device)}")

    async def _rename_entity(self, entities: dict[str, Any], old: str, platform: str, old_uid: str, new_uid: str) -> None:
        """Take an entity out to add it again under its new unique id; the registry keeps its id, name and history."""
        entity = entities.pop(old, None)
        if entity and entity.hass:
            await entity.async_remove()
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id(platform, DOMAIN, old_uid)
        if entity_id and old_uid != new_uid:
            stale = registry.async_get_entity_id(platform, DOMAIN, new_uid)
            if stale:
                registry.async_remove(stale)
            registry.async_update_entity(entity_id, new_unique_id=new_uid)

    async def _move_button(self, old: str, new: str) -> None:
        await self._rename_entity(self.button_entities, old, "button", self.button_uid(old), self.button_uid(new))
        if self.add_button:
            self.add_button(new)

    # ---------------------------------------------------------------- devices

    def devices(self) -> list[str]:
        """All devices, also those without buttons."""
        return sorted(self.saved[codes.DEVICES_KEY], key=str.lower)

    def device(self, name: str) -> str:
        """A device as it is spelled here."""
        found = next((d for d in self.devices() if codes.slug(d) == codes.slug(name.strip())), None)
        if found is None:
            raise error(self.hass, "no_device", name=name)
        return found

    def _registered(self, ident: tuple[str, str]) -> dr.DeviceEntry | None:
        entries = dr.async_entries_for_config_entry(dr.async_get(self.hass), self.entry.entry_id)
        return next((d for d in entries if ident in d.identifiers), None)

    def register_device(self, name: str) -> None:
        """Put a device in Home Assistant's registry, as connected through the transceiver. Entities only point to it."""
        registry = dr.async_get(self.hass)
        device = registry.async_get_or_create(
            config_entry_id=self.entry.entry_id,
            identifiers={self.device_ident(name)},
            name=name,
            manufacturer="ESP32 CC1101 RF",
            model="Learned RF Device",
        )
        if transceiver := self._registered((DOMAIN, self.entry.entry_id)):
            registry.async_update_device(device.id, via_device_id=transceiver.id)

    async def async_add_device(self, name: str) -> None:
        """Make a device if it does not exist yet."""
        if any(codes.slug(d) == codes.slug(name) for d in self.saved[codes.DEVICES_KEY]):
            return
        self.saved[codes.DEVICES_KEY].append(name)
        await self._save()
        self.register_device(name)
        if self.add_sensor:
            self.add_sensor(name)
        self._changed("buttons")

    async def async_rename_device(self, name: str, new: str) -> None:
        """Rename a device and its buttons. Entities keep their ids and history."""
        old, new = self.device(name), new.strip()
        if not new:
            raise error(self.hass, "need_names")
        if new == old:
            return
        if any(codes.slug(d) == codes.slug(new) for d in self.devices() if d != old):
            raise error(self.hass, "device_exists", name=new)
        if entry := self._registered(self.device_ident(old)):
            dr.async_get(self.hass).async_update_device(entry.id, name=new, new_identifiers={self.device_ident(new)})
        self.saved[codes.DEVICES_KEY] = [new if d == old else d for d in self.saved[codes.DEVICES_KEY]]
        moved = {}
        for key, button in codes.buttons(self.saved).items():
            if codes.slug(button["device"]) == codes.slug(old):
                button["device"] = new
                moved[key] = f"{new} - {button['command']}"
        self.saved = {moved.get(k, k): v for k, v in self.saved.items()}
        self._remap_virtual(moved, old, new)
        for key, new_key in moved.items():
            await self._move_button(key, new_key)
        await self._rename_entity(self.sensor_entities, codes.slug(old), "sensor", self.sensor_uid(old), self.sensor_uid(new))
        if self.add_sensor:
            self.add_sensor(new)
        await self._save()
        self._buttons_changed()

    async def async_delete_device(self, name: str, registry: bool = True) -> None:
        """Delete a device and its buttons. registry=False when Home Assistant is already removing it."""
        name = self.device(name)
        for key, button in list(codes.buttons(self.saved).items()):
            if codes.slug(button["device"]) == codes.slug(name):
                await self.async_delete_button(key)
        self.saved[codes.DEVICES_KEY] = [d for d in self.saved[codes.DEVICES_KEY] if d != name]
        self.sensor_entities.pop(codes.slug(name), None)
        for ident, device in list(self.virtual.items()):
            if device.config.get("device") == name:
                config = device.config.copy()
                del config["device"]
                await self._install_virtual(ident, config)
        await self._save()
        if registry and (entry := self._registered(self.device_ident(name))):
            dr.async_get(self.hass).async_remove_device(entry.id)
        self._changed("buttons")

    # ---------------------------------------------------------------- virtual devices

    def virtual_device(self, ident):
        if ident not in self.virtual:
            raise error(self.hass, "virtual_invalid")
        return self.virtual[ident]

    def _remap_virtual(self, changes, old=None, new=None):
        for key, new_key in changes.items():
            sent = self._sent.pop(key, None)
            if sent is not None and new_key:
                self._sent[new_key] = sent
        for device in self.virtual.values():
            config = virtual.remap(device.config, changes)
            if old and config.get("device") == old:
                config["device"] = new
            if config != device.config:
                device.close()
                device.config = self.saved[virtual.KEY][device.id] = config
                device.update({} if device.broken else device.current())

    async def _remove_virtual(self, device, keep_registry=False, remove_device=True):
        device.close()
        entity, device.entity = device.entity, None
        if entity and entity.hass:
            await entity.async_remove()
        if not keep_registry:
            registry = er.async_get(self.hass)
            eid = registry.async_get_entity_id(device.config["type"], DOMAIN, device.uid)
            if eid:
                registry.async_remove(eid)
            if remove_device and "device" not in device.config and (own := self._registered((DOMAIN, device.uid))):
                dr.async_get(self.hass).async_remove_device(own.id)

    async def _install_virtual(self, ident, config):
        kind = config["type"]
        device = self.virtual.get(ident)
        if device:
            same = device.config["type"] == kind
            state = device.current()
            await self._remove_virtual(device, keep_registry=same)
            if (config.get("mains") or {}).get("entity") != (device.config.get("mains") or {}).get("entity"):
                device.before = device._cut = None
            device.config = config
            try:
                device.state = virtual.checked(config, state) if same else {}
            except ValueError:
                device.state = {}
        else:
            device = self.virtual[ident] = VirtualDevice(self, ident, config)
        self.saved.setdefault(virtual.KEY, {})[ident] = config
        if kind in self.add_virtual:
            self.add_virtual[kind](device)
        self._changed("virtual")

    async def async_save_virtual(self, config, replacing_id=None):
        try:
            config = virtual.migrate(config)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise error(self.hass, "virtual_invalid") from exc
        if not virtual.valid(config, codes.buttons(self.saved), self.devices()):
            raise error(self.hass, "virtual_invalid")
        config["name"] = config["name"].strip()
        ident = replacing_id or codes.slug(config["name"])
        if replacing_id is not None:
            self.virtual_device(replacing_id)
        if any(other.id != replacing_id and (other.id == ident or codes.slug(other.config["name"]) == codes.slug(config["name"]))
               for other in self.virtual.values()):
            raise error(self.hass, "virtual_exists")
        await self._install_virtual(ident, config)
        await self._save()
        return ident

    async def async_delete_virtual(self, ident, remove_device=True):
        device = self.virtual_device(ident)
        del self.virtual[ident], self.saved[virtual.KEY][ident]
        await self._remove_virtual(device, remove_device=remove_device)
        await self._save()
        self._changed("virtual")

    # ---------------------------------------------------------------- export and import

    def export(self, what: str = "complete") -> str:
        """A file to keep or import elsewhere: the remotes with their buttons, the virtual devices, or both."""
        data: dict[str, Any] = {"version": 2, "exported_at": datetime.now().isoformat(timespec="seconds")}
        if what != "virtual":
            data |= {"devices": self.devices(), "buttons": codes.buttons(self.saved)}
        if what != "buttons":
            data["virtual"] = self.saved.get(virtual.KEY, {})
        return json.dumps(data, indent=2, ensure_ascii=False)

    def _read_export(self, text: str) -> tuple[dict[str, Any] | None, list[str], dict[str, Any] | None]:
        """The buttons, remotes and virtual devices of an export. Buttons or virtual devices are None if the file is
        not about them, which is not the same as having none."""
        try:
            data = json.loads(text)
            ours = "buttons" in data or data.get("version") == 2
            about = "buttons" in data if ours else True
            found = data.get("buttons", {}) if ours else data
            new = {k.strip(): v for k, v in found.items() if isinstance(v, (dict, str)) and k.strip() and not k.startswith("__")}
            new[codes.DEVICES_KEY] = list(data.get("devices") or data.get(codes.DEVICES_KEY) or [])
            if data.get("version") == 2:
                new[codes.FORMAT_KEY] = codes.FORMAT
            codes.upgrade(new)
            devices = data.get("virtual") if ours else data.get(virtual.KEY)
            if devices is not None:
                devices = {i: virtual.migrate(c) for i, c in devices.items()}
        except (ValueError, AttributeError, TypeError, KeyError) as e:
            raise error(self.hass, "bad_import") from e
        usable = {k: v for k, v in codes.buttons(new).items() if codes.own_codes(v) or v.get("raw")}
        remotes = new[codes.DEVICES_KEY]
        if not usable and not devices:
            raise error(self.hass, "bad_import")
        known = usable
        if devices and not about:
            # Only virtual devices: they use the buttons that are here. One that is not here has to be chosen again.
            known, remotes_here = codes.buttons(self.saved), {codes.slug(d): d for d in self.devices()}
            here = {codes.slug(k): k for k in known}
            for ident, config in devices.items():
                names = [obj[field] for obj, field in virtual.references(config)]
                config = virtual.remap(config, {k: here.get(codes.slug(k)) for k in names if isinstance(k, str)})
                if "device" in config:
                    config["device"] = remotes_here.get(codes.slug(str(config["device"])))
                    if config["device"] is None:
                        del config["device"]
                devices[ident] = config
            remotes = []
        for ident, config in (devices or {}).items():
            if not ident.strip() or not virtual.valid(config, known, remotes if about else self.devices(), allow_missing=True):
                raise error(self.hass, "bad_import")
        return (usable if about else None), remotes, devices

    def import_preview(self, text: str, replace: bool = False) -> dict[str, Any]:
        """What importing this would do, by name: {"buttons": {"new", "replaced", "deleted"}, "virtual": {the same and
        "missing": those with a button that is not here}}. Only the kinds that are in the file."""
        buttons, _, devices = self._read_export(text)
        out: dict[str, Any] = {}
        if buttons is not None:
            here, there = {codes.slug(k): k for k in codes.buttons(self.saved)}, {codes.slug(k) for k in buttons}
            out["buttons"] = {
                "new": [k for k in buttons if codes.slug(k) not in here],
                "replaced": [here[codes.slug(k)] for k in buttons if codes.slug(k) in here],
                "deleted": [k for slug, k in here.items() if slug not in there] if replace else [],
            }
        if devices is not None:
            out["virtual"] = {
                "new": [c["name"] for i, c in devices.items() if i not in self.virtual],
                "replaced": [self.virtual[i].config["name"] for i in devices if i in self.virtual],
                "deleted": [v.config["name"] for i, v in self.virtual.items() if i not in devices] if replace else [],
                "missing": [c["name"] for c in devices.values() if virtual.broken(c)],
            }
        return out

    async def async_import(self, text: str, replace: bool = False) -> dict[str, int]:
        """Add what is in an export. Buttons with the same name are replaced, and their entities stay. With replace,
        what is not in the export is deleted, but only of the kinds the export is about. Returns how many of each."""
        buttons, remotes, devices = self._read_export(text)
        if replace and devices is not None:
            for ident in self.virtual.keys() - devices.keys():
                await self.async_delete_virtual(ident)
        if replace and buttons is not None:
            keep = {codes.slug(d) for d in remotes}, {codes.slug(k) for k in buttons}
            for device in self.devices():
                if codes.slug(device) not in keep[0]:
                    await self.async_delete_device(device)
            for key in list(codes.buttons(self.saved)):
                if codes.slug(key) not in keep[1]:
                    await self.async_delete_button(key)
        for device in remotes:
            await self.async_add_device(device)
        renamed = {}
        for key, button in (buttons or {}).items():
            existing = next((k for k in codes.buttons(self.saved) if codes.slug(k) == codes.slug(key)), None)
            if existing:
                button |= {k: self.saved[existing][k] for k in ("device", "command")}
            renamed[key] = existing or key
            self.saved[existing or key] = button
            if not existing and self.add_button:
                self.add_button(key)
        for ident, config in (devices or {}).items():
            config = virtual.remap(config, renamed)
            if "device" in config:
                config["device"] = self.device(config["device"])
            await self._install_virtual(ident, config)
        await self._save()
        self._buttons_changed()
        return {"buttons": len(buttons or {}), "virtual": len(devices or {})}

    # ---------------------------------------------------------------- firmware

    async def async_flash(self, path: str, progress: Callable[[str], None] | None = None) -> None:
        """Install a firmware file on the ESP32, and connect again."""
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        await self.async_stop_learning()
        await self.client.async_enter_bootloader()
        await self.client.async_stop()
        try:
            await self.hass.async_add_executor_job(flash_firmware_sync, self.client.port, path, 460800, progress)
            await asyncio.sleep(2)  # until the ESP32 has started again
        finally:
            await self.client.async_start()
