"""Skin colour evened out across a joined film: python -m unittest freevideo_engine.report_card.tests.test_join_skin"""
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

from freevideo_engine.agent import media
from freevideo_engine.report_card.continuity import skin_colour


def clip(path, skin, frames=24, size=(256, 144)):
    """A one-second clip: a grey room with a big patch of `skin` colour in it."""
    import av
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('libx264', rate=24)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], 'yuv444p'
        stream.options = {'crf': '4'}
        for i in range(frames):
            image = np.full((size[1], size[0], 3), 70, np.uint8)
            image[20:124, 60:196] = skin
            frame = av.VideoFrame.from_ndarray(image, format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def middle_frames(path, start, count=6):
    import av
    with av.open(str(path)) as container:
        frames = [f.to_ndarray(format='rgb24') for f in container.decode(container.streams.video[0])]
    return frames[start:start + count]


NORMAL, STRONG = (200, 150, 125), (215, 135, 95)


class Gains(unittest.TestCase):
    def test_only_clips_away_from_the_middle_move_and_never_far(self):
        self.assertEqual(media.skin_gains([.30, .31, .30]), [1., 1., 1.])
        self.assertEqual(media.skin_gains([.30, .36, .30]), [1., .85, 1.])       # .30 / .36 = .83, held at .85
        self.assertEqual(media.skin_gains([.30, None, .33, .30]), [1., 1., .909, 1.])
        self.assertEqual(media.skin_gains([.30, None]), [1., 1.])                # one clip with skin: nothing to match
        self.assertEqual(media.skin_gains([.20, .40]), [1.18, .85])
        self.assertEqual(media.skin_gains([]), [])


class Join(unittest.TestCase):
    def test_a_shot_with_stronger_skin_is_brought_toward_the_rest(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name, colour in (('a', NORMAL), ('b', STRONG), ('c', NORMAL)):
                clip(folder / (name + '.mp4'), colour)
            clips = [folder / 'a.mp4', folder / 'b.mp4', folder / 'c.mp4']
            plain = media.assemble(clips, folder / 'plain.mp4', audio=False)
            self.assertEqual(plain['skin_gains'], [1., 1., 1.])
            made = media.assemble(clips, folder / 'film.mp4', audio=False, match_skin=True)
            self.assertEqual(made['skin_gains'][0], 1.)
            self.assertLess(made['skin_gains'][1], 1.)
            before = skin_colour(middle_frames(folder / 'plain.mp4', 30))[0]
            after = skin_colour(middle_frames(folder / 'film.mp4', 30))[0]
            rest = skin_colour(middle_frames(folder / 'film.mp4', 6))[0]
            self.assertLess(abs(after - rest), abs(before - rest))               # closer to the other shots
            self.assertAlmostEqual(rest, skin_colour(middle_frames(folder / 'plain.mp4', 6))[0], delta=.01)   # they did not move


if __name__ == '__main__':
    unittest.main()
