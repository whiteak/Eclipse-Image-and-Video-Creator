"""A shot that names its only people is flagged when more faces than that are in the frame; a lip-sync offset at the
end of the searched range is not reported as an offset."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import report_card
from freevideo_engine.report_card import speech


def face(name, score, top, bottom):
    return dict(name=name, score=score, box=[100, top, 200, bottom])


class ExtraPeople(unittest.TestCase):
    def flags(self, samples, prompt='[Shot 1] x. James is the only person in the frame; the space around them is empty.'):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'prompt.txt').write_text(prompt, encoding='utf-8')
            return report_card.extra_people(folder, ['James'], samples)

    def test_a_second_copy_of_the_same_person(self):
        samples = [dict(t=float(t), faces=[face('James', .82, 100, 400), face('James', .55, 300, 360)]) for t in range(5)]
        flags = self.flags(samples)
        self.assertEqual(flags[0]['check'], 'people')
        self.assertIn('James is in the picture twice', flags[0]['text'])
        self.assertIn('people', report_card.PROBLEMS)

    def test_a_stranger_in_the_background(self):
        samples = [dict(t=float(t), faces=[face('James', .82, 100, 400), face('James', .1, 300, 360)]) for t in range(5)]
        self.assertIn('More people than the shot has', self.flags(samples)[0]['text'])

    def test_one_stray_face_a_speck_or_no_only_line_is_not_flagged(self):
        one = [dict(t=float(t), faces=[face('James', .8, 100, 400)] + ([face('James', .5, 300, 360)] if t == 2 else []))
               for t in range(6)]
        self.assertEqual(self.flags(one), [])
        specks = [dict(t=float(t), faces=[face('James', .8, 100, 400), face(None, None, 300, 312)]) for t in range(5)]
        self.assertEqual(self.flags(specks), [])
        pair = [dict(t=float(t), faces=[face('James', .8, 100, 400), face('James', .5, 300, 360)]) for t in range(5)]
        self.assertEqual(self.flags(pair, '[Shot 1] James walks through a crowd.'), [])


class LipLag(unittest.TestCase):
    def test_a_slope_without_a_peak_is_not_an_offset(self):
        rng = np.random.default_rng(3)
        voice = np.convolve(rng.random(140), np.ones(5) / 5, 'same')
        self.assertEqual(speech.lip_lag(list(voice[:-3]), list(voice[3:]))[0], -3)   # a real 3-frame offset is found
        self.assertEqual(speech.lip_lag(list(voice[3:]), list(voice[:-3]))[0], 3)
        ramp = list(np.linspace(0, 1, 120))
        self.assertIsNone(speech.lip_lag(ramp, list(np.linspace(0, 1, 120) ** 2)))    # best at the range's end


if __name__ == '__main__':
    unittest.main()
