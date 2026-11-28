import unittest

import numpy as np
from PIL import Image

from freevideo_engine.tracked_graphics import apply, homography, track, warp


class TrackedGraphicsTest(unittest.TestCase):
    def test_follows_known_motion(self):
        rng = np.random.default_rng(3)
        texture = Image.fromarray(rng.integers(0, 255, (90, 60), dtype=np.uint8)).resize((480, 720), Image.BICUBIC).convert('RGB')
        quad0 = np.array([[150, 250], [330, 260], [320, 450], [140, 440]], float)
        frames, truths = [], []
        for k in range(20):
            z, dx, dy = 1 + .01 * k, 1.5 * k, k
            h = np.array([[z, 0, dx - (z - 1) * 240], [0, z, dy - (z - 1) * 360], [0, 0, 1]])
            inv = np.linalg.inv(h)
            frames.append(np.asarray(texture.transform((480, 720), Image.PERSPECTIVE, tuple((inv / inv[2, 2]).ravel()[:8]), Image.BICUBIC)))
            truths.append(apply(h, quad0))
        quads = track(frames, quad0)
        worst = max(np.linalg.norm(q - t, axis=1).max() for q, t in zip(quads, truths))
        self.assertLess(worst, 1.0)

    def test_homography_and_warp(self):
        src = [(0, 0), (10, 0), (10, 10), (0, 10)]
        dst = [(5, 5), (25, 6), (24, 26), (4, 25)]
        self.assertTrue(np.allclose(apply(homography(src, dst), src), dst, atol=1e-6))
        layer = warp(Image.new('RGBA', (10, 10), (255, 0, 0, 255)), (40, 40), np.array(dst, float))
        self.assertGreater(layer.getpixel((14, 15))[3], 200)      # inside the corners
        self.assertEqual(layer.getpixel((35, 2))[3], 0)            # outside


if __name__ == '__main__':
    unittest.main()
