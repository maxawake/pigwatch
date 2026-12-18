import unittest
from unittest.mock import patch

import cv2
import numpy as np

from pigwatch.lastseen import LastSeen, Tracker
from pigwatch.pigwatch import connect, update

zones = [(1, [80, 120, 55, 60]), (2, [180, 120, 55, 60]), (3, [280, 120, 55, 60])]


class LastSeenTest(unittest.TestCase):
    def setUp(self):
        self.tracker = Tracker(zones, [0, 0, 0])

    def visible(self, points):
        for i in range(3):
            self.tracker.step(points, i * 0.1)

    def test_outside(self):
        self.visible([(400, 150)])
        self.assertEqual(self.tracker.step([], 3), [])
        self.assertEqual(self.tracker.tracks[0].state, "unknown")

    def test_short_loss(self):
        self.visible([(100, 150)])
        self.assertEqual(self.tracker.step([], 1), [])
        self.assertEqual(self.tracker.step([(101, 151)], 1.5), [])
        self.assertEqual(self.tracker.counts(), [0, 0, 0])

    def test_merge(self):
        self.visible([(90, 150), (120, 150)])
        self.tracker.step([(105, 150)], 0.4)
        self.assertEqual(self.tracker.step([], 3), [])

    def test_two_hidden(self):
        self.visible([(90, 150), (120, 150), (200, 150)])
        self.tracker.step([], 3)
        self.assertEqual(self.tracker.counts(), [2, 1, 0])
        self.tracker.step([(90, 150)], 4)
        self.tracker.step([], 5)
        self.assertEqual(self.tracker.counts(), [2, 1, 0])
        for i in range(3):
            self.tracker.step([(90, 150)], 6 + i / 10)
        self.assertEqual(self.tracker.counts(), [1, 1, 0])

    def test_reference(self):
        ref = np.full((360, 640, 3), 50, np.uint8)
        cfg = dict(references=["empty.jpg"], areas=[dict(house=h, box=b) for h, b in zones])
        with patch("cv2.imread", return_value=ref):
            vision = LastSeen(cfg, [0, 0, 0])
        frame = ref.copy()
        cv2.ellipse(frame, (200, 150), (20, 10), 0, 0, 360, (140, 140, 140), -1)
        db = connect(":memory:")
        for t in range(12):
            _, actions = vision.process(frame if 1 <= t <= 6 or t >= 9 else ref, t)
            update(db, t, 1, actions, sightings=vision.rows(t, t))
            if t == 8:
                row = db.execute("SELECT state,house,seen FROM sightings WHERE id=1").fetchone()
                self.assertEqual(row, ("hidden", 2, 6))
        self.assertEqual(db.execute("SELECT n,seconds FROM pads WHERE h=2").fetchone(), (0, 3))


if __name__ == "__main__":
    unittest.main()
