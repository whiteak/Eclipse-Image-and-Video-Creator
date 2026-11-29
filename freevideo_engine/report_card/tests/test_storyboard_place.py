import unittest
from unittest import mock

import numpy as np
from PIL import Image

from freevideo_engine import storyboard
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


class CutPerson(unittest.TestCase):
    def photo(self):
        # Grey backdrop; a dark figure with a backdrop-grey gap between the legs and a cream jacket the colour cut eats.
        a = np.full((200, 100, 3), 210, np.uint8)
        a[20:180, 30:70] = 40
        a[120:180, 45:55] = 210            # the gap between the legs
        a[40:100, 30:70] = (225, 218, 205)  # cream jacket touching the backdrop at the figure's sides
        return Image.fromarray(a)

    def test_gap_cleared(self):
        with mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
            person = np.asarray(storyboard.cut_person(self.photo()))[..., 3]
        self.assertEqual(person[150 - 20, 50 - 30], 0)        # the gap is see-through (crop offset: 20, 30)
        self.assertEqual(person[150 - 20, 35 - 30], 255)      # the leg is kept

    def test_depth_keeps_jacket(self):
        body = np.zeros((200, 100), bool); body[20:180, 30:70] = True; body[120:180, 45:55] = False
        with mock.patch.object(storyboard, 'depth_silhouette', return_value=body):
            person = np.asarray(storyboard.cut_person(self.photo()))[..., 3]
        self.assertEqual(person[70 - 20, 50 - 30], 255)       # the jacket is back


class Poses(unittest.TestCase):
    def test_drawn_pose_is_used(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as inp:
            folder = Path(out) / 'freevideo-image'; folder.mkdir()
            Image.new('RGB', (90, 160), (40, 60, 90)).save(folder / 'set.png')
            pose = np.full((160, 90, 3), 210, np.uint8); pose[20:150, 30:60] = 40
            Image.fromarray(pose).save(folder / 'pose.png')
            with mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                kept = storyboard.compose_shot(out, inp, 'freevideo-image/set.png', [('abc1', 'Ada')], 'wide shot', 'Ada stands',
                                               poses={'abc1': 'freevideo-image/pose.png'})
            self.assertTrue((Path(inp) / kept['frame']).is_file())
            with self.assertRaises(ValueError):
                storyboard.compose_shot(out, inp, 'freevideo-image/set.png', [('abc1', 'Ada')], 'wide shot', 'Ada stands',
                                        poses={'abc1': '../outside.png'})


if __name__ == '__main__':
    unittest.main()
