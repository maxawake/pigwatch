import logging
from datetime import timedelta

from homeassistant.const import Platform
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import DOMAIN, Client, PigwatchError

PLATFORMS = (Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON)


class PigwatchCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, logging.getLogger(__name__), name=DOMAIN, config_entry=entry,
                         update_interval=timedelta(seconds=5), always_update=False)
        self.client = Client(hass, entry.data)

    async def _async_update_data(self):
        try:
            status = await self.client.status()
        except PigwatchError as err:
            raise UpdateFailed(str(err)) from err
        if status["instance_id"] != self.config_entry.unique_id:
            raise UpdateFailed("Unexpected Pigwatch server identity")
        return status


async def async_setup_entry(hass, entry):
    entry.runtime_data = coordinator = PigwatchCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
