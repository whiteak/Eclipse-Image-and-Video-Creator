import unittest

import numpy as np
from PIL import Image

from freevideo_engine.camera_paths import PRESETS, frames


class CameraPathsTest(unittest.TestCase):
    def test_every_preset_moves(self):
        rng = np.random.default_rng(1)
        image = Image.fromarray(rng.integers(0, 255, (300, 170, 3), dtype=np.uint8))
        for preset in PRESETS:
            clip = [np.asarray(f, np.float32) for f in frames(image, preset, (85, 150), 12)]
            self.assertEqual(clip[0].shape, (150, 85, 3), preset)
            self.assertGreater(np.abs(clip[0] - clip[-1]).mean(), 5, preset)   # the first and last views differ

    def test_unknown(self):
        with self.assertRaises(ValueError):
            list(frames(Image.new('RGB', (10, 10)), 'barrel_roll', (10, 10), 2))


if __name__ == '__main__':
    unittest.main()
