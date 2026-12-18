from dataclasses import dataclass
from math import dist

import cv2
import numpy as np

from pigwatch.coats import Coats
from pigwatch.log import logger
from pigwatch.paths import IMAGES


@dataclass
class Track:
    point: tuple = None
    seen: float = None
    house: int = 0
    state: str = "unknown"
    hits: int = 0
    mixed: bool = False
    origin: int = 0
    name: str = ""
    prior: Track | None = None


class Tracker:
    def __init__(self, zones, counts, delay=2):
        self.zones = zones
        self.delay = delay
        self.outside_since = None
        self.outside_hits = 0
        self.tracks = [Track(state="hidden", house=h) for h, n in enumerate(counts, 1) for _ in range(n)]
        self.tracks.extend(Track() for _ in range(3 - len(self.tracks)))

    def counts(self):
        houses = [p.house if p.state == "hidden" else p.origin for p in self.tracks]
        return [houses.count(h) for h in (1, 2, 3)]

    def area(self, point):
        a, b = point
        matches = {h for h, (x, y, w, d) in self.zones if x <= a < x + w and y <= b < y + d}
        return next(iter(matches)) if len(matches) == 1 else 0

    def outside(self, point):
        a, b = point
        return not any(x <= a < x+w and y <= b < y+h for _, (x, y, w, h) in self.zones)

    def step(self, points, t, names=None, confident=False):
        names = names or [""] * len(points)
        events = []
        if confident and len(set(names)) == 3 and all(names) and self.zones and all(self.outside(q) for q in points):
            if self.outside_since is None:
                self.outside_since = t
                self.outside_hits = 0
            self.outside_hits += 1
            if self.outside_hits >= 3 and t - self.outside_since >= 1 and any(self.counts()):
                for h, n in enumerate(self.counts(), 1):
                    events.extend([(h, "exit")] * n)
                self.tracks = [Track(point=q, seen=t, state="visible", hits=3, name=n) for q, n in zip(points, names)]
                logger.warning("All three coats visible outside for one second. Correcting occupancy.")
                return events
        else:
            self.outside_since = None
        free = set(range(len(points)))
        pairs = {}
        active = [i for i, p in enumerate(self.tracks) if p.state in ("visible", "missing", "new")]
        choices = sorted(
            (dist(self.tracks[i].point, q), i, j) for i in active for j, q in enumerate(points)
            if not names[j] or names[j] == self.tracks[i].name
        )
        for distance, i, j in choices:
            limit = 100 if names[j] else 42
            if distance <= limit and i not in pairs and j in free:
                pairs[i] = j
                free.remove(j)
        for i in active:
            p = self.tracks[i]
            if i in pairs:
                continue
            if p.state == "new":
                self.tracks[i] = p.prior or Track()
                continue
            p.state = "missing"
            for k, j in pairs.items():
                if dist(p.point, points[j]) < 45:
                    p.mixed = self.tracks[k].mixed = True
            if t - p.seen >= self.delay:
                if p.house and not p.mixed:
                    p.state = "hidden"
                    events.append((p.house, "enter"))
                else:
                    p.state = "unknown"
        for j in sorted(free, key=lambda j: not self.area(points[j])):
            area = self.area(points[j])
            hidden = [i for i, p in enumerate(self.tracks) if p.state == "hidden" and i not in pairs]
            unknown = [i for i, p in enumerate(self.tracks) if p.state == "unknown" and i not in pairs]
            if names[j]:
                if any(p.state == "missing" and p.name == names[j] for p in self.tracks):
                    continue
                named = [i for i in hidden if self.tracks[i].name == names[j]]
                hidden = named or [i for i in hidden if not self.tracks[i].name]
                if named:
                    unknown = []
            # A pig may emerge on the opposite side of the same house.
            returning = [i for i in hidden if names[j] and self.tracks[i].name == names[j]
                         and dist(self.tracks[i].point, points[j]) <= 100]
            same = [i for i in hidden if area and self.tracks[i].house == area]
            if not returning and not same and not unknown and len({self.tracks[i].house for i in hidden}) > 1:
                continue
            # A distant coat match alone cannot establish that a seeded house emptied.
            options = returning or same or unknown
            if not names[j] and self.zones:
                options = options or hidden
            if options:
                i = options[0]
                origin = self.tracks[i].house if i in hidden else 0
                self.tracks[i] = Track(state="new", origin=origin, prior=self.tracks[i] if origin else None)
                pairs[i] = j
        for i, j in pairs.items():
            p = self.tracks[i]
            p.point, p.seen, p.name = points[j], t, names[j]
            p.house = self.area(p.point)
            p.hits += 1
            if p.hits >= 3:
                if p.origin:
                    events.append((p.origin, "exit"))
                    p.origin = 0
                    p.prior = None
                p.state = "visible"
            if not p.house:
                p.mixed = False
        return sorted(events, key=lambda e: e[1] == "enter")


def gray(frame):
    return cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)


