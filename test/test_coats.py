import json
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from pigwatch.coats import Coats, decode, load_profiles
from pigwatch.paths import CONFIG, IMAGES


class Profiles(unittest.TestCase):
    def setUp(self):
        self.data = {"pigs": []}
        for name in ("Loki", "Dolly", "Poppy"):
            files = sorted((IMAGES / "coats" / name).glob("*.png"))
            day = ["data:image/png;base64," + base64.b64encode(p.read_bytes()).decode() for p in files]
            self.data["pigs"].append({"name": name, "day": day, "ir": []})
        self.config = json.loads((CONFIG / "config.json").read_text())

    def profiles(self, ir=False):
        with patch.object(Path, "read_text", return_value=json.dumps(self.data)):
            return load_profiles(self.config, "pigs.json", ir)

    def test_numbered_folders(self):
        with tempfile.TemporaryDirectory() as folder, patch("pigwatch.coats.IMAGES", Path(folder)):
            base = Path(folder) / "coats" / "Loki"
            (base / "ir").mkdir(parents=True)
            for name, value in (("012.png", 12), ("001.PNG", 1), ("ir/001.png", 99)):
                cv2.imwrite(str(base / name), np.full((16, 18, 3), value, np.uint8))
            (base / "notes.txt").write_text("ignore")
            cfg = {"coats": self.config["coats"][:1]}
            self.assertEqual([p[0, 0, 0] for p in Coats(cfg).samples[0][0]], [1, 12])
            cfg["infrared"] = True
            self.assertEqual([p[0, 0, 0] for p in Coats(cfg).samples[0][0]], [99])

    def test_names(self):
        for config in (self.config, self.profiles()):
            self.assertEqual([sample[3] for sample in Coats(config).samples], ["Loki", "Dolly", "Poppy"])

    def test_samples(self):
        match = Coats(self.profiles())
        for html, disk in zip(match.samples, Coats(self.config).samples, strict=True):
            for example, patch in zip(html[0], disk[0], strict=True):
                np.testing.assert_array_equal(example, patch)

    def test_stacked_pigs(self):
        frame = np.zeros((360, 640, 3), np.uint8)
        detector = Coats(self.config)
        for name, x, y in (("coats/Loki/017.png", 210, 100), ("coats/Dolly/003.png", 204, 117),
                           ("coats/Poppy/004.png", 100, 120)):
            image = cv2.imread(str(IMAGES / name))
            h, w = image.shape[:2]
            frame[y:y+h, x:x+w] = image
        detector.locate(frame)
        self.assertCountEqual(detector.labels.values(), ["Loki", "Dolly", "Poppy"])

    def test_overlapping_matches(self):
        detector = Coats(self.config)
        detector.samples = [([None], 25, 22, name) for name in ("Loki", "Dolly")]
        with patch("pigwatch.coats.match", side_effect=[(1, (100, 100, 30, 30)), (2, (102, 120, 30, 30))]):
            self.assertEqual(detector.locate(None), [(100, 100, 30, 30)])

    def test_infrared(self):
        with self.assertRaises(SystemExit):
            self.profiles(True)
        self.data["pigs"][0]["ir"] = self.data["pigs"][1]["day"]
        detector = Coats(self.profiles(True))
        self.assertEqual(len(detector.samples), 1)
        self.assertEqual(len(detector.samples[0][0]), len(self.data["pigs"][0]["ir"]))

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
