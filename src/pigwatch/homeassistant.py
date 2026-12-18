"""Outbound Home Assistant REST calls for notifications and the optional dashboard."""

import json
import os
import time
from datetime import datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pigwatch.log import logger


def request(endpoint, data=None):
    url = os.environ["HA_URL"].rstrip("/") + "/api/" + endpoint
    headers = {"Authorization": "Bearer " + os.environ["HA_TOKEN"], "Content-Type": "application/json"}
    body = json.dumps(data).encode() if data is not None else None
    with urlopen(Request(url, body, headers), timeout=5) as response:
        return json.loads(response.read() or b"null")


def notify(h, hours):
    title = f"Guinea pigs · House {h}" if h else "Pigwatch test"
    message = f"Change the pad in house {h}. Usage is {hours:.2f} pig-hours." if h else "Connection successful."
    data = {"title": title, "message": message, "notification_id": f"pigwatch_{h}"}
    request("services/persistent_notification/create", data)


def button_time(house):
    entity = f"input_button.pigwatch_reset_h{house}"
    try:
        state = request("states/" + entity)["state"]
    except HTTPError as error:
        if error.code != 404:
            raise
        logger.warning("Missing Home Assistant helper %s", entity)
        return None
    if state == "unavailable":
        return None
    if state == "unknown":
        return 0
    return datetime.fromisoformat(state).timestamp()


def publish(db, house, limit):
    count, seconds = db.execute("SELECT n, seconds FROM pads WHERE h=?", (house,)).fetchone()
    updated = db.execute("SELECT max(updated) FROM sightings").fetchone()[0]
    online = updated is not None and time.time() - updated < 15
    occupancy = f"Occupied · {count}" if count else "Empty"
    attrs = {
        "friendly_name": f"Pigwatch H{house}",
        "unit_of_measurement": "pig-h",
        "icon": "mdi:home-account" if count else "mdi:home-outline",
        "occupancy": occupancy if online else "Camera offline",
        "occupants": count if online else None,
        "occupied": bool(count) if online else None,
        "pad": "Change pad" if seconds >= limit * 3600 else "Pad OK",
        "limit": limit,
        "last_sample": updated
    }
    request(f"states/sensor.pigwatch_h{house}", {"state": f"{seconds / 3600:.3f}", "attributes": attrs})
