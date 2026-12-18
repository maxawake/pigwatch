import asyncio
import math
from uuid import UUID

from aiohttp import ClientError
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from yarl import URL

DOMAIN = "pigwatch"
HOUSES = (1, 2, 3)


class PigwatchError(HomeAssistantError):
    """The monitor could not process a request."""


def validate(data):
    UUID(data["instance_id"])
    if [row["house"] for row in data["houses"]] != list(HOUSES):
        raise ValueError
    online = data["camera_online"]
    if type(online) is not bool or not 0 < data["max_hours"] < math.inf:
        raise ValueError
    if online and (data["visible"] not in range(4) or (data["fps"] is not None and not 0 <= data["fps"] < math.inf)):
        raise ValueError
    for row in data["houses"]:
        if type(row["pad_due"]) is not bool or not 0 <= row["hours"] < math.inf:
            raise ValueError
        if online and row["occupants"] not in range(4):
            raise ValueError
    return data


class Client:
    def __init__(self, hass, config):
        self.session = async_get_clientsession(hass)
        self.key = config["api_key"]
        self.url = URL.build(scheme="https" if config["ssl"] else "http",
                             host=config["host"], port=config["port"], path="/api/v1")

    async def request(self, method, path, instance=None):
        headers = {"Authorization": f"Bearer {self.key}"}
        if instance:
            headers["X-Pigwatch-Instance"] = instance
        try:
            async with asyncio.timeout(5), self.session.request(
                method, self.url / path, allow_redirects=False, headers=headers
            ) as response:
                if response.status in (401, 403):
                    raise ConfigEntryAuthFailed("Invalid Pigwatch API key")
                if method == "POST" and response.status == 204:
                    return
                if method == "GET" and response.status == 200:
                    return validate(await response.json())
                raise PigwatchError(f"Unexpected Pigwatch response (HTTP {response.status})")
        except (ClientError, TimeoutError, ValueError, TypeError, KeyError, AttributeError) as err:
            raise PigwatchError("Cannot read a valid response from Pigwatch") from err

    async def status(self):
        return await self.request("GET", "status")

    async def reset(self, house, instance):
        await self.request("POST", f"houses/{house}/reset", instance)
