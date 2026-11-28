import unittest

import numpy as np

from freevideo_engine.finish import SKIN_LIMITS, skin_level, skin_match


class SkinMatchTest(unittest.TestCase):
    def patches(self, rgb):
        return [np.full((20, 20, 3), rgb, np.uint8)]

    def test_lands_on_target(self):
        patches = self.patches((200, 140, 110))
        k = skin_match(patches, skin_level(patches) * .8)
        self.assertLess(k, 1)
        self.assertAlmostEqual(skin_level(patches, k), skin_level(patches) * .8, delta=1)

    def test_clamped_and_empty(self):
        patches = self.patches((220, 120, 80))
        self.assertEqual(skin_match(patches, 1.), SKIN_LIMITS[0])
        self.assertIsNone(skin_match([], 100.))
        self.assertIsNone(skin_match(self.patches((128, 128, 128)), 100.))   # grey: nothing to scale


if __name__ == '__main__':
    unittest.main()
