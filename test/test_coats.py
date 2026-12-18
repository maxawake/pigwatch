import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from pigwatch.coats import Coats, decode, load_profiles
from pigwatch.paths import CONFIG, ROOT


class Profiles(unittest.TestCase):
    def setUp(self):
        html = (ROOT / "web/teach_pigs.html").read_text()
        self.data = json.loads(re.search(r"let data=(.+)", html)[1])
        self.config = json.loads((CONFIG / "config.json").read_text())

    def profiles(self, ir=False):
        with patch.object(Path, "read_text", return_value=json.dumps(self.data)):
            return load_profiles(self.config, "pigs.json", ir)

    def test_names(self):
        for config in (self.config, self.profiles()):
            self.assertEqual([sample[3] for sample in Coats(config).samples], ["Loki", "Dolly", "Poppy"])

    def test_samples(self):
        match = Coats(self.profiles())
        for html, disk in zip(match.samples, Coats(self.config).samples, strict=True):
            for example, patch in zip(html[0], disk[0], strict=True):
                np.testing.assert_array_equal(example, patch)

    def test_infrared(self):
        with self.assertRaises(SystemExit):
            self.profiles(True)
        self.data["pigs"][0]["ir"] = self.data["pigs"][1]["day"]
        detector = Coats(self.profiles(True))
        self.assertEqual(len(detector.samples), 1)
        self.assertEqual(len(detector.samples[0][0]), 2)

    def test_different_sizes(self):
        pig = self.data["pigs"][0]
        pig["name"] = "Luna"
        pig["day"].append(self.data["pigs"][2]["day"][0])
        frame = np.zeros((360, 640, 3), np.uint8)
        detector = Coats(self.profiles())
        detector.samples = detector.samples[:1]
        for src in (pig["day"][0], pig["day"][-1]):
            frame.fill(0)
            image = decode(src)
            h, w = image.shape[:2]
            frame[120 : 120 + h, 180 : 180 + w] = image
            self.assertEqual(detector.locate(frame), [(180, 120, w, h)])
            self.assertEqual(detector.labels[180, 120, w, h], "Luna")
