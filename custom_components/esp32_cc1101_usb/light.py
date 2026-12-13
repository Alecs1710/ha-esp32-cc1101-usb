"""Virtual RF light entities."""

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_COLOR_TEMP_KELVIN, ColorMode, LightEntity

from . import virtual
from .virtual_entity import VirtualPower, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "light", VirtualLight)


class VirtualLight(VirtualPower, LightEntity):
    def __init__(self, device):
        super().__init__(device)
        if temp := device.config.get("temperature"):
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_min_color_temp_kelvin, self._attr_max_color_temp_kelvin = virtual.kelvin_bounds(temp)
        else:
            self._attr_color_mode = ColorMode.BRIGHTNESS if "level" in device.config else ColorMode.ONOFF
        self._attr_supported_color_modes = {self._attr_color_mode}

    @property
    def brightness(self):
        return self.output(255)

    @property
    def color_temp_kelvin(self):
        level = self.device.state.get("temp")
        return virtual.kelvin(self.device.config["temperature"], level) if level else None

    async def async_turn_on(self, **kwargs):
        config = self.device.config
        wanted = {"on": True}
        if ATTR_BRIGHTNESS in kwargs:
            if not kwargs[ATTR_BRIGHTNESS]:
                await self.async_turn_off()
                return
            if "level" in config:
                wanted["level"] = max(1, round(kwargs[ATTR_BRIGHTNESS] * virtual.count(config) / 255))
        if ATTR_COLOR_TEMP_KELVIN in kwargs and "temperature" in config:
            wanted["temp"] = virtual.temperature_level(config["temperature"], kwargs[ATTR_COLOR_TEMP_KELVIN])
        await self.device.send(wanted)
