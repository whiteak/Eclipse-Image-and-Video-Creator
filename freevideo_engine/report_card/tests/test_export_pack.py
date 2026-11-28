import unittest

import numpy as np

from freevideo_engine.export_pack import SHAPES, shape


class ShapeTest(unittest.TestCase):
    def test_sizes_and_face_crop(self):
        frame = np.zeros((1472, 832, 3), np.uint8)
        frame[:, 700:] = 255                      # a bright strip on the right, where the "faces" are
        for name, size in SHAPES.items():
            self.assertEqual(shape(frame, size, 760).shape, (size[1], size[0], 3), name)
        wide = np.zeros((832, 1472, 3), np.uint8)
        wide[:, 1300:] = 255
        tall = shape(wide, SHAPES['9x16'], 1460)    # centre past the edge: the crop stays inside the frame
        self.assertGreater(tall[:, -1].mean(), 250)

    def test_square_from_portrait_crops_on_faces(self):
        frame = np.zeros((1472, 832, 3), np.uint8)
        frame[300:400] = 255                         # faces near the top
        square = shape(frame, SHAPES['1x1'], 416, 350)
        self.assertGreater(square[:, :20].mean(), 20)  # no blurred side bars: the picture fills the width
        rows = square.mean(axis=(1, 2))
        self.assertLess(abs(int(rows.argmax()) - 1080 / 3), 80)   # faces sit in the upper third

    def test_wide_keeps_whole_picture(self):
        frame = np.full((1472, 832, 3), 200, np.uint8)
        wide = shape(frame, SHAPES['16x9'], 416)
        self.assertGreater(wide[:, 960].mean(), 190)   # the picture itself in the middle
        self.assertLess(wide[:, 20].mean(), 120)       # darkened blur at the sides


if __name__ == '__main__':
    unittest.main()
