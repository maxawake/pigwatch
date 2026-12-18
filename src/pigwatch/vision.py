import cv2
import numpy as np


class Door:
    def __init__(self, spec):
        self.house = spec["house"]
        self.boxes = spec["boxes"]
        self.threshold = spec.get("contrast", 18)
        self.coverage = spec.get("coverage", 0.25)
        self.bg = [None, None]
        self.active = [False, False]
        self.clear = 0
        self.ready = False
        self.path = []
        self.started = None

    def detect(self, gray, frame, t):
        mask = 0
        for i, (x, y, w, h) in enumerate(self.boxes):
            patch = gray[y:y+h, x:x+w].astype("float32")
            if self.bg[i] is None:
                self.bg[i] = patch.copy()
            fraction = np.mean(np.abs(patch - self.bg[i]) > self.threshold)
            self.active[i] = fraction > self.coverage * (0.6 if self.active[i] else 1)
            if self.active[i]:
                mask |= 1 << i
            else:
                cv2.accumulateWeighted(patch, self.bg[i], 0.03)
            color = (0, 100, 255) if self.active[i] else (90, 225, 100)
            cv2.rectangle(frame, (x, y), (x+w, y+h), color, 1)
            cv2.putText(frame, str(self.house) + "OD"[i], (x, y-2), 0, 0.36, color, 1)
        return self.step(mask, t)

    def step(self, mask, t):
        self.clear = 0 if mask else self.clear + 1
        if not self.ready:
            self.ready = self.clear >= 3
            return
        if mask:
            if not self.path:
                self.started = t
            if not self.path or mask != self.path[-1]:
                self.path.append(mask)
            if t - self.started > 12:
                self.ready = False
                self.path = []
                self.bg = [None, None]
                return "blocked"
        elif self.clear >= 2 and self.path:
            path, self.path = self.path, []
            if path == [1, 3, 2]:
                return "enter"
            if path == [2, 3, 1]:
                return "exit"
            if 3 in path and path[0] != path[-1] or path[0] == 3 or {1, 2} <= set(path):
                return "ambiguous"


class Vision:
    def __init__(self, specs):
        self.specs = specs
        self.restart()

    def restart(self):
        self.doors = [Door(spec) for spec in self.specs]
        self.previous = None
        self.settle = 0

    def process(self, frame, t):
        frame = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (3, 3), 0)
        small = gray[::5, ::5]
        events = []
        if self.previous is not None and np.mean(cv2.absdiff(small, self.previous) > 22) > 0.35:
            self.restart()
            self.settle = t + 2
            events.append((0, "lighting"))
        self.previous = small.copy()
        if t >= self.settle:
            for door in self.doors:
                action = door.detect(gray, frame, t)
                if action:
                    events.append((door.house, action))
        return frame, events
