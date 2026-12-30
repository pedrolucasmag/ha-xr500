"""On while Tuya refuses the map, normally because the free trial of the developer key has ended."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .robot import RobotEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    if entry.runtime_data.cloud:
        async_add_entities([Refused(entry.runtime_data, "map_refused", "mdi:key-alert")])


class Refused(RobotEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.robot.refused is not None

    @property
    def extra_state_attributes(self) -> dict:
        return {"reason": self.robot.refused}
