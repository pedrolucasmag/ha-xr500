"""Water level with the "no tank" value the robot reports, and the room to clean."""

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .robot import RobotEntity, RobotError

WATER = ["closed", "low", "middle", "high"]


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    robot = entry.runtime_data
    entities = [Water(robot, "water", "mdi:water")]
    if robot.has_map:
        entities.append(Room(robot, "room", "mdi:floor-plan"))
    if robot.cloud:
        entities.append(SavedMaps(robot, "saved_map", "mdi:folder-image"))
    async_add_entities(entities)


class Water(RobotEntity, SelectEntity):
    _attr_options = WATER

    @property
    def current_option(self) -> str | None:
        value = self.robot.status("cistern")
        return value if value in WATER else None

    async def async_select_option(self, option: str) -> None:
        if option == "closed":
            raise RobotError("water_read_only")
        await self.robot.send("cistern", option)


class SavedMaps(RobotEntity, SelectEntity):
    """Choosing here changes nothing in the robot: the button "Use saved map" does."""

    def _maps(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for saved in self.robot.saved_maps:
            when = dt_util.as_local(dt_util.utc_from_timestamp(saved.time)).strftime("%Y-%m-%d %H:%M")
            label = f"{saved.name or self.robot.word('map')} {when}"
            found[f"{label} ({saved.number})" if label in found else label] = saved.record
        return found

    @property
    def available(self) -> bool:
        return super().available and bool(self.robot.saved_maps)

    @property
    def options(self) -> list[str]:
        return list(self._maps())

    @property
    def current_option(self) -> str | None:
        return next((label for label, record in self._maps().items() if record == self.robot.saved_map), None)

    async def async_select_option(self, option: str) -> None:
        self.robot.saved_map = self._maps()[option]
        await self.robot.load_preview()
        async_dispatcher_send(self.hass, self.robot.signal)


class Room(RobotEntity, SelectEntity):
    def _rooms(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for number in self.robot.map.rooms if self.robot.map else {}:
            name = self.robot.name(number)
            found[f"{name} ({number})" if name in found else name] = number
        return found

    @property
    def available(self) -> bool:
        return super().available and self.robot.map is not None

    @property
    def options(self) -> list[str]:
        return list(self._rooms())

    @property
    def current_option(self) -> str | None:
        return next((name for name, number in self._rooms().items() if number == self.robot.room), None)

    async def async_select_option(self, option: str) -> None:
        self.robot.room = self._rooms()[option]
        self.async_write_ha_state()
