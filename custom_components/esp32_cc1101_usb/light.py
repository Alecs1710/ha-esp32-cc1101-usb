"""Virtual RF light entities."""

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_COLOR_TEMP_KELVIN, ATTR_EFFECT, ColorMode, LightEntity, LightEntityFeature

from . import virtual
from .virtual_entity import VirtualPower, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "light", VirtualLight)


class VirtualLight(VirtualPower, LightEntity):
    def __init__(self, device):
        super().__init__(device)
        if temp := virtual.feature(device.config, "color_temp"):
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_min_color_temp_kelvin, self._attr_max_color_temp_kelvin = temp["min"], temp["max"]
        else:
            self._attr_color_mode = ColorMode.BRIGHTNESS if virtual.count(device.config) else ColorMode.ONOFF
        if effect := virtual.feature(device.config, "effect"):
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = effect["options"]
        self._attr_supported_color_modes = {self._attr_color_mode}

    @property
    def effect(self):
        return self.device.state.get("effect")

    @property
    def brightness(self):
        return self.output(255)

    @property
    def color_temp_kelvin(self):
        level = self.device.state.get("color_temp")
        return virtual.kelvin(virtual.feature(self.device.config, "color_temp"), level) if level else None

    async def async_turn_on(self, **kwargs):
        config = self.device.config
        wanted = {"power": True}
        if ATTR_BRIGHTNESS in kwargs:
            if not kwargs[ATTR_BRIGHTNESS]:
                await self.async_turn_off()
                return
            if virtual.count(config):
                wanted["brightness"] = max(1, round(kwargs[ATTR_BRIGHTNESS] * virtual.count(config) / 255))
        if ATTR_COLOR_TEMP_KELVIN in kwargs and (temp := virtual.feature(config, "color_temp")):
            wanted["color_temp"] = virtual.temperature_level(temp, kwargs[ATTR_COLOR_TEMP_KELVIN])
        if ATTR_EFFECT in kwargs:
            wanted["effect"] = kwargs[ATTR_EFFECT]
        await self.device.send(wanted)
