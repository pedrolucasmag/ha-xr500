"""Go on cleaning after recharging."""

from homeassistant.components.switch import SwitchEntity

from .robot import RobotEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([Resume(entry.runtime_data, "resume_after_charging", "mdi:battery-sync")])


class Resume(RobotEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        return self.robot.status("break_clean")

    async def async_turn_on(self, **kwargs) -> None:
        await self.robot.send("break_clean", True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.robot.send("break_clean", False)
