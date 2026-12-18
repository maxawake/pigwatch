from homeassistant.components.binary_sensor import BinarySensorDeviceClass as DeviceClass, BinarySensorEntity

from .client import HOUSES
from .entity import PigwatchEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [Indicator(coordinator, "Camera", "camera_online", DeviceClass.CONNECTIVITY)]
    for house in HOUSES:
        entities.extend([
            Indicator(coordinator, "Occupied", "occupants", DeviceClass.OCCUPANCY, house),
            Indicator(coordinator, "Pad due", "pad_due", DeviceClass.PROBLEM, house),
        ])
    async_add_entities(entities)


class Indicator(PigwatchEntity, BinarySensorEntity):
    def __init__(self, coordinator, name, key, device_class, house=None):
        super().__init__(coordinator, name, house)
        self.key = key
        self._attr_device_class = device_class

    @property
    def available(self):
        return super().available and self.row[self.key] is not None

    @property
    def is_on(self):
        return bool(self.row[self.key])
