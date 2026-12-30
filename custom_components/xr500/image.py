"""The map."""

from homeassistant.components.image import ImageEntity

from .robot import RobotEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    if entry.runtime_data.has_map:
        async_add_entities([MapImage(hass, entry.runtime_data)])
    if entry.runtime_data.cloud:
        async_add_entities([SavedImage(hass, entry.runtime_data)])


class MapImage(RobotEntity, ImageEntity):
    _attr_content_type = "image/png"

    def __init__(self, hass, robot) -> None:
        ImageEntity.__init__(self, hass)
        RobotEntity.__init__(self, robot, "map", "mdi:floor-plan")

    @property
    def available(self) -> bool:
        return self.robot.image is not None

    @property
    def image_last_updated(self):
        return self.robot.image_time

    @property
    def extra_state_attributes(self) -> dict:
        rooms = self.robot.map.rooms if self.robot.map else {}
        return {"rooms": {number: {"name": self.robot.name(number), "m2": area} for number, area in rooms.items()}}

    async def async_image(self) -> bytes | None:
        return self.robot.image


class SavedImage(RobotEntity, ImageEntity):
    """The saved map chosen in the list, to see it before using it."""

    _attr_content_type = "image/png"

    def __init__(self, hass, robot) -> None:
        ImageEntity.__init__(self, hass)
        RobotEntity.__init__(self, robot, "saved_map", "mdi:folder-image")

    @property
    def _preview(self):
        return self.robot.previews.get(self.robot.saved_map)

    @property
    def available(self) -> bool:
        return self._preview is not None

    @property
    def image_last_updated(self):
        return self._preview[1] if self._preview else None

    async def async_image(self) -> bytes | None:
        return self._preview[0] if self._preview else None
