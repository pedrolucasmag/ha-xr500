"""The robot, as the Tuya integration already knows it, plus its map."""

import asyncio
from base64 import b64decode, b64encode
from collections.abc import Callable
from datetime import datetime, timedelta
import logging

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_call_later, async_track_time_change, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from . import protocol
from .cloud import Cleaning, Cloud, CloudError, SavedMap

DOMAIN, PRODUCT = "xr500", "kljjvealoaepeysi"
CONF_ID, CONF_SECRET, CONF_REGION, CONF_ROOMS = "access_id", "access_secret", "region", "rooms"
WORKING = {"zone_clean", "part_clean", "cleaning", "goto_pos", "pos_arrived", "goto_charge", "repositing"}
RESTING = {"standby", "charging", "charge_done", "sleep"}
# The rest ("smart", "select_room", "repositing" while finding its place) means cleaning. Tuya never sends those as a change: ask for them.
LISTED = WORKING - {"repositing"} | RESTING | {"paused", "pos_unarrive", "fault"}
# Asked for its map, the robot sends it to Tuya about every 2 seconds, but only for about 2.5 minutes. Not asked, it may send none.
ASK_EVERY, MAP_EVERY, ASK_MAP_EVERY = timedelta(seconds=30), timedelta(seconds=5), timedelta(minutes=2)
_LOGGER = logging.getLogger(__name__)
type RobotEntry = ConfigEntry[Robot]


class RobotError(HomeAssistantError):
    """A message from "exceptions" in translations/, shown in the user's language."""

    def __init__(self, key: str, **values) -> None:
        super().__init__(translation_domain=DOMAIN, translation_key=key, translation_placeholders={k: str(v) for k, v in values.items()})


def find_device(hass: HomeAssistant):
    """(manager, device) from the loaded Tuya integration. Looked up each time: a reload makes new ones."""
    for entry in hass.config_entries.async_entries("tuya"):
        if entry.state is ConfigEntryState.LOADED:
            manager = entry.runtime_data.manager
            for device in manager.device_map.values():
                if device.product_id == PRODUCT:
                    return manager, device
    return None


def room_names(text: str) -> dict[int, str]:
    """Lines "8: Kitchen"."""
    names = {}
    for line in text.splitlines():
        number, _, name = line.partition(":")
        if number.strip().isdecimal() and name.strip():
            names[int(number)] = name.strip()
    return names


