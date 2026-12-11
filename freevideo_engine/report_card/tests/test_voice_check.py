"""One voice per character (spec 10, 11 Dec 2026): fake speaker vectors, no models."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from freevideo_engine.report_card import voices

A, B = np.array([1., 0., 0.]), np.array([0., 1., 0.])
NEAR_A = np.array([.95, .1, 0.])


def fake_embed(samples):
    """The vector is read from the sound itself: a constant level 1 means A, 2 means B, 3 near A."""
    level = round(float(samples[0]))
    return {1: A, 2: B, 3: NEAR_A}[level]


def audio(*parts):
    return np.concatenate([np.full(int(seconds * 16000), level, np.float32) for level, seconds in parts])


class TakeCheck(unittest.TestCase):
    def test_close_to_card(self):
        found = voices.line_voices(audio((3, 2.)), [('Scarlett', 0., 2.)], fake_embed)
        self.assertEqual(voices.take_flags(found, {'Scarlett': A}), [])

    def test_far_from_card(self):
        found = voices.line_voices(audio((2, 2.)), [('Scarlett', 0., 2.)], fake_embed)
        flags = voices.take_flags(found, {'Scarlett': A}, {'Scarlett': 0.})
        self.assertEqual(len(flags), 1)
        self.assertIn("Scarlett's voice doesn't sound like Scarlett's card voice clip (0.00)", flags[0]['text'])
        self.assertTrue(flags[0]['advice'])

    def test_swapped(self):
        found = voices.line_voices(audio((2, 2.), (1, 2.)), [('Scarlett', 0., 2.), ('James', 2., 4.)], fake_embed)
        flags = voices.take_flags(found, {'Scarlett': A, 'James': B})
        self.assertEqual(len(flags), 1)
        self.assertIn('may be swapped', flags[0]['text'])

    def test_short_lines_skipped(self):
        found = voices.line_voices(audio((2, 2.)), [('Scarlett', 0., .5)], fake_embed)
        self.assertEqual(found, {})
        self.assertEqual(voices.take_flags(found, {'Scarlett': A}), [])

    def test_no_model(self):
        voices._EMBED.clear()
        with mock.patch('freevideo_engine.voice.speakers.embedder', return_value=None):
            self.assertIsNone(voices.embed_function())
        voices._EMBED.clear()


class FilmCheck(unittest.TestCase):
    def test_shot_three_differs(self):
        lines = voices.film_lines([('Shot 1', {'Scarlett': A}), ('Shot 2', {'Scarlett': NEAR_A}), ('Shot 3', {'Scarlett': B})], {})
        self.assertEqual(lines, ['Shot 3: Scarlett sounds different from Shot 1 (0.00).'])


class CardCache(unittest.TestCase):
    def test_embedded_once(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / 'voice.wav'
            clip.write_bytes(b'RIFF-fake')
            calls = []
            with mock.patch('freevideo_engine.subtitle_ears.decode_mono', return_value=np.ones(32000, np.float32)):
                embed = lambda s: calls.append(1) or A
                first = voices.card_vector(clip, embed, Path(folder) / 'cache')
                second = voices.card_vector(clip, embed, Path(folder) / 'cache')
            self.assertEqual(len(calls), 1)
            self.assertTrue(np.allclose(first, second))


if __name__ == '__main__':
    unittest.main()
