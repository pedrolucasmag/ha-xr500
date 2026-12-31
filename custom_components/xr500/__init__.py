"""Liectroux XR500: what the Tuya integration leaves out, and the map."""

from pathlib import Path

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .robot import DOMAIN, Robot, RobotEntry, RobotError, find_device

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.IMAGE, Platform.SELECT, Platform.SENSOR, Platform.SWITCH, Platform.TIME,
             Platform.VACUUM]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLACES = vol.All([vol.All(vol.Coerce(float), vol.Range(0, 3000))], vol.Length(4, 4))
ROOM, TIMES = vol.All(vol.Coerce(int), vol.Range(0, 59)), vol.All(vol.Coerce(int), vol.Range(1, 2))
SERVICES = {
    "clean_rooms": (vol.Schema({vol.Required("rooms"): vol.All(cv.ensure_list, [ROOM], vol.Length(min=1)),
                                vol.Optional("times", default=1): vol.All(vol.Coerce(int), vol.Range(1, 3))}),
                    lambda r, d: r.clean_rooms(d["rooms"], d["times"])),
    "clean_areas": (vol.Schema({vol.Required("areas"): vol.All([PLACES], vol.Length(1, 5)), vol.Optional("times", default=1): TIMES}),
                    lambda r, d: r.clean_zones(d["areas"], d["times"])),
    "clean_spot": (vol.Schema({vol.Required("x"): vol.Coerce(float), vol.Required("y"): vol.Coerce(float)}),
                   lambda r, d: r.clean_point(d["x"], d["y"])),
    "set_walls": (vol.Schema({vol.Required("walls"): vol.All([PLACES], vol.Length(max=10))}), lambda r, d: r.set_walls(d["walls"])),
    "set_no_go_areas": (vol.Schema({vol.Required("areas"): vol.All(
        [{vol.Required("area"): PLACES, vol.Required("kind"): vol.All(int, vol.In((0, 1, 2)))}], vol.Length(max=10))}),
        lambda r, d: r.set_areas(d["areas"])),
    "set_room": (vol.Schema({vol.Required("room"): ROOM, vol.Optional("name"): vol.All(cv.string, vol.Length(1, 19)),
                             vol.Optional("suction"): vol.All(int, vol.Range(1, 3)), vol.Optional("water"): vol.All(int, vol.Range(0, 3)),
                             vol.Optional("times"): TIMES}),
                 lambda r, d: r.set_room(d["room"], d.get("name"), d.get("suction"), d.get("water"), d.get("times"))),
    "set_room_order": (vol.Schema({vol.Required("rooms"): vol.All([ROOM], vol.Length(0, 60), vol.Unique())}), lambda r, d: r.set_order(d["rooms"])),
    "join_rooms": (vol.Schema({vol.Required("rooms"): vol.All([ROOM], vol.Length(2, 2), vol.Unique())}), lambda r, d: r.join_rooms(d["rooms"])),
    "split_room": (vol.Schema({vol.Required("room"): ROOM, vol.Required("line"): PLACES}), lambda r, d: r.split_room(d["room"], d["line"])),
    "set_schedule": (vol.Schema({vol.Required("schedule"): vol.All([{
        vol.Required("time"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"), vol.Required("days"): vol.All([vol.All(int, vol.Range(0, 6))], vol.Length(1, 7)),
        vol.Required("rooms"): [ROOM], vol.Required("times"): TIMES, vol.Required("enabled"): bool}], vol.Length(max=20))}),
        lambda r, d: r.set_schedule(d["schedule"])),
}


def _robot(hass: HomeAssistant) -> Robot:
    if not (entries := hass.config_entries.async_loaded_entries(DOMAIN)):
        raise RobotError("not_set_up")
    return entries[0].runtime_data


@websocket_api.websocket_command({vol.Required("type"): "xr500/map", vol.Optional("record"): str})
@websocket_api.async_response
async def send_map(hass: HomeAssistant, connection, msg: dict) -> None:
    try:
        robot = _robot(hass)
        answer = {"map": await robot.cleaning_map(msg["record"])} if "record" in msg else robot.for_card()
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "robot", str(err), translation_key=err.translation_key, translation_domain=err.translation_domain,
                              translation_placeholders=err.translation_placeholders)
    else:
        connection.send_result(msg["id"], answer)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    def register(name: str, schema: vol.Schema, action) -> None:
        async def run(call: ServiceCall) -> None:
            await action(_robot(hass), call.data)

        hass.services.async_register(DOMAIN, name, run, schema)

    for name, (schema, action) in SERVICES.items():
        register(name, schema, action)
    websocket_api.async_register_command(hass, send_map)
    await hass.http.async_register_static_paths([StaticPathConfig("/xr500/map-card.js", str(Path(__file__).parent / "map-card.js"), True)])
    add_extra_js_url(hass, f"/xr500/map-card.js?v={(await async_get_integration(hass, DOMAIN)).version}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RobotEntry) -> bool:
    if not (found := find_device(hass)):
        raise ConfigEntryNotReady("The robot is not in the Tuya integration yet")
    entry.runtime_data = Robot(hass, entry, found[1].id)
    await entry.runtime_data.load()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.runtime_data.start(entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RobotEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
