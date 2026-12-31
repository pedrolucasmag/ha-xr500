"""The robot with the right state: Tuya's own vacuum stays "docked" while this robot cleans (see Robot.activity)."""

import json

from homeassistant.components.vacuum import StateVacuumEntity, VacuumActivity, VacuumEntityFeature

from .robot import RobotEntity

ACTIVITIES = {"zone_clean": VacuumActivity.CLEANING, "part_clean": VacuumActivity.CLEANING, "cleaning": VacuumActivity.CLEANING,
              "repositing": VacuumActivity.CLEANING,
              "goto_pos": VacuumActivity.CLEANING, "pos_arrived": VacuumActivity.CLEANING, "pos_unarrive": VacuumActivity.IDLE,
              "paused": VacuumActivity.PAUSED, "goto_charge": VacuumActivity.RETURNING, "charging": VacuumActivity.DOCKED,
              "charge_done": VacuumActivity.DOCKED, "standby": VacuumActivity.IDLE, "sleep": VacuumActivity.IDLE,
              "fault": VacuumActivity.ERROR}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Vacuum(entry.runtime_data, "robot", "mdi:robot-vacuum")])


class Vacuum(RobotEntity, StateVacuumEntity):
    """Sends the same commands as the Tuya integration."""

    _attr_name = None
    _attr_supported_features = (VacuumEntityFeature.STATE | VacuumEntityFeature.START | VacuumEntityFeature.PAUSE | VacuumEntityFeature.STOP
                                | VacuumEntityFeature.RETURN_HOME | VacuumEntityFeature.LOCATE | VacuumEntityFeature.FAN_SPEED)

    @property
    def activity(self) -> VacuumActivity | None:
        return ACTIVITIES.get(self.robot.activity)

    @property
    def fan_speed(self) -> str | None:
        return self.robot.status("suction")

    @property
    def fan_speed_list(self) -> list[str]:
        """The levels that Tuya lists for this robot."""
        device = self.robot.device
        suction = device.function.get("suction") if device else None
        return json.loads(suction.values).get("range", []) if suction else []

    async def async_start(self) -> None:
        await self.robot.send("power_go", True)

    async def async_pause(self) -> None:
        await self.robot.send("pause", True)

    async def async_stop(self, **kwargs) -> None:
        await self.robot.send("power_go", False)

    async def async_return_to_base(self, **kwargs) -> None:
        if self.robot.device and "switch_charge" in self.robot.device.function:
            await self.robot.send("switch_charge", True)
        else:
            await self.robot.send("mode", "chargego")

    async def async_locate(self, **kwargs) -> None:
        await self.robot.send("seek", True)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs) -> None:
        await self.robot.send("suction", fan_speed)
