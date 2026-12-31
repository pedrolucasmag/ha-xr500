"""Downloads the map with a Tuya developer project. The login Home Assistant already has may not read maps."""

from dataclasses import dataclass
import hashlib
import hmac
import secrets
import time

import aiohttp

HOSTS = {"us": "https://openapi.tuyaus.com", "us-e": "https://openapi-ueaz.tuyaus.com", "eu": "https://openapi.tuyaeu.com",
         "cn": "https://openapi.tuyacn.com", "in": "https://openapi.tuyain.com"}
TIMEOUT, MAX_FILE = aiohttp.ClientTimeout(total=30), 4_000_000
LAYOUT, ROUTE = 0, 1
NO_BODY = hashlib.sha256(b"").hexdigest()


class CloudError(Exception):
    def __init__(self, code, message) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code

    @property
    def refused(self) -> bool:
        """Tuya said no to the key or the service. Not a network problem, a missing map or a token that will be renewed."""
        return str(self.code).isdecimal() and int(self.code) not in (500, 501, 1010, 1011) and int(self.code) > 999


@dataclass(frozen=True)
class Cleaning:
    record: str
    time: int
    minutes: int
    area: int
    layout_size: int
    path_size: int


@dataclass(frozen=True)
class SavedMap:
    record: str
    number: int
    time: int
    name: str


class Cloud:
    def __init__(self, session: aiohttp.ClientSession, access_id: str, secret: str, region: str) -> None:
        self._session, self._id, self._secret, self._host = session, access_id, secret, HOSTS[region]
        self._token, self._expires = "", 0.0
        self._links: tuple[float, dict] = 0.0, {}

    async def _get(self, path: str, token: str = ""):
        """A signed request. Tuya's "Sign Requests" page: HMAC-SHA256 of ID, token, time, nonce, method, hash of the body, headers and path."""
        moment, salt = str(time.time_ns() // 1_000_000), secrets.token_hex(16)
        text = "".join((self._id, token, moment, salt, "\n".join(("GET", NO_BODY, "", path))))
        headers = {"client_id": self._id, "sign": hmac.digest(self._secret.encode(), text.encode(), "sha256").hex().upper(),
                   "sign_method": "HMAC-SHA256", "t": moment, "nonce": salt} | ({"access_token": token} if token else {})
        async with self._session.get(self._host + path, headers=headers, timeout=TIMEOUT) as response:
            answer = await response.json(content_type=None)
        if isinstance(answer, dict) and answer.get("success"):
            return answer["result"]
        code, reason = (answer.get("code", "http"), answer.get("msg", "no answer")) if isinstance(answer, dict) else ("http", "no answer")
        if code in (1010, 1011):  # the token is no longer good: get another one next time
            self._token = ""
        raise CloudError(code, reason)

    async def _download(self, url: str) -> bytes:
        if not url.startswith("https://"):
            raise CloudError("url", "the map address is not https")
        async with self._session.get(url, timeout=TIMEOUT) as answer:
            if answer.status != 200:
                raise CloudError(answer.status, "map file not available")
            data = await answer.content.read(MAX_FILE + 1)
            while len(data) <= MAX_FILE and (more := await answer.content.read(MAX_FILE + 1)):
                data += more
        if len(data) > MAX_FILE:
            raise CloudError("size", "map file is too big")
        return data

    async def _login(self) -> None:
        if not self._token or time.time() > self._expires:
            answer = await self._get("/v1.0/token?grant_type=1")
            self._token, self._expires = answer["access_token"], time.time() + answer["expire_time"] - 60

    async def saved_maps(self, device_id: str) -> list[SavedMap]:
        """The maps saved in the app's "Gerenciar mapas", newest first. "collect_recode" is Tuya's own spelling."""
        await self._login()
        found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/list?file_type=collect_recode&page_no=1&page_size=20", self._token)
        maps = []
        for item in found.get("datas") or []:
            number = str(item.get("extend", "")).split(":")[1:2]  # "pmmm_bin_285_.txt:285:"
            if number and number[0].isdecimal():
                maps.append(SavedMap(str(item["id"]), int(number[0]), int(item["time"]), str(item.get("file_name") or "")))
        return sorted(maps, key=lambda m: -m.time)

    async def cleanings(self, device_id: str) -> list[Cleaning]:
        """Past cleanings, newest first. Extend: "22_20261226_200230_11_12_591_3125_12.txt" = number, date and time by the robot (can be
        wrong), minutes, m2, size of the map, size of the path."""
        await self._login()
        found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/list?file_type=pic&page_no=1&page_size=100", self._token)
        result = []
        for item in found.get("datas") or []:
            part = str(item.get("extend", "")).split("_")
            if len(part) >= 8 and all(p.isdecimal() for p in part[3:7]):
                minutes, area, layout, path = map(int, part[3:7])
                # The robot loses the hour in some records (6 minutes for 61 m2).
                result.append(Cleaning(str(item["id"]), int(item["time"]), minutes + 60 if minutes * 3 < area else minutes, area, layout, path))
        return sorted(result, key=lambda c: -c.time)

    async def cleaning_files(self, device_id: str, cleaning: Cleaning) -> tuple[bytes, bytes]:
        await self._login()
        found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/download?id={cleaning.record}", self._token)
        raw = await self._download(str(found.get("app_map", "")))
        return raw[: cleaning.layout_size], raw[cleaning.layout_size : cleaning.layout_size + cleaning.path_size]

    async def saved_map_file(self, device_id: str, record: str) -> bytes:
        """The saved map in the same format as the current one, to show it."""
        await self._login()
        found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/download?id={record}", self._token)
        return await self._download(str(found.get("robot_map", "")))

    async def saved_map_link(self, device_id: str, record: str) -> str:
        """An address valid for 1 hour, for the robot to download the map."""
        await self._login()
        found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/download?id={record}", self._token)
        if not str(found.get("app_map", "")).startswith("https://"):
            raise CloudError("no-map", "the saved map has no file")
        return found["app_map"]

    async def files(self, device_id: str, live: bool = False) -> tuple[bytes, bytes]:
        """The map and the path. The path is empty when there is none. Live: use the same links for a while, as they keep giving the
        newest files, and fail when the path does not come, so that it does not disappear for a moment."""
        until, urls = self._links
        self._links = 0.0, {}  # a link that fails is not used again
        if not live or time.time() > until:
            await self._login()
            found = await self._get(f"/v1.0/users/sweepers/file/{device_id}/realtime-map", self._token)
            urls = {item.get("map_type"): item.get("map_url") or "" for item in found or []}
            until = time.time() + 300
        if not urls.get(LAYOUT):
            raise CloudError("no-map", "the robot has not sent a map")
        layout = await self._download(urls[LAYOUT])
        try:
            route = await self._download(urls[ROUTE]) if urls.get(ROUTE) else b""
        except (CloudError, aiohttp.ClientError, TimeoutError):
            if live:
                raise
            route = b""
        self._links = until, urls
        return layout, route
