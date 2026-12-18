import json
import os
import tempfile
import time
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pigwatch.pigwatch as app


class Dashboard(unittest.TestCase):
    @patch.dict(os.environ, {"HA_URL": "http://ha.test:8123/", "HA_TOKEN": "dummy", "MAX_HOURS": "24"})
    @patch("pigwatch.homeassistant.urlopen")
    def test_press_and_publish(self, send):
        states = {1: "unknown", 2: "2020-01-01T10:00:00+00:00", 3: "unavailable"}
        sensors = {}
        dismissed = []

        def respond(req, timeout):
            self.assertEqual(req.get_header("Authorization"), "Bearer dummy")
            self.assertTrue(req.full_url.startswith("http://ha.test:8123/api/"))
            path = req.full_url.split("/api/")[1]
            response = {}
            if req.get_method() == "GET":
                h = int(path[-1])
                self.assertEqual(path, f"states/input_button.pigwatch_reset_h{h}")
                response["state"] = states[h]
            elif path.startswith("states/sensor."):
                sensors[path] = json.loads(req.data)
            else:
                self.assertEqual(path, "services/persistent_notification/dismiss")
                dismissed.append(json.loads(req.data))
            stream = MagicMock()
            stream.__enter__.return_value.read.return_value = json.dumps(response).encode()
            return stream

        send.side_effect = respond
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pads.sqlite3"
            with closing(app.connect(path)) as db:
                now = time.time()
                app.update(db, now, 0, [(1, "enter"), (2, "enter"), (2, "enter")])
                app.update(db, now, 43200, sightings=[(1, "hidden", 1, None, None, None, now)])
                app.sync_dashboard(db)
                self.assertEqual(len(sensors), 3)
                self.assertEqual(sensors["states/sensor.pigwatch_h2"]["state"], "24.000")
                self.assertEqual(sensors["states/sensor.pigwatch_h2"]["attributes"]["pad"], "Change pad")
                self.assertFalse(sensors["states/sensor.pigwatch_h3"]["attributes"]["occupied"])
                self.assertFalse(dismissed)
                states[2] = datetime.now(UTC).isoformat()
                app.sync_dashboard(db)
                sensor = sensors["states/sensor.pigwatch_h2"]
                self.assertEqual(sensor["state"], "0.000")
                self.assertEqual(sensor["attributes"]["occupants"], 2)
                self.assertEqual(sensors["states/sensor.pigwatch_h1"]["state"], "12.000")
                app.update(db, now, 1800)
            with closing(app.connect(path)) as db:
                app.sync_dashboard(db)
                self.assertEqual(sensors["states/sensor.pigwatch_h2"]["state"], "1.000")
                self.assertEqual(dismissed, [{"notification_id": "pigwatch_2"}])
                self.assertEqual(db.execute("SELECT alert FROM pads WHERE h=2").fetchone(), ("armed",))
                self.assertEqual(db.execute("SELECT count(*) FROM events WHERE action='reset'").fetchone(), (1,))

    def test_no_reset_on_stale_press(self):
        with closing(app.connect(":memory:")) as db:
            self.assertFalse(app.apply_press(db, 3, 10))
            app.update(db, 20, 0, [(3, "reset")])
            self.assertFalse(app.apply_press(db, 3, 15))
            self.assertFalse(app.apply_press(db, 3, None))
