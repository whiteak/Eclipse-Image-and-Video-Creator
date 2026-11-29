import unittest

from freevideo_engine.storyboard import placements


class Placement(unittest.TestCase):
    def test_sides_and_framing(self):
        two = placements('medium two-shot, waist up', 'James on the right and Scarlett beside him on the left', ['Scarlett', 'James'])
        self.assertEqual([round(p[0], 2) for p in two], [0.32, 0.68])
        self.assertTrue(all(p[3] < 1 and p[1] == 1.0 for p in two))       # waist-up: cropped, on the bottom edge
        wide = placements('vertical medium-wide shot', 'Scarlett waits by the door', ['Scarlett'])
        self.assertEqual((wide[0][0], wide[0][3]), (0.5, 1.0))                # wide: whole figure, centred

    def test_same_side_is_spread(self):
        spots = placements('waist up', 'Ada on the left and Ben also on the left', ['Ada', 'Ben'])
        self.assertGreater(spots[1][0] - spots[0][0], .2)


if __name__ == '__main__':
    unittest.main()
