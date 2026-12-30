"""Driving by hand, cleaning the chosen room and fetching the map."""

from homeassistant.components.button import ButtonEntity

from .robot import RobotEntity, RobotError

# "foward" is how the robot itself spells it.
DRIVE = [("forward", "mdi:arrow-up-bold", "foward"), ("backward", "mdi:arrow-down-bold", "backward"),
         ("turn_left", "mdi:arrow-left-bold", "turn_left"),
         ("turn_right", "mdi:arrow-right-bold", "turn_right"), ("stop_driving", "mdi:stop", "stop")]


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    robot = entry.runtime_data
    entities = [Drive(robot, *item) for item in DRIVE]
    if robot.has_map:
        entities.append(CleanRoom(robot, "clean_room", "mdi:broom"))
        entities.append(Save(robot, "save_map", "mdi:content-save"))
    if robot.cloud:
        entities.append(Refresh(robot, "refresh_map", "mdi:map-clock"))
        entities.append(UseSaved(robot, "use_saved_map", "mdi:map-check"))
    async_add_entities(entities)


class Drive(RobotEntity, ButtonEntity):
    def __init__(self, robot, key, icon, value) -> None:
        super().__init__(robot, key, icon)
        self._value = value

    async def async_press(self) -> None:
        await self.robot.send("direction_control", self._value)


class CleanRoom(RobotEntity, ButtonEntity):
    async def async_press(self) -> None:
        if self.robot.room is None:
            raise RobotError("choose_room")
        await self.robot.clean_rooms([self.robot.room])


class UseSaved(RobotEntity, ButtonEntity):
    @property
    def available(self) -> bool:
        return super().available and bool(self.robot.saved_maps)

    async def async_press(self) -> None:
        await self.robot.use_saved_map()


class Save(RobotEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.robot.save_map()


class Refresh(RobotEntity, ButtonEntity):
    async def async_press(self) -> None:
        await self.robot.ask_map()
