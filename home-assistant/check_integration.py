"""Run from the repo root with a separate Home Assistant Core Python environment."""

import asyncio
import shutil
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import yaml
from aiohttp import ThreadedResolver

from homeassistant import bootstrap, config_entries, loader, setup
from homeassistant.core import HomeAssistant

SERVER = """
import socket, sys, time, uvicorn
from pigwatch.api import create_app
from pigwatch.store import connect, update

app = create_app("test-key", sys.argv[1])
db = connect(sys.argv[1])
now = time.time()
update(db, now, 0, [(1, "set=2")])
update(db, now, 43200, sightings=[(1, "visible", None, 1, 2, now, now)], fps=9.7)
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
print(sock.getsockname()[1], flush=True)
uvicorn.run(app, fd=sock.fileno(), log_level="warning")
"""


async def check(hass, port, path):
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await loader.async_get_custom_components(hass)
    await bootstrap.async_load_base_functionality(hass)
    for component in ("sensor", "binary_sensor", "button"):
        assert await setup.async_setup_component(hass, component, {})
    flow = hass.config_entries.flow
    result = await flow.async_init("pigwatch", context={"source": "user"})
    config = dict(host="127.0.0.1", port=port, ssl=False, api_key="wrong")
    result = await flow.async_configure(result["flow_id"], config)
    assert result["errors"]["base"] == "invalid_auth", result
    config["api_key"] = "test-key"
    result = await flow.async_configure(result["flow_id"], config)
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    entry = result["result"]
    states = hass.states
    assert len(states.async_all()) == 18, states.async_all()
    card = yaml.safe_load(Path("home-assistant/card.yaml").read_text())
    automation = yaml.safe_load(Path("home-assistant/automation.yaml").read_text())
    for item in card["cards"][1:4] + card["cards"][-1]["cards"]:
        assert states.get(item["entity"]), item
    for entity_id in automation["triggers"][0]["entity_id"]:
        assert states.get(entity_id), entity_id
    assert states.is_state("binary_sensor.pigwatch_h1_occupied", "on"), states.async_all()
    assert states.is_state("binary_sensor.pigwatch_h1_pad_due", "on")
    assert float(states.get("sensor.pigwatch_h1_usage").state) == 24
    await hass.services.async_call("button", "press", {"entity_id": "button.pigwatch_h1_reset"}, blocking=True)
    assert float(states.get("sensor.pigwatch_h1_usage").state) == 0
    assert states.is_state("binary_sensor.pigwatch_h1_pad_due", "off")
    assert states.is_state("sensor.pigwatch_h1_occupants", "2")
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM sightings")
    db.close()
    await entry.runtime_data.async_refresh()
    assert states.is_state("binary_sensor.pigwatch_camera", "off")
    assert states.is_state("binary_sensor.pigwatch_h1_occupied", "unavailable")
    assert float(states.get("sensor.pigwatch_h1_usage").state) == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


async def main():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "test.sqlite3"
        shutil.copytree("custom_components", Path(directory) / "custom_components")
        process = await asyncio.create_subprocess_exec(
            ".venv/bin/python", "-c", SERVER, str(path), stdout=asyncio.subprocess.PIPE
        )
        hass = HomeAssistant(directory)
        try:
            with patch("homeassistant.helpers.aiohttp_client._async_get_or_create_resolver", return_value=ThreadedResolver()):
                await check(hass, int(await process.stdout.readline()), path)
        finally:
            if process.returncode is None:
                process.terminate()
            await process.wait()
            await hass.async_stop(force=True)


if __name__ == "__main__":
    asyncio.run(main())
