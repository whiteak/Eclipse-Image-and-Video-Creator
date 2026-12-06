import unittest

import numpy as np

from freevideo_engine import finish


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


class EvenMusic(unittest.TestCase):
    def test_a_quiet_stretch_is_lifted_and_a_loud_one_lowered(self):
        rate = 8000
        t = np.arange(rate * 12) / rate
        tone = np.sin(2 * np.pi * 220 * t).astype(np.float32)
        tone[rate * 4:rate * 8] *= 10 ** (-14 / 20)       # 4 s of the score 14 dB quieter
        music = np.stack([tone, tone])
        out = finish.even_music(music, rate)
        before = db(music[0, rate:rate * 3]) - db(music[0, rate * 5:rate * 7])
        after = db(out[0, rate:rate * 3]) - db(out[0, rate * 5:rate * 7])
        self.assertAlmostEqual(before, 14, delta=.5)
        self.assertLess(after, 6)

    def test_silence_stays_silent(self):
        music = np.zeros((2, 8000 * 4), np.float32)
        self.assertEqual(float(np.abs(finish.even_music(music, 8000)).max()), 0.)


if __name__ == '__main__':
    unittest.main()