class Robot:
    def __init__(self, hass: HomeAssistant, entry: RobotEntry, device_id: str) -> None:
        self.hass, self.device_id, self.signal = hass, device_id, f"{DOMAIN}_{entry.entry_id}"
        self.names = room_names(entry.options.get(CONF_ROOMS, ""))
        self.cloud = Cloud(async_get_clientsession(hass), entry.data[CONF_ID], entry.data[CONF_SECRET],
                           entry.data[CONF_REGION]) if entry.data.get(CONF_ID) else None
        self.map: protocol.RobotMap | None = None
        self.image: bytes | None = None
        self.image_time: datetime | None = None
        self.room: int | None = None
        self.refused: str | None = None  # why Tuya refuses the map: normally the free trial has ended
        self._store = Store(hass, 1, DOMAIN, private=True)
        self._saved: tuple[bytes, bytes] | None = None
        self._unread = Store(hass, 1, f"{DOMAIN}_unread_map", private=True)
        self.saved_maps: list[SavedMap] = []
        self.saved_map: str | None = None  # record chosen in the list
        self.previews: dict[str, tuple[bytes, datetime]] = {}  # record -> picture and when it was drawn
        self._answer: tuple[int, Callable[[bytes], bool | None], asyncio.Future] | None = None
        self.walls: bytes | None = None  # as the robot reports them; None until it does
        self.areas: bytes | None = None
        self.cleanings: list[Cleaning] = []
        self._cleaning_maps: dict[str, dict] = {}
        self.card_map: dict | None = None
        self.schedule: list[dict] = []
        self._plans = Store(hass, 1, f"{DOMAIN}_schedule", private=True)
        self._words: dict[str, str] = {}
        self._busy = self._was_working = self._following = False
        self._asked: str | None = None  # the status Tuya gave when asked; a change it sends later counts more
        self._changes = 0
        self._last_try = self._map_asked = dt_util.utcnow() - timedelta(days=1)
        self._failed = 0

    @property
    def has_map(self) -> bool:
        """There can be a map: a key to fetch it, or one saved before."""
        return bool(self.cloud or self.map)

    async def load(self) -> None:
        self._words = await async_get_translations(self.hass, self.hass.config.language, "common", {DOMAIN})
        self.schedule = (await self._plans.async_load() or {}).get("schedule", [])
        await self._load_map()

    def word(self, key: str, **values) -> str:
        """A text in the language of the server, for what Home Assistant itself does not translate."""
        return self._words.get(f"component.{DOMAIN}.common.{key}", key).format(**values)

    async def _load_map(self) -> None:
        """The last map stays after a restart and after Tuya's trial ends. Room cleaning needs only this."""
        if not (saved := await self._store.async_load()) or saved.get("device") != self.device_id:
            return
        try:
            files = b64decode(saved["layout"]), b64decode(saved["route"])
            self.map, self.image, self.card_map = await self.hass.async_add_executor_job(self._decode, *files)
            self.image_time, self._saved = dt_util.parse_datetime(saved["time"]), files
        except (KeyError, ValueError, TypeError, protocol.MapError) as err:
            _LOGGER.warning("The stored map could not be read: %s", err)

    def start(self, entry: RobotEntry) -> None:
        self._keep_limits(self.status("command_trans"))
        entry.async_on_unload(async_track_time_change(self.hass, self._run_schedule, second=0))
        entry.async_on_unload(async_dispatcher_connect(self.hass, f"tuya_entry_update_{self.device_id}", self._updated))
        entry.async_on_unload(async_track_time_interval(self.hass, self._ask_status, ASK_EVERY))
        entry.async_create_background_task(self.hass, self._ask_now(), "xr500 status")
        if self.cloud:
            entry.async_on_unload(async_track_time_interval(self.hass, self._tick, MAP_EVERY))
            entry.async_create_background_task(self.hass, self.refresh_map(), "xr500 map")
        entry.async_create_background_task(self.hass, self.read_limits(), "xr500 limits")

    @property
    def device(self):
        found = find_device(self.hass)
        return found[1] if found else None

    def status(self, code: str):
        return self.device.status.get(code) if self.device else None

    @property
    def activity(self) -> str | None:
        """While cleaning, this robot says "smart", "select_room" or "repositing". Tuya's cloud does not know those and keeps the old status
        (home-assistant/core issue 178209), so the start switch tells until _ask_status gets the real one. "pause" is true while it cleans: do not use it.
        "fault" is dropped too: a robot stopped by a fault would look docked, so the fault code tells."""
        if self._asked and self._asked not in LISTED:
            return "repositing" if self._asked == "repositing" else "cleaning"
        if (status := self._asked or self.status("status")) is None:
            return None
        unsure = status in RESTING or status not in LISTED
        if unsure and self.status("power_go") and self.status("mode") not in (None, "chargego"):
            return "cleaning"
        if unsure and self.status("fault"):
            return "fault"
        return status if status in LISTED else "standby"

    async def _ask_now(self, _now=None) -> None:
        await self._ask_status(always=True)

    async def _ask_status(self, _now=None, always: bool = False) -> None:
        """Only while it cleans or is paused: after a pause, Tuya does not say that it went on either."""
        if not always and self.activity not in (WORKING | {"paused"}) - {"goto_charge"}:
            return
        if not (found := find_device(self.hass)) or not found[1].online:
            return
        changes, asked = self._changes, None
        try:
            answer = await self.hass.async_add_executor_job(
                found[0].device_repository.api.get, "/v1.0/m/life/ha/devices/detail", {"devIds": self.device_id})
            asked = next((s.get("value") for d in answer["result"] for s in d["status"] if s.get("code") == "status"), None)
        except Exception as err:  # the Tuya library raises several unrelated types
            _LOGGER.debug("Status not read: %s", err)
        if changes == self._changes and asked != self._asked:
            _LOGGER.debug("Status asked: %s", asked)
            found_place, self._asked = self._asked == "repositing" and asked not in LISTED | {None, "repositing"}, asked
            self._updated()
            if found_place:  # the new map comes now
                await self.refresh_map()

    async def send(self, code: str, value) -> None:
        found = find_device(self.hass)
        if not found or not found[1].online:
            raise RobotError("offline")
        try:
            await self.hass.async_add_executor_job(found[0].send_commands, self.device_id, [{"code": code, "value": value}])
        except Exception as err:  # the Tuya library raises several unrelated types
            raise RobotError("command_failed", command=code, error=err) from err

    async def clean_rooms(self, rooms: list[int], times: int = 1) -> None:
        if self.map and (unknown := set(rooms) - set(self.map.rooms)):
            raise RobotError("unknown_rooms", rooms=", ".join(map(str, sorted(unknown))))
        await self.send("command_trans", protocol.clean_rooms(rooms, times))

    async def _ask(self, value: str, answer: int, check=lambda data: data[:1] == b"\x01") -> None:
        """Send a map command and wait for the robot to say it worked. The check gives None to go on waiting."""
        if self._answer:
            raise RobotError("busy")
        self._answer = answer, check, self.hass.loop.create_future()
        try:
            await self.send("command_trans", value)
            async with asyncio.timeout(40):
                worked = await self._answer[2]
        except TimeoutError as err:
            raise RobotError("no_answer") from err
        finally:
            self._answer = None
        if not worked:
            raise RobotError("refused")

    def _check_docked(self) -> None:
        if self.activity not in ("charging", "charge_done"):
            raise RobotError("not_docked")

    @callback
    def _keep_limits(self, value: str | None) -> None:
        """Walls and forbidden areas, which the robot reports together with other answers."""
        found = protocol.frames(value)
        self.walls = found.get(protocol.WALLS_STATUS, self.walls)
        self.areas = found.get(protocol.AREAS_STATUS, self.areas)

    def _need_map(self) -> protocol.RobotMap:
        if not self.map:
            raise RobotError("no_map")
        return self.map

    def _need_places(self, places: list[float]) -> None:
        """Places come in x, y pairs, in cells of the current map."""
        robot_map = self._need_map()
        if not all(0 <= x <= robot_map.width for x in places[::2]) or not all(0 <= y <= robot_map.height for y in places[1::2]):
            raise RobotError("outside_map")

    def _need_rooms(self, rooms) -> None:
        if unknown := set(rooms) - set(self._need_map().rooms):
            raise RobotError("unknown_rooms", rooms=", ".join(map(str, sorted(unknown))))

    async def clean_zones(self, boxes: list[list[float]], times: int) -> None:
        self._need_places([v for box in boxes for v in box])
        if any(abs(b[2] - b[0]) < 6 or abs(b[3] - b[1]) < 6 for b in boxes):
            raise RobotError("area_too_small")
        await self.send("command_trans", protocol.clean_zones(self._need_map(), boxes, times))

    async def clean_point(self, x: float, y: float) -> None:
        self._need_places([x, y])
        robot_map = self._need_map()
        spot = min(int(y), robot_map.height - 1) * robot_map.width + min(int(x), robot_map.width - 1)
        if robot_map.cells[spot] == protocol.UNKNOWN:
            raise RobotError("outside_house")
        await self.send("command_trans", protocol.clean_point(self._need_map(), x, y))

    async def read_limits(self) -> None:
        """Ask the robot for its walls and forbidden areas. Asking changes nothing in it."""
        self.walls = self.areas = None
        for question in (protocol.WALLS_STATUS, protocol.AREAS_STATUS, protocol.WALLS_STATUS):  # the first is lost right after a restart
            if (self.walls if question == protocol.WALLS_STATUS else self.areas) is not None:
                continue
            try:
                await self._ask(protocol.frame(question, b""), question, lambda data: True)
            except HomeAssistantError as err:
                _LOGGER.debug("Walls and areas not read: %s", err)
        async_dispatcher_send(self.hass, self.signal)

    async def _limits(self, value: str, answer: int, same: Callable[[bytes], bool]) -> None:
        """The robot repeats walls and areas as it kept them; an old report may come first."""
        if self.walls is None or self.areas is None:
            await self.read_limits()
        if self.walls is None or self.areas is None:  # the whole list is replaced: without the old one, some would be lost
            raise RobotError("limits_unknown")
        await self._ask(value, answer, lambda data: same(data) or None)
        async_dispatcher_send(self.hass, self.signal)

    async def set_walls(self, walls: list[list[float]]) -> None:
        self._need_places([v for wall in walls for v in wall])
        robot_map = self._need_map()
        await self._limits(protocol.set_walls(robot_map, walls), protocol.WALLS_STATUS,
                           lambda data: protocol.same_places(walls, protocol.read_walls(robot_map, data)))

    async def set_areas(self, areas: list[dict]) -> None:
        self._need_places([v for area in areas for v in area["area"]])
        robot_map = self._need_map()
        wanted = [[min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])] for a in (item["area"] for item in areas)]

        def same(data: bytes) -> bool:
            kept = protocol.read_areas(robot_map, data)
            return [a["kind"] for a in kept] == [a["kind"] for a in areas] and protocol.same_places(wanted, [a["area"] for a in kept])

        await self._limits(protocol.set_areas(robot_map, areas), protocol.AREAS_STATUS, same)

    async def set_room(self, room: int, name: str | None, suction: int | None, water: int | None, times: int | None) -> None:
        self._need_rooms([room])
        renamed = name is not None and name != self.name(room)
        if renamed:
            try:
                value = protocol.set_names({room: name})
            except ValueError as err:
                raise RobotError("name_too_long") from err
            await self._ask(value, protocol.NAMES_STATUS, lambda data: True)
        old = self._need_map().settings.get(room, (2, 2, 1, 1))
        new = suction or old[0], old[1] if water is None else water, old[2], times or old[3]
        if new != old:
            await self._ask(protocol.set_settings({room: new}), protocol.SETTINGS_STATUS, lambda data: True)
        if renamed or new != old:
            await self._map_changed()

    async def join_rooms(self, rooms: list[int]) -> None:
        self._check_docked()
        self._need_rooms(rooms)
        await self._ask(protocol.join_rooms(*rooms), protocol.JOIN_RESULT)
        await self._map_changed()

    async def split_room(self, room: int, line: list[float]) -> None:
        self._check_docked()
        self._need_rooms([room])
        self._need_places(line)
        await self._ask(protocol.split_room(self._need_map(), room, line), protocol.SPLIT_RESULT)
        await self._map_changed()

    async def _map_changed(self) -> None:
        """Bring the new map. After joining rooms the robot publishes the old one for a while: ask until it is different."""
        self.room = None
        if not self.cloud:
            return
        self._following = True
        try:
            before = self._saved and self._saved[0]
            for attempt in range(9):
                if attempt % 2 == 0:
                    await self.send("request", "get_both")
                await asyncio.sleep(6)
                await self.refresh_map()
                if self._saved and self._saved[0] != before:
                    break
            else:
                raise RobotError("map_late")
        finally:
            self._following = False
        await self.read_limits()

    async def ask_map(self) -> None:
        """Ask the robot for a new map, then fetch it. Without the robot, the last one Tuya has."""
        try:
            await self.send("request", "get_both")
            await asyncio.sleep(8)
        except HomeAssistantError as err:
            _LOGGER.debug("The robot was not asked for its map: %s", err)
        await self.refresh_map()

    async def _follow_app(self) -> None:
        """Rooms were changed in the app."""
        try:
            await self._map_changed()
        except HomeAssistantError as err:
            _LOGGER.debug("%s", err)

    async def set_order(self, rooms: list[int]) -> None:
        """For cleaning the whole house. No rooms: the robot decides again."""
        self._need_rooms(rooms)
        await self._ask(protocol.set_order(rooms), protocol.ORDER_STATUS, lambda data: list(data[1:]) == rooms)
        order = self._need_map().order
        if sorted(order, key=order.get) != rooms:
            await self._map_changed()

    async def cleaning_map(self, record: str) -> dict:
        """The map and path of one past cleaning."""
        if record not in self._cleaning_maps:
            cleaning = next((c for c in self.cleanings if c.record == record), None)
            if not cleaning or not self.cloud:
                raise RobotError("unknown_cleaning")
            try:
                files = await self.cloud.cleaning_files(self.device_id, cleaning)
                self._cleaning_maps[record] = (await self.hass.async_add_executor_job(self._decode, *files))[2]
            except (CloudError, aiohttp.ClientError, TimeoutError, KeyError, ValueError, protocol.MapError) as err:
                raise RobotError("cleaning_unreadable", error=err) from err
            while len(self._cleaning_maps) > 10:
                self._cleaning_maps.pop(next(iter(self._cleaning_maps)))
        return self._cleaning_maps[record]

    def for_card(self) -> dict:
        """Everything the dashboard card shows."""
        known = self.map and self.walls is not None and self.areas is not None
        return {"map": self.card_map, "walls": protocol.read_walls(self.map, self.walls) if known else None,
                "areas": protocol.read_areas(self.map, self.areas) if known else None, "working": self.activity in WORKING, "docked": self.activity in ("charging", "charge_done"),
                "finding_place": self.activity == "repositing",
                "time": self.image_time.isoformat() if self.image_time else None, "schedule": self.schedule,
                "history": [{"id": c.record, "time": c.time, "minutes": c.minutes, "m2": c.area} for c in self.cleanings]}

    async def set_schedule(self, schedule: list[dict]) -> None:
        self.schedule = schedule
        await self._plans.async_save({"schedule": schedule})
        async_dispatcher_send(self.hass, self.signal)

    async def _run_schedule(self, now: datetime) -> None:
        now = dt_util.as_local(now)
        for plan in self.schedule:
            if not plan["enabled"] or plan["time"] != now.strftime("%H:%M") or now.weekday() not in plan["days"]:
                continue
            try:
                self._check_docked()
                if plan["rooms"]:
                    await self.clean_rooms(plan["rooms"], plan["times"])
                else:
                    await self.send("mode", "smart")
                    await self.send("power_go", True)
            except HomeAssistantError as err:
                _LOGGER.warning("The cleaning scheduled for %s did not start: %s", plan["time"], err)
                texts = await async_get_translations(self.hass, self.hass.config.language, "exceptions", {DOMAIN})
                reason = texts.get(f"component.{DOMAIN}.exceptions.{err.translation_key}.message", str(err)).format(**(err.translation_placeholders or {}))
                persistent_notification.async_create(self.hass, self.word("not_started", time=plan["time"], reason=reason), "XR500", f"{DOMAIN}_schedule")

    async def save_map(self) -> None:
        self._check_docked()
        await self._ask(protocol.save_map(), protocol.SAVE_MAP_RESULT)
        async_call_later(self.hass, 10, self._after_cleaning)

    async def use_saved_map(self) -> None:
        self._check_docked()
        chosen = next((m for m in self.saved_maps if m.record == self.saved_map), None)
        if not chosen or not self.cloud:
            raise RobotError("choose_saved_map")
        try:
            link = await self.cloud.saved_map_link(self.device_id, chosen.record)
        except (CloudError, aiohttp.ClientError, TimeoutError, KeyError) as err:
            raise RobotError("saved_map_refused", error=err) from err
        await self._ask(protocol.use_map(chosen.number, link), protocol.USE_MAP_RESULT)
        self.room = None
        self.walls = self.areas = None  # they belong to the map: read again after the change
        await self.send("request", "get_both")
        async_call_later(self.hass, 10, self._after_cleaning)

    def name(self, room: int) -> str:
        return self.names.get(room) or (self.map.names.get(room) if self.map else None) or self.word("room", number=room)

    @callback
    def _updated(self, codes=None, *_args) -> None:
        # Only a new value counts: the last answer stays in the status.
        if "command_trans" in (codes or ()):
            self._keep_limits(self.status("command_trans"))
            changed = protocol.ROOM_CHANGES & protocol.frames(self.status("command_trans")).keys()
            if changed and not self._answer and not self._following:
                self._following = True
                self.hass.async_create_background_task(self._follow_app(), "xr500 rooms changed in the app")
        if self._answer and not self._answer[2].done() and "command_trans" in (codes or ()):
            data = protocol.frames(self.status("command_trans")).get(self._answer[0])
            if data is not None and (worked := self._answer[1](data)) is not None:
                self._answer[2].set_result(worked)
        if {"status", "mode", "power_go", "fault"} & set(codes or ()):
            self._asked, self._changes = None, self._changes + 1
        working = self.activity in WORKING
        if working and not self._was_working:
            async_call_later(self.hass, 5, self._ask_status)
        elif not working and {"power_go", "clean_area", "clean_time"} & set(codes or ()):  # a cleaning of rooms starts like this
            async_call_later(self.hass, 2, self._ask_now)
        if self._was_working and not working and self.cloud:
            async_call_later(self.hass, 20, self._after_cleaning)
        self._was_working = working
        async_dispatcher_send(self.hass, self.signal)

    async def _after_cleaning(self, _now) -> None:
        await self.refresh_map()
        if self.walls is None or self.areas is None:
            await self.read_limits()

    async def _tick(self, _now) -> None:
        # A little less than the timer, or every second turn would be skipped.
        fast = MAP_EVERY - timedelta(seconds=1) if not self.refused else timedelta(minutes=1)
        wait = fast if self.activity in WORKING else timedelta(hours=6) if self.map else timedelta(minutes=30)
        if self.activity in WORKING and not self.refused and dt_util.utcnow() - self._map_asked >= ASK_MAP_EVERY:
            self._map_asked = dt_util.utcnow()
            try:
                await self.send("request", "get_both")
            except HomeAssistantError as err:
                _LOGGER.debug("The robot was not asked for its map: %s", err)
        if dt_util.utcnow() - self._last_try >= wait:
            await self.refresh_map()

    async def refresh_map(self) -> None:
        if self._busy or not self.cloud:
            return
        self._busy, self._last_try = True, dt_util.utcnow()
        layout = route = b""
        live = self.activity in WORKING
        try:
            layout, route = await self.cloud.files(self.device_id, live)
            self.map, image, self.card_map = await self.hass.async_add_executor_job(self._decode, layout, route)
            self.refused, self._failed = None, 0
            if image != self.image:
                self.image, self.image_time = image, dt_util.utcnow()
            if (layout, route) != self._saved:
                self._saved = layout, route
                saved = {"device": self.device_id, "time": self.image_time.isoformat(),
                         "layout": b64encode(layout).decode(), "route": b64encode(route).decode()}
                if live:  # written when the cleaning ends or Home Assistant stops, not every few seconds
                    self._store.async_delay_save(lambda: saved, 30)
                else:
                    await self._store.async_save(saved)
        except (CloudError, aiohttp.ClientError, TimeoutError, protocol.MapError, KeyError, ValueError) as err:
            if isinstance(err, CloudError) and err.refused:
                self.refused = str(err)
            self._failed += 1
            # While the robot is sending it, a file can be read half written. The next turn brings a whole one.
            tell = not live or self.refused or self._failed == 5
            if tell and isinstance(err, protocol.MapError):  # kept to work out a new format
                await self._unread.async_save({"layout": b64encode(layout).decode(), "route": b64encode(route).decode()})
            _LOGGER.log(logging.WARNING if tell else logging.DEBUG, "Map not updated: %s", err)
        finally:
            self._busy = False
        if self.activity in WORKING and self.cleanings:  # the lists change only after a cleaning
            async_dispatcher_send(self.hass, self.signal)
            return
        try:
            self.saved_maps = await self.cloud.saved_maps(self.device_id)
            if self.saved_map not in [m.record for m in self.saved_maps]:
                self.saved_map = self.saved_maps[0].record if self.saved_maps else None
            self.cleanings = await self.cloud.cleanings(self.device_id)
            await self.load_preview()
        except (CloudError, aiohttp.ClientError, TimeoutError, KeyError, ValueError, AttributeError) as err:
            _LOGGER.debug("Saved maps not listed: %s", err)
        async_dispatcher_send(self.hass, self.signal)

    async def load_preview(self) -> None:
        """Picture of the chosen saved map. A saved map never changes, so it is fetched once."""
        record = self.saved_map
        if not record or not self.cloud or record in self.previews:
            return
        try:
            raw = await self.cloud.saved_map_file(self.device_id, record)
            image = await self.hass.async_add_executor_job(self._decode, raw, b"")
            self.previews[record] = image[1], dt_util.utcnow()
        except (CloudError, aiohttp.ClientError, TimeoutError, protocol.MapError, KeyError, ValueError) as err:
            _LOGGER.warning("The saved map could not be shown: %s", err)

    def _decode(self, layout: bytes, route: bytes):
        robot_map = protocol.decode_map(layout)
        robot_map.path = protocol.decode_path(route, robot_map)
        if route and not robot_map.path:
            _LOGGER.debug("Path not drawn: %s bytes, starts with %s", len(route), route[:13].hex())
        names = robot_map.names | self.names
        return robot_map, protocol.draw(robot_map, names), protocol.for_card(robot_map, names)


class RobotEntity(Entity):
    """The Tuya integration keeps its own device for the same robot."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, robot: Robot, key: str, icon: str) -> None:
        self.robot, self._attr_translation_key, self._attr_icon = robot, key, icon
        self._attr_unique_id = f"{robot.device_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, robot.device_id)}, name="XR500",
                                            manufacturer="Liectroux", model="XR500")

    @property
    def available(self) -> bool:
        return bool(self.robot.device and self.robot.device.online)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, self.robot.signal, self.async_write_ha_state))
