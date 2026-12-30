"""Start and end of the quiet hours."""

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.util import dt as dt_util

from . import protocol
from .robot import RobotEntity, RobotError


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Quiet(entry.runtime_data, "quiet_start", "mdi:weather-night", 0),
                        Quiet(entry.runtime_data, "quiet_end", "mdi:weather-sunny", 2)])


class Quiet(RobotEntity, TimeEntity):
    def __init__(self, robot, key, icon, index) -> None:
        super().__init__(robot, key, icon)
        self._index = index

    @property
    def native_value(self) -> time | None:
        hours = protocol.quiet_hours(self.robot.status("disturb_time_set"))
        return time(hours[self._index], hours[self._index + 1]) if hours else None

    async def async_set_value(self, value: time) -> None:
        hours = protocol.quiet_hours(self.robot.status("disturb_time_set"))
        if not hours:
            raise RobotError("quiet_hours_unknown")
        new = (value.hour, value.minute, *hours[2:]) if self._index == 0 else (*hours[:2], value.hour, value.minute)
        await self.robot.send("disturb_time_set", protocol.set_quiet_hours(new, int(dt_util.now().utcoffset().total_seconds() // 3600)))
