import base64
import json
from math import dist, sqrt
from pathlib import Path

import cv2
import numpy as np

from pigwatch.log import logger
from pigwatch.paths import IMAGES


def load_profiles(config, path, infrared=False):
    key = "ir" if infrared else "day"
    data = json.loads(Path(path).read_text())
    profiles = []
    for pig, settings in zip(data["pigs"], config["coats"], strict=True):
        if not pig[key]:
            logger.warning(f"No {key} examples for {pig['name']}. Skipping this profile.")
            continue
        profiles.append(dict(name=pig["name"], images=pig[key], local=settings["local"], **{"global": settings["global"]}))
    if not profiles:
        raise SystemExit(f"No {key} examples in {path}. Add examples in teach_pigs.html first.")
    return dict(config, coats=profiles)


def decode(src):
    raw = base64.b64decode(src.removeprefix("data:image/png;base64,"))
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def match(frame, patch, cage, prev):
    x, y, w, h = cage
    ph, pw = patch.shape[:2]
    a, b, c, d = x, y, x+w, y+h
    if prev:
        u, v = prev
        a, b = max(a, u-22-pw//2), max(b, v-22-ph//2)
        c, d = min(c, u+23+pw//2), min(d, v+23+ph//2)
    crop = frame[b:d, a:c]
    if ph > crop.shape[0] or pw > crop.shape[1]:
        return float("inf"), None
    score = cv2.matchTemplate(crop, patch, cv2.TM_SQDIFF)
    error, _, (u, v), _ = cv2.minMaxLoc(score)
    return sqrt(max(error, 0) / patch.size), (a+u, b+v, pw, ph)


def duplicate(point, height, fresh, error, accepted):
    for other, other_height in accepted:
        # Distinct patches can be close when one pig stands behind another.
        separated = abs(point[1] - other[1]) >= (height + other_height) / 2
        radius = 26 if fresh and not (separated and error < 0.6) else 18
        if dist(point, other) < radius:
            return True
    return False


class Coats:
    def __init__(self, config):
        self.cage = config.get("cage", [20, 72, 590, 176])
        self.samples = []
        self.labels = {}
        for sample in config["coats"]:
            if "images" in sample:
                patches = [decode(src) for src in sample["images"]]
            else:
                patches = [cv2.imread(str(IMAGES / file)) for file in [sample["file"]] + sample.get("extra", [])]
            self.samples.append((patches, sample["local"], sample["global"], sample.get("name", "")))
        self.previous = [None] * len(self.samples)

    def locate(self, frame):
        found = []
        self.labels.clear()
        for i, (patches, nearby, distant, name) in enumerate(self.samples):
            prev = self.previous[i]
            rms, box = min(match(frame, patch, self.cage, prev) for patch in patches)
            if rms <= (nearby if prev else distant):
                a, b, pw, ph = box
                point = (a+pw//2, b+ph//2)
                found.append((prev is None, rms / nearby, i, point, box))
            else:
                self.previous[i] = None
        boxes = []
        accepted = []
        # A second patch on an already tracked coat can look like another pig.
        for fresh, error, i, point, box in sorted(found):
            if duplicate(point, box[3], fresh, error, accepted):
                self.previous[i] = None
                continue
            self.previous[i] = point
            accepted.append((point, box[3]))
            boxes.append(box)
            self.labels[box] = self.samples[i][3]
        return boxes
