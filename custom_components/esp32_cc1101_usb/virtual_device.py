"""Live estimates and serialized targets, shared by the panel and entities."""

import asyncio
import time

from . import virtual
from .texts import error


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
        if self.broken:
            return
        state = virtual.pressed(self.config, self.state, key, time.monotonic())
        if state is not self.state:
            if received:
                self._cancel.set()
            self.update(state)

    async def sync(self, state):
        try:
            state = virtual.checked(self.config, state)
        except ValueError as exc:
            raise error(self.hub.hass, "virtual_target") from exc
        self._cancel.set()
        async with self._lock:
            self.update(state if self.config["type"] == "cover" else self.state | state)

    async def send(self, wanted):
        """Wake a sleeping sequence, but let any in-flight transmission finish."""
        self._cancel.set()
        cancel = self._cancel = asyncio.Event()
        async with self._lock:
            if cancel.is_set():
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
