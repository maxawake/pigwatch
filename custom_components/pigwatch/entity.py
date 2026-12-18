from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import DOMAIN


class PigwatchEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, name, house=None):
        super().__init__(coordinator)
        uid = coordinator.config_entry.unique_id
        self.house = house
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, uid)}, name="Pigwatch", model="House monitor")
        self._attr_name = f"H{house} {name}" if house else name
        self._attr_unique_id = f"{uid}_{self._attr_name.lower().replace(' ', '_')}"

    @property
    def row(self):
        if self.house:
            return self.coordinator.data["houses"][self.house - 1]
        return self.coordinator.data
