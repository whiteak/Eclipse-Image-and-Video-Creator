"""Brand finisher end to end on a tiny clip: python -m unittest freevideo_engine.report_card.tests.test_finish"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import finish as fin
from freevideo_engine.report_card.tests.test_film_look import write_clip


def frames_of(path):
    import av
    with av.open(str(path)) as container:
        return [f.to_ndarray(format='rgb24') for f in container.decode(container.streams.video[0])]


class Finish(unittest.TestCase):
    def test_card_over_a_take_with_the_last_frame_held(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            video = folder / 'take.mp4'
            write_clip(video, 24, (40, 90, 160))                       # one second
            Image.new('RGBA', (64, 64), (255, 255, 255, 255)).save(folder / 'card.png')
            words = [dict(text='hello', start=.2, end=.6)]
            start, _ = fin.finish(video, folder / 'out.mp4', folder, dict(card='card.png'), words)
            self.assertAlmostEqual(start, .9)
            made = frames_of(folder / 'out.mp4')
            # The card needs 2.5 s after 0.9 s: the one-second take is held to 3.4 s.
            self.assertEqual(len(made), round((.9 + fin.TAIL) * 24))
            self.assertLess(abs(float(made[5].mean()) - float(frames_of(video)[5].mean())), 6)   # before the card: the take
            self.assertGreater(float(made[-1][:, 40:88].mean()), 200)                             # at the end: the white card in the middle

    def test_held_reads_one_frame_at_a_time_and_repeats_the_last(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / 'take.mp4'
            write_clip(video, 6, (10, 200, 10), audio=False)
            given = list(fin._held(video, 9))
            self.assertEqual(len(given), 9)
            self.assertTrue(np.array_equal(given[-1], given[5]))
            self.assertEqual(len(list(fin._held(video, 4))), 4)


if __name__ == '__main__':
    unittest.main()
