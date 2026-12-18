import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import pigwatch.pigwatch as app


class Test(unittest.TestCase):
    @patch("cv2.VideoWriter")
    @patch("cv2.VideoCapture")
    @patch("pigwatch.pigwatch.LastSeen")
    def test_replay_timing(self, detector, capture, writer):
        frame = np.zeros((360, 640, 3), np.uint8)
        camera = capture.return_value
        camera.read.side_effect = [(True, frame)] * 3 + [(False, None)]
        stamps = iter([500, 550, 740])
        metadata = {cv2.CAP_PROP_FPS: 10, cv2.CAP_PROP_FRAME_COUNT: 3}
        camera.get.side_effect = lambda key: next(stamps) if key == cv2.CAP_PROP_POS_MSEC else metadata[key]
        detector.return_value.rows.return_value = []
        detector.return_value.process.side_effect = [(frame, []), (frame, [(2, "enter")]), (frame, [(2, "exit")])]
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "VIDEOS", Path(folder)):
            totals = app.replay({"areas": []}, "clip", [1, 0, 0])
        self.assertAlmostEqual(totals[0][1], 0.30)
        self.assertAlmostEqual(totals[1][1], 0.19)

    @patch("pigwatch.pigwatch.notify")
    def test_accounting(self, send):
        db = app.connect(":memory:")
        self.addCleanup(db.close)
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
