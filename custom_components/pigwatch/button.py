from homeassistant.components.button import ButtonEntity

from .client import HOUSES
from .entity import PigwatchEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Reset(entry.runtime_data, "Reset", house) for house in HOUSES)


class Reset(PigwatchEntity, ButtonEntity):
    _attr_icon = "mdi:restore"

    async def async_press(self):
        await self.coordinator.client.reset(self.house, self.coordinator.config_entry.unique_id)
        await self.coordinator.async_refresh()
