import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from click.testing import CliRunner

import pigwatch.pigwatch as app


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools unavailable")
class Video(unittest.TestCase):
    @patch.dict(os.environ, {"RTSP_URL": "mock"})
    @patch.object(app, "load_settings")
    @patch.object(app, "camera")
    def test_record_and_replay(self, camera, settings):
        frame = np.zeros((360, 640, 3), np.uint8)
        camera.return_value.get.return_value = 15
        camera.return_value.read.return_value = True, frame
        with tempfile.TemporaryDirectory() as folder, patch.object(app, "VIDEOS", Path(folder)):
            result = CliRunner().invoke(app.main, ["record", "0.4"])
            self.assertEqual(result.exit_code, 0, result.output)
            clip = next(Path(folder).glob("clip-*.mp4"))
            app.replay({"coats": [], "areas": []}, str(clip), [1, 0, 0])
            for path in (clip, Path(folder) / "review.mp4"):
                args = ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
                video = json.loads(subprocess.check_output(args))["streams"][0]
                self.assertEqual((video["codec_name"], video["pix_fmt"], video["nb_frames"]), ("h264", "yuv420p", "6"))
                cap = cv2.VideoCapture(str(path))
                self.assertTrue(cap.read()[0])
                cap.release()
            camera.return_value.release.assert_called_once()
