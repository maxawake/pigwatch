import unittest

import cv2
import numpy as np

from pigwatch.houses import detect, library, locate


class Houses(unittest.TestCase):
    def setUp(self):
        self.views = library()
        self.frame = np.full((360, 640, 3), 95, np.uint8)

    def test_move(self):
        expected = {}
        for h, x, y, scale in [(1, 362, 107, 0.85), (2, 58, 148, 1.16), (3, 202, 97, 1.08)]:
            patch = cv2.resize(self.views[h][0], None, fx=scale, fy=scale)
            height, width = patch.shape[:2]
            self.frame[y : y + height, x : x + width] = cv2.convertScaleAbs(patch, alpha=0.9, beta=14)
            expected[h] = [x, y, width, height]
        result = detect(self.frame, self.views)
        for h, box in expected.items():
            np.testing.assert_allclose(result[h], box, atol=2)

    def test_duplicate(self):
        sample = self.views[1][0]
        h, w = sample.shape[:2]
        for x in (70, 355):
            self.frame[105 : 105 + h, x : x + w] = sample
        self.assertIsNone(locate(self.frame, [sample])[0])

    def test_empty(self):
        self.assertEqual(detect(self.frame, self.views), {})
