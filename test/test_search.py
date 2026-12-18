import os
import unittest
from threading import Event
from unittest.mock import Mock, patch

import numpy as np
from click.testing import CliRunner

import pigwatch.pigwatch as app
from pigwatch.coats import Coats
from pigwatch.lastseen import LastSeen, Track, Tracker

zones = [(1, [80, 120, 60, 60]), (2, [180, 120, 60, 60]), (3, [280, 120, 60, 60])]


class Searches(unittest.TestCase):
    def setUp(self):
        self.tracker = Tracker(zones, [0, 0, 0], delay=0.5)
        self.coats = Coats({"coats": [{"images": [], "name": "Loki", "local": 25, "global": 22}]})

    def search(self, t):
        return self.coats.searches(0, "Loki", t, self.tracker)

    def test_unknown_and_local(self):
        self.assertEqual(self.search(0), [(None, 0)])
        self.assertEqual(self.search(0.5), [])
        self.assertEqual(self.search(0.61), [(None, 0)])
        self.coats.previous[0] = (120, 140)
        self.assertEqual(self.search(0.7), [((120, 140), 22)])
        self.assertEqual(self.search(1.3), [(None, 0)])
        self.assertEqual(self.search(1.4), [((120, 140), 22)])

    def test_expand_then_search_house(self):
        p = self.tracker.tracks[0] = Track(name="Loki", state="missing", point=(100, 145), house=1, seen=0)
        self.assertLess(self.search(0.1)[0][1], self.search(0.4)[0][1])
        p.state = "hidden"
        self.assertEqual(self.search(0.6), [((110, 150), 50)])
        self.assertEqual(self.search(2), [(None, 0)])
        self.assertEqual(self.search(2.1), [((110, 150), 50)])
        self.assertEqual(self.search(2.2), [])
        self.assertEqual(self.search(2.31), [((110, 150), 50)])
        self.assertEqual(self.search(7), [(None, 0)])

    def test_seeded_hidden(self):
        self.tracker = Tracker(zones, [1, 0, 0])
        self.search(0)
        self.assertEqual(self.search(0.1), [])
        self.tracker.tracks[1:] = [Track(state="visible", name=name) for name in ("Dolly", "Poppy")]
        self.assertEqual(self.search(0.2), [((110, 150), 50)])

    def test_last_success_first(self):
        self.coats.samples[0][0].extend(["a", "b"])
        box = (100, 110, 20, 20)
        with patch("pigwatch.coats.match", side_effect=[(30, box), (5, box), (4, box), (24, box), (2, box)]) as m:
            for t in (0, 0.1, 0.2):
                self.coats.locate(None, t, self.tracker)
            self.assertEqual([call.args[1] for call in m.call_args_list], ["a", "b", "b", "b", "a"])

    def test_population_correction_requires_sustained_evidence(self):
        tracker = Tracker(zones, [1, 1, 0])
        points = [(350, 200), (420, 200), (490, 200)]
        names = ["Poppy", "Loki", "Dolly"]
        for t, strong in [(0, True), (0.7, False), (1, True), (1.9, True)]:
            self.assertEqual(tracker.step(points, t, names, strong), [])
        self.assertEqual(tracker.step(points, 2.1, names, True), [(1, "exit"), (2, "exit")])
        self.assertEqual(tracker.counts(), [0, 0, 0])

    def test_layout_retry_refresh_and_roi(self):
        vision = LastSeen({"coats": [], "cage": [70, 50, 500, 140], "layout_interval": 10}, [1, 0, 0])
        frame = np.zeros((360, 640, 3), np.uint8)
        with patch("pigwatch.houses.detect", side_effect=[{}, dict(zones), {}]) as detect:
            view, _ = vision.process(frame, 0)
            np.testing.assert_array_equal(view[50, 70], [220, 100, 255])
            np.testing.assert_array_equal(view[189, 569], [220, 100, 255])
            vision.process(frame, 4)
            self.assertFalse(vision.zones)
            vision.process(frame, 5)
            self.assertEqual(len(vision.zones), 3)
            vision.process(frame, 15)
            self.assertFalse(vision.zones)
            self.assertEqual(vision.tracker.counts(), [1, 0, 0])
            self.assertEqual(detect.call_count, 3)

    @patch.dict(os.environ, {"RTSP_URL": "camera", "HA_URL": "base", "HA_TOKEN": "test"})
    @patch.object(app, "load_settings")
    @patch.object(app, "monitor")
    def test_live_without_reference(self, monitor, settings):
        with patch.object(app, "read_areas", return_value={}):
            result = CliRunner().invoke(app.main, ["run"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("coats", monitor.call_args.args[0])
            self.assertNotIn("references", monitor.call_args.args[0])
            self.assertNotEqual(CliRunner().invoke(app.main, ["run", "--background"]).exit_code, 0)

    def test_live_reader_drops_backlog(self):
        resume = Event()
        done = Event()
        cap = Mock()

        def feed():
            yield True, 1
            resume.wait(2)
            yield True, 2
            yield True, 3
            done.set()
            yield False, None

        cap.read.side_effect = feed()
        with patch("pigwatch.pigwatch.time.monotonic", side_effect=[10, 10.02, 10.12]):
            frames = app.live_frames(cap, 10)
            self.assertEqual(next(frames)[2], 1)
            resume.set()
            self.assertTrue(done.wait(2))
            self.assertEqual([frame for _, _, frame in frames], [3])
        cap.release.assert_called_once()
