import os
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import pigwatch.pigwatch as app
from pigwatch.vision import Vision

spec = [{"house": 1, "boxes": [[100, 100, 8, 12], [118, 100, 8, 12]]}]


def frames():
    for x in [50] * 6 + list(range(50, 150, 3)) + [150] * 5 + list(range(150, 50, -3)) + [50] * 5:
        frame = np.full((360, 640, 3), 60, np.uint8)
        cv2.ellipse(frame, (x, 106), (19, 10), 0, 0, 360, (180, 180, 180), -1)
        yield frame


class Test(unittest.TestCase):
    def test_video(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = folder + "/sample.avi"
            out = cv2.VideoWriter(filename, cv2.VideoWriter_fourcc(*"MJPG"), 15, (640, 360))
            for frame in frames():
                out.write(frame)
            out.release()
            camera = cv2.VideoCapture(filename)
            vision = Vision(spec)
            events = []
            for k in range(100):
                ok, frame = camera.read()
                if not ok:
                    break
                events.extend(vision.process(frame, k / 15)[1])
            camera.release()
            self.assertEqual(events, [(1, "enter"), (1, "exit")])

    def test_retreat(self):
        door = Vision(spec).doors[0]
        for k, mask in enumerate([0, 0, 0, 1, 3, 1, 0, 0]):
            self.assertIsNone(door.step(mask, k))

    def test_switch(self):
        v = Vision(spec)
        frame = next(frames())
        v.process(frame, 0)
        self.assertEqual(v.process(frame + 60, 1)[1], [(0, "lighting")])

    @patch("pigwatch.pigwatch.notify")
    def test_accounting(self, send):
        db = app.connect(":memory:")
        app.update(db, 0, 0, [(1, "enter"), (1, "enter"), (2, "enter"), (3, "enter")])
        app.update(db, 43200, 43200)
        send.side_effect = TimeoutError()
        app.deliver(db)
        send.side_effect = None
        app.deliver(db)
        app.deliver(db)
        self.assertEqual(send.call_count, 2)
        send.assert_called_with(1, 24)
        app.update(db, 43201, 0, [(1, "reset")])
        self.assertEqual(
            db.execute("SELECT n,seconds,alert FROM pads ORDER BY h").fetchall(),
            [(2, 0, "armed"), (1, 43200, "armed"), (0, 0, "armed")],
        )

    def test_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = folder + "/state"
            db = app.connect(path)
            app.update(db, 0, 0, [(1, "enter")])
            app.update(db, 30, 30)
            db.close()
            db = app.connect(path)
            app.update(db, 500, 0, [(0, "start_or_gap")])
            self.assertEqual(db.execute("SELECT n,seconds FROM pads WHERE h=1").fetchone(), (1, 30))
            db.close()


if __name__ == "__main__":
    unittest.main()
