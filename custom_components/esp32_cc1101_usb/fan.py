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
        power = virtual.feature(device.config, "power")
        buttons = virtual.control(power, "set")
        toggle = virtual.control(power, "toggle")
        features = FanEntityFeature(0)
        if toggle or buttons.get("on") or virtual.count(device.config):
            features |= FanEntityFeature.TURN_ON
        if toggle or buttons.get("off"):
            features |= FanEntityFeature.TURN_OFF
        if virtual.count(device.config):
            features |= FanEntityFeature.SET_SPEED
        if virtual.feature(device.config, "direction"):
            features |= FanEntityFeature.DIRECTION
        if virtual.feature(device.config, "oscillation"):
            features |= FanEntityFeature.OSCILLATE
        if preset := virtual.feature(device.config, "preset"):
            self._attr_preset_modes = preset["options"]
            features |= FanEntityFeature.PRESET_MODE
        self._attr_supported_features = features

    @property
    def speed_count(self):
        return virtual.count(self.device.config) or 1

    # Speeds and percentages are converted like every fan in Home Assistant: speed 2 of 3 is 66 %.
    @property
    def percentage(self):
        level = self.device.state.get("speed")
        if self.is_on is False:
            return 0
        return ranged_value_to_percentage((1, self.speed_count), level) if level else None

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        if percentage == 0:
            await self.async_turn_off()
            return
        wanted = {"power": True}
        if percentage is not None:
            wanted["speed"] = math.ceil(percentage_to_ranged_value((1, self.speed_count), percentage))
        if preset_mode is not None:
            wanted["preset"] = preset_mode
        await self.device.send(wanted)

    @property
    def current_direction(self):
        return self.device.state.get("direction")

    async def async_set_direction(self, direction):
        await self.device.send({"direction": direction})

    @property
    def oscillating(self):
        return self.device.state.get("oscillation")

    async def async_oscillate(self, oscillating):
        await self.device.send({"oscillation": oscillating})

    @property
    def preset_mode(self):
        return self.device.state.get("preset")

    async def async_set_preset_mode(self, preset_mode):
        await self.device.send({"preset": preset_mode})

    async def async_set_percentage(self, percentage):
        await self.async_turn_on(percentage=percentage)
