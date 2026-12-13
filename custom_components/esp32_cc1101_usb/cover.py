"""Virtual RF cover entities."""

from homeassistant.components.cover import ATTR_POSITION, CoverEntity, CoverEntityFeature

from . import virtual
from .virtual_entity import VirtualEntity, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "cover", VirtualCover)


class VirtualCover(VirtualEntity, CoverEntity):
    def __init__(self, device):
        super().__init__(device)
        features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
        if virtual.cover(device.config).get("stop"):
            features |= CoverEntityFeature.STOP
        if virtual.timed(device.config):
            features |= CoverEntityFeature.SET_POSITION
        self._attr_supported_features = features

    @property
    def current_cover_position(self):
        pos = self.device.state.get("position")
        return round(pos) if pos is not None else None

    @property
    def is_closed(self):
        pos = self.current_cover_position
        return pos == 0 if pos is not None else None

    @property
    def is_opening(self):
        return self.device.state.get("moving") == 1

    @property
    def is_closing(self):
        return self.device.state.get("moving") == -1

    async def async_open_cover(self, **kwargs):
        await self.device.send({"position": 100})

    async def async_close_cover(self, **kwargs):
        await self.device.send({"position": 0})

    async def async_stop_cover(self, **kwargs):
        await self.device.send({"stop": True})

    async def async_set_cover_position(self, **kwargs):
        await self.device.send({"position": kwargs[ATTR_POSITION]})
