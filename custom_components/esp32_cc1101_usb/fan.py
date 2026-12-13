"""Virtual RF fan entities."""

from homeassistant.components.fan import FanEntity, FanEntityFeature

from . import virtual
from .virtual_entity import VirtualPower, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "fan", VirtualFan)


class VirtualFan(VirtualPower, FanEntity):
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, device):
        super().__init__(device)
        power = device.config.get("power", {})
        features = FanEntityFeature(0)
        if power.get("toggle") or power.get("on") or "level" in device.config:
            features |= FanEntityFeature.TURN_ON
        if power.get("toggle") or power.get("off"):
            features |= FanEntityFeature.TURN_OFF
        if "level" in device.config:
            features |= FanEntityFeature.SET_SPEED
        self._attr_supported_features = features

    @property
    def speed_count(self):
        return virtual.count(self.device.config) or 1

    @property
    def percentage(self):
        return 0 if self.is_on is False else self.output(100)

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        if percentage is None:
            await super().async_turn_on()
        else:
            await self.async_set_percentage(percentage)

    async def async_set_percentage(self, percentage):
        await self.set_output(percentage, 100)
