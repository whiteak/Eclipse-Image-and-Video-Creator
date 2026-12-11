"""Lip sync per speaker in two-person takes (spec 5, 11 Dec 2026): no models, fake mouths and loudness."""
import unittest

import numpy as np

from freevideo_engine.report_card import lips

FPS = 24
PROMPT = ('subject_definitions: <Subject 1> is Scarlett: tall. <Subject 2> is James.\n\nsummary: x\n\ndetailed_description:\n'
          '<Subject 1> with a warm voice (S1) says quietly: <d>[English] Are we too late?</d> '
          '<Subject 2> (S2) answers: <d>[English] No.</d>')
LEFT, RIGHT = [50, 100, 250, 400], [500, 80, 800, 480]   # the right face is bigger


def pulse(n, period=8, shift=0):
    return [0.2 + 0.15 * np.sin(2 * np.pi * (i - shift) / period) for i in range(n)]


def take(left_open, right_open, n=48):
    mouths = [[dict(box=LEFT, open=round(float(left_open[i]), 4)), dict(box=RIGHT, open=round(float(right_open[i]), 4))]
              for i in range(n)]
    samples = [dict(t=t, faces=[dict(name='Scarlett', score=.8, box=LEFT), dict(name='James', score=.7, box=RIGHT)])
               for t in (0., 1., 2.)]
    return mouths, samples


WORDS = [dict(text=w, start=.1 + .4 * i, end=.4 + .4 * i) for i, w in enumerate('Are we too late?'.split())]


class SpokenBy(unittest.TestCase):
    def test_film_prompt(self):
        self.assertEqual(lips.spoken_by(PROMPT), [('Scarlett', 'Are we too late?'), ('James', 'No.')])
        plain = 'Scarlett with a warm voice (S1) says quietly: <d>[English] Are we too late?</d> James (S2) answers: <d>[English] No.</d>'
        self.assertEqual(lips.spoken_by(plain), [('Scarlett', 'Are we too late?'), ('James', 'No.')])

    def test_hand_written(self):
        self.assertEqual(lips.spoken_by('Scarlett says "Are we too late?" and James smiles.'), [])


class MouthByName(unittest.TestCase):
    def test_follows_named_box(self):
        left, right = pulse(48), [0.1] * 48
        mouths, samples = take(left, right)
        series = lips.mouth_by_name(mouths, samples, FPS, 0)
        self.assertAlmostEqual(series['Scarlett'][5], round(left[5], 4))
        self.assertEqual(series['James'][5], 0.1)


class SpeakerFlags(unittest.TestCase):
    def run_flags(self, left, right, voice):
        mouths, samples = take(left, right)
        return lips.speaker_flags(PROMPT, WORDS, mouths, samples, np.array(voice, np.float32), FPS, 0)

    def test_right_speaker_no_flag(self):
        flags, _ = self.run_flags(pulse(48), [0.1 + 0.001 * (i % 3) for i in range(48)], pulse(48))
        self.assertFalse([f for f in flags if f.get('kind') == 'wrong_speaker'])

    def test_wrong_speaker(self):
        flags, _ = self.run_flags([0.2 + 0.001 * (i % 3) for i in range(48)], pulse(48), pulse(48))
        wrong = [f for f in flags if f.get('kind') == 'wrong_speaker']
        self.assertEqual(len(wrong), 1)
        self.assertIn("James's mouth moves with this line more than Scarlett's", wrong[0]['text'])
        self.assertTrue(wrong[0]['advice'])

    def test_late_speaker(self):
        flags, _ = self.run_flags(pulse(48, period=20), [0.1] * 48, pulse(48, period=20, shift=3))
        sync = [f for f in flags if f.get('check') == 'lip_sync' and f.get('kind') != 'wrong_speaker']
        self.assertTrue(sync)
        self.assertIn('Scarlett', sync[0]['text'])
        self.assertEqual(sync[0]['frames'], 3)
        self.assertTrue(all(f['advice'] for f in flags))

    def test_old_worker(self):
        self.assertIsNone(lips.speaker_flags(PROMPT, WORDS, None, [], np.zeros(48), FPS, 0))


if __name__ == '__main__':
    unittest.main()
