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


class Size(unittest.TestCase):
    def test_cropped_people_stand_taller_on_a_wide_frame_and_pairs_fit_a_tall_one(self):
        height = storyboard.figure_height
        self.assertEqual(height(.64, .52, .5, 768, 1344, 1), int(1344 * .64))          # tall frame, one person: as before
        self.assertEqual(height(.64, .52, .5, 1344, 768, 2), int(768 * .64 * 1.45))    # wide frame: 1.45 times closer
        self.assertEqual(height(.78, .38, .5, 1344, 768, 1), int(768 * .95))           # never past the frame
        self.assertEqual(height(.66, 1., .3, 1344, 768, 2), int(768 * .66))            # whole figures keep their size
        self.assertEqual(height(.64, .52, .8, 768, 1344, 2), int(768 * 1.1 / 1.6))     # two broad figures: narrowed to fit


class Stature(unittest.TestCase):
    def test_height_from_words(self):
        words = storyboard.height_from_words
        self.assertEqual(words('a man, 188 cm, dark suit'), 188.)
        self.assertEqual(words('1.65 m, red dress'), 165.)
        self.assertAlmostEqual(words("6'2 with grey hair"), 187.96, places=1)
        self.assertEqual(words('a tall man in his forties'), storyboard.MAN_CM + 7)
        self.assertEqual(words('a petite woman with long dark hair'), storyboard.WOMAN_CM - 7)
        self.assertIsNone(words('long dark hair, black coat'))
        self.assertEqual(storyboard.stature('nocard', '/nonexistent', None, 'a woman in red'), storyboard.WOMAN_CM)
        self.assertEqual(storyboard.stature('nocard', '/nonexistent', 190, 'a woman in red'), 190.)
        self.assertEqual(storyboard.stature('nocard', '/nonexistent'), storyboard.USUAL_CM)

    def test_a_shorter_person_stands_lower_beside_a_taller_one(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGB', (400, 300), (0, 0, 255)).save(folder / 'set.png')
            figure = np.full((400, 200, 3), 210, np.uint8); figure[20:380, 60:140] = (200, 30, 30)
            Image.fromarray(figure).save(folder / 'person.png')
            with mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                storyboard.composite(folder / 'set.png', [(folder / 'person.png', .3, 1., .6, .5, 1., .5),
                                                         (folder / 'person.png', .7, 1., .6, .5, .9, .5)], folder / 'out.png')
            out = np.asarray(Image.open(folder / 'out.png').convert('RGB')).astype(int)
            red = np.abs(out - (0, 0, 255)).sum(-1) > 120          # anything that is not the blue set
            top = lambda columns: int(np.flatnonzero(red[:, columns].any(1))[0])
            tall, short = top(slice(0, 200)), top(slice(200, 400))
            self.assertGreater(short - tall, 20)          # the shorter head sits lower
            # and both are the same scale: one body is 0.9 of the other, cut at the same line above the ground
            self.assertAlmostEqual((300 - short) / (300 - tall), (0.9 - 0.5) / 0.5, delta=.06)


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
            # A pose with two people drawn touching is too wide for one person: the card photo is used instead.
            pair = np.full((160, 200, 3), 210, np.uint8); pair[20:150, 30:170] = 40
            Image.fromarray(pair).save(folder / 'pair.png')
            with mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                self.assertTrue(storyboard.one_person(folder / 'pose.png'))
                self.assertFalse(storyboard.one_person(folder / 'pair.png'))
                with mock.patch.object(storyboard, 'person_photo', return_value=(folder / 'pose.png', 1.0)) as card:
                    storyboard.compose_shot(out, inp, 'freevideo-image/set.png', [('abc1', 'Ada')], 'wide shot', 'Ada stands',
                                            poses={'abc1': 'freevideo-image/pair.png'})
                self.assertEqual(card.call_count, 1)
            with self.assertRaises(ValueError):
                storyboard.compose_shot(out, inp, 'freevideo-image/set.png', [('abc1', 'Ada')], 'wide shot', 'Ada stands',
                                        poses={'abc1': '../outside.png'})


if __name__ == '__main__':
    unittest.main()
