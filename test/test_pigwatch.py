import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from click.testing import CliRunner

import pigwatch.pigwatch as app


class Test(unittest.TestCase):
    @patch.dict(os.environ, {"API_HOST": "override"}, clear=True)
    def test_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.env"
            path.write_text("RTSP_URL='rtsp://camera/stream?a=b'\nAPI_HOST=default\nMAX_HOURS=2.5 # test\n")
            app.load_settings(path)
        self.assertEqual(os.environ["RTSP_URL"], "rtsp://camera/stream?a=b")
        self.assertEqual(os.environ["API_HOST"], "override")
        self.assertEqual(app.max_hours(), 2.5)

    @patch.dict(os.environ, {}, clear=True)
    @patch("uvicorn.run")
    @patch("pigwatch.api.create_app")
    def test_api_settings(self, create, run):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "ROOT", Path(folder)):
            runner = CliRunner()
            self.assertEqual(runner.invoke(app.main, ["serve"]).exit_code, 2)
            Path(folder, "settings.env").write_text("API_KEY=test-key\nAPI_HOST=192.0.2.1\nAPI_PORT=8766\n")
            result = runner.invoke(app.main, ["serve"])
            self.assertEqual(result.exit_code, 0, result.output)
            create.assert_called_once_with("test-key")
            run.assert_called_once_with(create.return_value, host="192.0.2.1", port=8766, access_log=False)

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_camera_settings(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "ROOT", Path(folder)):
            result = CliRunner().invoke(app.main, ["snapshot"])
        self.assertEqual(result.exit_code, 2)
        self.assertIn("RTSP_URL", result.output)

    @patch.object(app, "load_settings")
    @patch.object(app, "replay")
    def test_replay_cli(self, replay, settings):
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "CONFIG", Path(folder)):
            clip = Path(folder) / "clip.avi"
            clip.touch()
            (Path(folder) / "config.json").write_text('{"coats": []}')
            args = ["replay", str(clip), "--coats", "--inside", "1", "0", "0"]
            result = CliRunner().invoke(app.main, args)
        self.assertEqual(result.exit_code, 0, result.output)
        replay.assert_called_once_with({"coats": []}, str(clip), (1, 0, 0))
        self.assertIn("INFO", result.output)
        self.assertEqual(result.output.count("No areas.json"), 1)

    @patch.object(app, "load_settings")
    def test_pad_commands(self, settings):
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pads.sqlite3"
            connect = app.connect
            with patch.object(app, "connect", side_effect=lambda: connect(path)):
                for command in (["set", "2", "1"], ["reset", "2"], ["history"], ["status"]):
                    result = runner.invoke(app.main, command)
                    self.assertEqual(result.exit_code, 0, result.output)
                    self.assertIn("House 2   1 inside", result.output)

    @patch("pigwatch.pigwatch.encode_mp4")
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

    def test_accounting(self):
        db = app.connect(":memory:")
        self.addCleanup(db.close)
        app.update(db, 0, 0, [(1, "enter"), (1, "enter"), (2, "enter"), (3, "enter")])
        app.update(db, 43200, 43200)
        self.assertEqual(db.execute("SELECT alert FROM pads ORDER BY h").fetchall(), [("due",), ("armed",), ("armed",)])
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