class LastSeen:
    def __init__(self, config, counts):
        self.config = config
        self.zones = [(item["house"], item["box"]) for item in config.get("areas", [])]
        self.automatic = "areas" not in config
        self.next_layout = 0
        self.cage = config.get("cage", [20, 72, 590, 176])
        self.refs = [gray(cv2.resize(cv2.imread(str(IMAGES / path)), (640, 360))) for path in config.get("references", [])]
        self.restart(counts)

    def restart(self, counts):
        self.coats = Coats(self.config) if "coats" in self.config else None
        self.tracker = Tracker(self.zones, counts, self.config.get("delay", 2))
        self.current = None
        self.paused = False
        self.resume = 0

    def rows(self, t, wall):
        for i, p in enumerate(self.tracker.tracks, 1):
            stamp = wall - (t - p.seen) if p.seen is not None else None
            yield i, p.state, p.house, *(p.point or (None, None)), stamp, wall

    def refresh_layout(self, view, t):
        from pigwatch.houses import detect, library

        boxes = detect(view, library())
        if len(boxes) != 3:
            logger.warning("House layout unresolved. Pausing new entries and retrying in five seconds.")
            boxes = {}
        self.next_layout = t + (self.config.get("layout_interval", 300) if boxes else 5)
        zones = [(h, [x-6, y-6, w+12, d+12]) for h, (x, y, w, d) in boxes.items()]
        if zones != self.zones:
            self.zones = self.tracker.zones = zones
            for p in self.tracker.tracks:
                if p.state != "hidden":
                    p.house = 0

    def process(self, frame, t, annotate=True):
        view = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
        if self.automatic and t >= self.next_layout:
            self.refresh_layout(view, t)
        boxes = []
        if self.coats:
            boxes = self.coats.locate(view, t, self.tracker)
        else:
            img = gray(view)
            differences = [cv2.absdiff(img, ref) for ref in self.refs]
            match = int(np.argmin([np.mean(d) for d in differences]))
            mask = cv2.threshold(differences[match], self.config.get("contrast", 24), 255, cv2.THRESH_BINARY)[1]
            x, y, w, h = self.cage
            mask = mask[y : y + h, x : x + w]
            if np.mean(mask) > 45 or match != self.current:
                self.current = match
                self.resume = t + 1
                if not self.paused:
                    self.paused = True
                    for p in self.tracker.tracks:
                        if p.state != "hidden":
                            p.state = "hidden" if p.origin else "unknown"
                            p.house, p.origin = p.origin, 0
                    if annotate:
                        self.draw_boxes(view, [], [])
                    return view, [(0, "reference_change")]
            if t < self.resume:
                if annotate:
                    self.draw_boxes(view, [], [])
                    cv2.putText(view, "Waiting for stable reference", (20, 280), 0, 0.6, (0, 200, 255), 2)
                return view, []
            self.paused = False
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
            for a, b, width, height, size in cv2.connectedComponentsWithStats(mask)[2][1:].tolist():
                if self.config.get("min_area", 125) <= size <= self.config.get("max_area", 2600):
                    boxes.append((x + a, y + b, width, height))
        points = [(a + w // 2, b + h // 2) for a, b, w, h in boxes]
        names = [self.coats.labels[box] if self.coats else "" for box in boxes]
        if annotate:
            self.draw_boxes(view, boxes, names)
        if len(points) > 3:
            for p in self.tracker.tracks:
                p.mixed = True
            cv2.putText(view, "Too many candidates", (20, 280), 0, 0.6, (0, 200, 255), 2)
            return view, []
        confident = self.coats is not None and self.coats.confident
        events = self.tracker.step(points, t, names, confident)
        if not annotate:
            return view, events
        for i, p in enumerate(self.tracker.tracks, 1):
            label = f"{i} {p.name or 'Pig'} {p.state}" + (f" H{p.house}" if p.house else "")
            cv2.putText(view, label, (12 + 205 * (i - 1), 335), 0, 0.5, (245, 245, 245), 1)
            if p.point and p.state == "visible":
                cv2.putText(view, str(i), p.point, 0, 0.55, (0, 180, 255), 2)
        return view, events

    def draw_boxes(self, view, boxes, names):
        x, y, w, h = self.cage
        color = (220, 100, 255)
        cv2.rectangle(view, (x, y), (x+w-1, y+h-1), color, 1)
        cv2.putText(view, "ROI", (x+2, max(14, y-5)), 0, 0.48, color, 1, cv2.LINE_AA)
        for house, (a, b, width, height) in self.zones:
            cv2.rectangle(view, (a, b), (a + width, b + height), (255, 190, 60), 1)
            cv2.putText(view, f"H{house}", (a, b - 3), 0, 0.45, (255, 190, 60), 1)
        for (a, b, w, h), name in zip(boxes, names):
            cv2.rectangle(view, (a, b), (a + w, b + h), (50, 230, 120), 2)
            label = name or "Pig"
            y = max(15, b - 4)
            if any(x < a + w and a < x + width and top < b and top + height > y - 12
                   for x, top, width, height in boxes):
                y = min(view.shape[0] - 4, b + h + 16)
            cv2.putText(view, label, (a, y), 0, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(view, label, (a, y), 0, 0.45, (50, 255, 140), 1, cv2.LINE_AA)
