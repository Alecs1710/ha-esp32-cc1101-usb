"""Live estimates and serialized targets, shared by the panel and entities."""

import asyncio
import logging
import time

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

from . import virtual
from .texts import error

_LOGGER = logging.getLogger(__name__)


class VirtualDevice:
    def __init__(self, hub, ident, config):
        self.hub = hub
        self.id = ident
        self.config = config
        self.uid = f"esp32_cc1101_virtual_{hub.entry.entry_id}_{ident}"
        self.state = {}
        self.entity = None
        self._lock = asyncio.Lock()
        self._cancel = asyncio.Event()
        self._timer = None
        self.before = None  # the estimate from before its power was cut, only while it is cut
        self._cut = None  # when that was, and the estimate at that moment
        self._restoring = None
        self._restore_timer = None

    @property
    def broken(self):
        return virtual.broken(self.config)

    def overview(self):
        return {"id": self.id, "name": self.config["name"], "type": self.config["type"],
                "config": self.config, "state": self.current(), "broken": self.broken}

    def current(self):
        return virtual.estimate(self.config, self.state, time.monotonic())

    def close(self):
        self._cancel.set()
        self._stop_restoring()
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _tick(self):
        self.update(self.current())

    def update(self, state):
        self.state = state
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if state.get("moving"):
            remaining = 100 - state["position"] if state["moving"] > 0 else state["position"]
            delay = remaining * virtual.cover(self.config)["travel_s"] / 100
            self._timer = self.hub.hass.loop.call_later(min(1, delay), self._tick)
        if self.entity and self.entity.hass and self.entity.entity_id:
            self.entity.async_write_ha_state()
        self.hub._changed("virtual")

    def press(self, key, received):
        if self.broken or self.before is not None:  # without power it hears nothing
            return
        state = virtual.pressed(self.config, self.state, key, time.monotonic())
        if state is not self.state:
            if received:
                self._cancel.set()
                self._stop_restoring()
            self.update(state)

    # A switch that cuts the power of the device. Without power it is off, and it starts again in a state of its own.
    @callback
    def watch_power(self):
        entity = self.config["mains"]["entity"]
        self._power_changed(self.hub.hass.states.get(entity))

        @callback
        def changed(event):
            self._power_changed(event.data["new_state"])

        return async_track_state_change_event(self.hub.hass, [entity], changed)

    @callback
    def _power_changed(self, state):
        """Only on and off count: a switch that is unavailable for a moment says nothing about the power."""
        if state is None or state.state not in ("on", "off") or (state.state == "off") == (self.before is not None):
            return
        self._cancel.set()
        if state.state == "off":
            # Cut again before everything was put back: that is still what has to come back.
            now, pending = self.current(), self._restoring
            self._stop_restoring()
            self.before = pending or now
            self._cut = (time.monotonic(), now, pending)
            self.update(virtual.powered(self.config, now, False))
            return
        mains, before, cut = self.config["mains"], self.before, self._cut
        self.before = self._cut = None
        if cut and time.monotonic() - cut[0] < mains["ignore_ms"] / 1000:
            # Too short for the device to notice: it is still as it was, with what was still to be put back.
            _, state_now, self._restoring = cut
        else:
            state_now, self._restoring = virtual.powered(self.config, self.state, True), virtual.reapply(self.config, before)
        if self._restoring:
            self._restore_timer = self.hub.hass.loop.call_later(mains["delay_ms"] / 1000, self._restore)
        self.update(state_now)

    def _stop_restoring(self):
        self._restoring = None
        if self._restore_timer:
            self._restore_timer.cancel()
            self._restore_timer = None

    @callback
    def _restore(self):
        self._restore_timer = None
        self.hub.entry.async_create_background_task(self.hub.hass, self._reapply(self._restoring), f"{self.uid} power")

    async def _reapply(self, target):
        try:
            await self._send(target)
        except HomeAssistantError as exc:
            _LOGGER.warning("%s could not be put back as it was before its power was cut: %s", self.config["name"], exc)
        finally:
            if self._restoring is target:
                self._restoring = None

    async def sync(self, state):
        try:
            state = virtual.checked(self.config, state)
        except ValueError as exc:
            raise error(self.hub.hass, "virtual_target") from exc
        self._cancel.set()
        self._stop_restoring()
        async with self._lock:
            self.update(state if self.config["type"] == "cover" else self.state | state)

    async def send(self, wanted):
        self._stop_restoring()
        await self._send(wanted)

    async def _send(self, wanted):
        """Wake a sleeping sequence, but let any in-flight transmission finish."""
        self._cancel.set()
        cancel = self._cancel = asyncio.Event()
        async with self._lock:
            if cancel.is_set() or self.before is not None:  # without power it would not hear it
                return
            config = self.config
            if self.broken:
                raise error(self.hub.hass, "virtual_invalid")
            try:
                presses = virtual.plan(config, self.current(), wanted)
            except ValueError as exc:
                raise error(self.hub.hass, "virtual_target") from exc
            for i, key in enumerate(presses):
                if i:
                    delay = config.get("delay_ms", 600) / 1000
                    if config["type"] == "cover":
                        delay = abs(wanted["position"] - self.current()["position"]) * virtual.cover(config)["travel_s"] / 100
                    try:
                        await asyncio.wait_for(cancel.wait(), delay)
                    except TimeoutError:
                        pass
                if cancel.is_set():
                    return
                await self.hub.async_send(key)
