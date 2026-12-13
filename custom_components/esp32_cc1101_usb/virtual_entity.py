"""Shared setup and restoration of assumed RF entities."""

from homeassistant.core import callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.restore_state import RestoreEntity

from . import virtual
from .const import DOMAIN


def setup_virtual(hass, entry, add_entities, kind, cls):
    hub = hass.data[DOMAIN][entry.entry_id]

    @callback
    def add(device):
        device.entity = cls(device)
        add_entities([device.entity])

    hub.add_virtual[kind] = add
    for device in hub.virtual.values():
        if device.config["type"] == kind:
            add(device)


class VirtualEntity(RestoreEntity):
    _attr_assumed_state = True
    _attr_should_poll = False

    def __init__(self, device):
        self.device = device
        config = device.config
        self._attr_unique_id = device.uid
        self._attr_name = config["name"]
        if "device" in config:
            self._attr_device_info = DeviceInfo(identifiers={device.hub.device_ident(config["device"])})
        else:
            self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device.uid)}, name=config["name"])

    @property
    def available(self):
        return not self.device.broken

    @property
    def extra_state_attributes(self):
        return {"rf_estimate": {k: v for k, v in self.device.state.items() if k in ("on", "position", "level", "temp")}}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and not self.device.state:
            try:
                self.device.update(virtual.checked(self.device.config, last.attributes.get("rf_estimate")))
            except ValueError:
                pass

    async def async_will_remove_from_hass(self):
        self.device.close()
        await super().async_will_remove_from_hass()


class VirtualPower(VirtualEntity):
    @property
    def is_on(self):
        return self.device.state.get("on")

    async def async_turn_on(self, **kwargs):
        await self.device.send({"on": True})

    async def async_turn_off(self, **kwargs):
        await self.device.send({"on": False})

    def output(self, maximum):
        level = self.device.state.get("level")
        return max(1, round(level * maximum / virtual.count(self.device.config))) if level else None

    async def set_output(self, value, maximum):
        if not value:
            await self.async_turn_off()
        else:
            await self.device.send({"level": max(1, round(value * virtual.count(self.device.config) / maximum))})
