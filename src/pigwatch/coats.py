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


def folder_samples(name, infrared=False):
    folder = IMAGES / "coats" / name
    if infrared:
        folder /= "ir"
    if not folder.is_dir():
        return []
    patches = []
    for path in sorted(folder.iterdir()):
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            patch = cv2.imread(str(path))
            if patch is None:
                logger.warning("Skipping unreadable sample %s", path)
            else:
                patches.append(patch)
    return patches


def decode(src):
    raw = base64.b64decode(src.removeprefix("data:image/png;base64,"))
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def match(frame, patch, cage, prev, radius=22):
    x, y, w, h = cage
    ph, pw = patch.shape[:2]
    a, b, c, d = x, y, x+w, y+h
    if prev:
        u, v = prev
        a, b = max(a, u-radius-pw//2), max(b, v-radius-ph//2)
        c, d = min(c, u+radius+1+pw//2), min(d, v+radius+1+ph//2)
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
        self.confident = False
        for sample in config["coats"]:
            if "images" in sample:
                patches = [decode(src) for src in sample["images"]]
            else:
                patches = folder_samples(sample["name"], config.get("infrared", False))
                if not patches:
                    logger.warning("No usable samples for %s in this lighting mode", sample["name"])
                    continue
            self.samples.append((patches, sample["local"], sample["global"], sample.get("name", "")))
        if config["coats"] and not self.samples:
            raise SystemExit("No usable coat samples. Check data/images/coats and the selected lighting mode.")
        self.previous = [None] * len(self.samples)

        self.preferred = [None] * len(self.samples)
        self.next_global = [0.0] * len(self.samples)
        self.next_house = [0.0] * len(self.samples)
        self.global_interval = config.get("global_interval", 5)
        self.unknown_interval = config.get("unknown_interval", 0.6)
        self.house_interval = config.get("house_interval", 0.2)

    def searches(self, i, name, t, tracker):
        prev = self.previous[i]
        if tracker is None:
            return [(prev, 22)]
        track = next((p for p in tracker.tracks if name and p.name == name and p.state != "unknown"), None)
        if track and track.state == "missing":
            return [(track.point, min(72, 22 + int(110 * (t - track.seen))))]
        if prev and t < self.next_global[i]:
            return [(prev, 22)]

        # Seeded occupants have no names until we see them leave.
        houses = set()
        if track and track.state == "hidden":
            houses.add(track.house)
        elif not track and not prev and all(p.state in ("visible", "hidden") for p in tracker.tracks):
            houses = {p.house for p in tracker.tracks if p.state == "hidden" and not p.name}
        # A pig can walk straight through a house. Give a quick return priority over a full scan.
        recent = track and track.state == "hidden" and t - track.seen < tracker.delay + 0.8
        if not recent and t >= self.next_global[i]:
            interval = self.global_interval if houses or prev else self.unknown_interval
            self.next_global[i] = t + interval
            return [(None, 0)]
        if houses and (recent or t >= self.next_house[i]):
            self.next_house[i] = t + self.house_interval
            return [((x + w//2, y + h//2), max(w, h)//2 + 20)
                    for house, (x, y, w, h) in tracker.zones if house in houses]
        return []

    def best_match(self, frame, i, searches, limit):
        patches = self.samples[i][0]
        preferred = self.preferred[i]
        best = (float("inf"), None, None)
        order = range(len(patches))
        if preferred is not None:
            order = [preferred] + [j for j in order if j != preferred]
        for j in order:
            for center, radius in searches:
                error, box = match(frame, patches[j], self.cage, center, radius)
                if error < best[0]:
                    best = error, box, j
            if j == preferred and best[0] <= 0.65 * limit:
                break
        return best

    def locate(self, frame, t=0, tracker=None):
        found = []
        self.labels.clear()
        for i, (_, nearby, distant, name) in enumerate(self.samples):
            searches = self.searches(i, name, t, tracker)
            if not searches:
                continue
            fresh = self.previous[i] is None
            limit = distant if fresh or searches[0][0] is None else nearby
            rms, box, index = self.best_match(frame, i, searches, limit)
            if not fresh and searches[0][0] is None and rms > distant:
                # A stricter global check must not discard a valid local track.
                rms, box, index = self.best_match(frame, i, [(self.previous[i], 22)], nearby)
                limit = nearby
            if rms <= limit:
                a, b, pw, ph = box
                point = (a+pw//2, b+ph//2)
                found.append((fresh, rms / nearby, i, point, box, index))
            else:
                self.previous[i] = None
                if not fresh:
                    self.next_global[i] = t
        boxes = []
        accepted = []
        for fresh, error, i, point, box, index in sorted(found):
            if duplicate(point, box[3], fresh, error, accepted):
                self.previous[i] = None
                self.next_global[i] = min(self.next_global[i], t + self.unknown_interval)
                continue
            if fresh:
                self.next_global[i] = t + self.global_interval
            self.previous[i] = point
            self.preferred[i] = index
            accepted.append((point, box[3]))
            boxes.append(box)
            self.labels[box] = self.samples[i][3]
        self.confident = len(boxes) == 3 and all(item[1] < 0.85 for item in found)
        return boxes
