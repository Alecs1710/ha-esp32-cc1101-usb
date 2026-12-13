"""Virtual RF fan entities."""

import math

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.util.percentage import percentage_to_ranged_value, ranged_value_to_percentage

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

    # Speeds and percentages are converted like every fan in Home Assistant: speed 2 of 3 is 66 %.
    @property
    def percentage(self):
        level = self.device.state.get("level")
        if self.is_on is False:
            return 0
        return ranged_value_to_percentage((1, self.speed_count), level) if level else None

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        if percentage is None:
            await super().async_turn_on()
        else:
            await self.async_set_percentage(percentage)

    async def async_set_percentage(self, percentage):
        if not percentage:
            await self.async_turn_off()
        else:
            await self.device.send({"level": math.ceil(percentage_to_ranged_value((1, self.speed_count), percentage))})
