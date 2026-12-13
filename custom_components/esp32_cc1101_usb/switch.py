"""Virtual RF switch entities."""

from homeassistant.components.switch import SwitchEntity

from .virtual_entity import VirtualPower, setup_virtual


async def async_setup_entry(hass, entry, async_add_entities):
    setup_virtual(hass, entry, async_add_entities, "switch", VirtualSwitch)


class VirtualSwitch(VirtualPower, SwitchEntity):
    """An RF switch."""
