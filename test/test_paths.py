import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from pigwatch import houses, lastseen
from pigwatch.coats import Coats
from pigwatch.paths import CONFIG


class DataPaths(unittest.TestCase):
    def test_kitchen_images(self):
        coats = Coats(json.loads((CONFIG / "config.json").read_text()))
        for patches, _, _, name in coats.samples:
            self.assertTrue(patches, name)
            self.assertTrue(all(patch is not None for patch in patches), name)

    def test_apply_and_reload(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config"
            images = Path(folder) / "images"
            config.mkdir()
            images.mkdir()
            target = config / "areas.json"
            target.write_text('{"delay": 3}')
            frame = np.full((360, 640, 3), 95, np.uint8)
            boxes = {i: [100 * i, 100, 30, 30] for i in (1, 2, 3)}
            with patch.object(houses, "CONFIG", config), patch.object(houses, "IMAGES", images):
                houses.configure(frame, boxes)
            settings = json.loads(target.read_text())
            self.assertEqual(settings["delay"], 3)
            self.assertTrue(next(config.glob("areas-*.bak")).is_file())
            self.assertTrue((images / settings["references"][0]).is_file())
            with patch.object(lastseen, "IMAGES", images):
                tracker = lastseen.LastSeen(settings, [0, 0, 0])
            self.assertEqual(len(tracker.refs), 1)
