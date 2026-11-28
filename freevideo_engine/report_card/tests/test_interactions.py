import re
import unittest

from freevideo_engine.interactions import TEMPLATES, beats
from freevideo_engine.timed_prompt import convert


class InteractionsTest(unittest.TestCase):
    def test_every_template_is_timed_and_named(self):
        for key in TEMPLATES:
            text = beats(key, 'Ava', 'Ben', 10)
            self.assertIn('Ava', text)
            self.assertTrue(convert('A two-shot.\n' + text, 10)['timed'], key)
            self.assertIsNone(re.search(r'\b(he|she|his|her|him)\b', text), key)   # fits any cast

    def test_times_scale_with_the_shot(self):
        self.assertIn('0:06.5', beats('handshake', 'A', 'B', 10))
        self.assertIn('0:03.9', beats('handshake', 'A', 'B', 6))


if __name__ == '__main__':
    unittest.main()
