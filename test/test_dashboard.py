import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from pigwatch.api import create_app
from pigwatch.store import connect, update


class Dashboard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "pads.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        with patch.dict(os.environ, MAX_HOURS="24"):
            app = create_app("secret", self.path)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/",
                                        headers={"Authorization": "Bearer secret"})
        self.addAsyncCleanup(self.client.aclose)

    async def status(self):
        response = await self.client.get("status")
        self.assertEqual(response.status_code, 200)
        return response.json()

    async def test_auth(self):
        with self.assertRaises(ValueError):
            create_app("", self.path)
        for key in ["", "Bearer wrong", "Basic secret"]:
            headers = {"Authorization": key}
            self.assertEqual((await self.client.get("status", headers=headers)).status_code, 401)
            self.assertEqual((await self.client.post("houses/1/reset", headers=headers)).status_code, 401)
        self.assertEqual((await self.client.post("houses/4/reset")).status_code, 422)
        wrong = await self.client.post("houses/1/reset", headers={"X-Pigwatch-Instance": "different"})
        self.assertEqual(wrong.status_code, 409)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    async def test_status_and_reset(self):
        before = await self.status()
        self.assertFalse(before["camera_online"])
        now = time.time()
        update(self.db, now, 0, [(1, "set=2"), (2, "set=1")])
        update(self.db, now, 43200, sightings=[(1, "visible", None, 1, 2, now, now)], fps=9.7)
        status = await self.status()
        self.assertTrue(status["camera_online"])
        self.assertEqual(status["visible"], 1)
        self.assertEqual(status["fps"], 9.7)
        self.assertEqual(status["houses"][0], dict(house=1, hours=24, occupants=2, pad_due=True))
        self.db.execute("UPDATE sightings SET updated=updated-20")
        self.db.commit()
        offline = await self.status()
        self.assertFalse(offline["camera_online"])
        self.assertIsNone(offline["houses"][0]["occupants"])
        self.assertIsNone(offline["fps"])
        self.assertTrue(offline["houses"][0]["pad_due"])
        self.assertEqual((await self.client.post("houses/1/reset")).status_code, 204)
        after = await self.status()
        self.assertEqual(after["houses"][0]["hours"], 0)
        self.assertFalse(after["houses"][0]["pad_due"])
        self.assertEqual(after["houses"][1]["hours"], 12)
        self.assertEqual(self.db.execute("SELECT occupants,hours FROM events WHERE action='reset'").fetchone(), (2, 24))
        update(self.db, now, 1800)
        self.assertEqual((await self.status())["houses"][0]["hours"], 1)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app("secret", self.path)),
                                     base_url=self.client.base_url, headers=self.client.headers) as restarted:
            self.assertEqual((await restarted.get("status")).json()["instance_id"], before["instance_id"])
