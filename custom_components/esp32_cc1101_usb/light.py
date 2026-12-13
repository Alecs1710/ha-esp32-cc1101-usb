"""Virtual RF light entities."""

from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity

from .virtual_entity import VirtualPower, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "light", VirtualLight)


class VirtualLight(VirtualPower, LightEntity):
    def __init__(self, device):
        super().__init__(device)
        self._attr_color_mode = ColorMode.BRIGHTNESS if "level" in device.config else ColorMode.ONOFF
        self._attr_supported_color_modes = {self._attr_color_mode}

    @property
    def brightness(self):
        return self.output(255)

    async def async_turn_on(self, **kwargs):
        if ATTR_BRIGHTNESS in kwargs:
            await self.set_output(kwargs[ATTR_BRIGHTNESS], 255)
        else:
            await super().async_turn_on()
