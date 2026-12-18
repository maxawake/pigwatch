from homeassistant.components.sensor import SensorEntity

from .client import HOUSES
from .entity import PigwatchEntity


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [
        Reading(coordinator, "Visible", "visible", "mdi:pig"),
        Reading(coordinator, "FPS", "fps", "mdi:speedometer", unit="fps"),
    ]
    for house in HOUSES:
        entities.extend([
            Usage(coordinator, "Usage", house),
            Reading(coordinator, "Occupants", "occupants", "mdi:pig", house),
        ])
    async_add_entities(entities)


class Reading(PigwatchEntity, SensorEntity):
    def __init__(self, coordinator, name, key, icon, house=None, unit=None):
        super().__init__(coordinator, name, house)
        self.key = key
        self._attr_icon = icon
        self._attr_native_unit_of_measurement = unit

    @property
    def available(self):
        return super().available and self.coordinator.data["camera_online"] and self.row[self.key] is not None

    @property
    def native_value(self):
        return self.row[self.key]


class Usage(PigwatchEntity, SensorEntity):
    _attr_icon = "mdi:home-clock-outline"
    _attr_native_unit_of_measurement = "pig-h"
    _attr_suggested_display_precision = 2

    @property
    def native_value(self):
        return round(self.row["hours"], 6)

    @property
    def extra_state_attributes(self):
        count = self.row["occupants"]
        occupancy = "Camera offline" if count is None else (f"Occupied · {count}" if count else "Empty")
        return {
            "occupancy": occupancy,
            "pad": "Change pad" if self.row["pad_due"] else "Pad OK",
            "max_hours": self.coordinator.data["max_hours"],
        }
