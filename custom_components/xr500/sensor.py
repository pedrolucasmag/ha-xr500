"""What the robot is doing, and its faults."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity

from .robot import RobotEntity

STATES = ["standby", "zone_clean", "part_clean", "cleaning", "repositing", "paused", "goto_pos", "pos_arrived", "pos_unarrive", "goto_charge", "charging",
          "charge_done", "sleep", "fault"]


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Activity(entry.runtime_data, "activity", "mdi:robot-vacuum"),
                        Fault(entry.runtime_data, "fault", "mdi:alert-circle-outline")])


class Activity(RobotEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES

    @property
    def native_value(self) -> str | None:
        return self.robot.activity if self.robot.activity in STATES else None


class Fault(RobotEntity, SensorEntity):
    @property
    def native_value(self) -> str | None:
        """Tuya gives 28 numbered faults for this robot, without their meaning."""
        value = self.robot.status("fault")
        if not isinstance(value, int):
            return None
        codes = [str(bit) for bit in range(value.bit_length()) if value >> bit & 1]
        return ", ".join(codes) or "none"
