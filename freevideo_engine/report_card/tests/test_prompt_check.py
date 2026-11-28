import unittest

from freevideo_engine.prompt_check import check


def kinds(text):
    return [f['kind'] for f in check(text)]


class PromptCheckTest(unittest.TestCase):
    def test_finds_each_kind(self):
        found = kinds('Static camera, close-up. She walks across the room with no watch, pours champagne and says '
                      '"Welcome to 7 Sins Entertainment." Wide shot of the hall.')
        for kind in ('negative', 'digits', 'physics', 'framing'):
            self.assertIn(kind, found)

    def test_quiet_on_a_clean_prompt(self):
        self.assertEqual(kinds('Medium shot. She stands by the window at night and smiles. The camera pushes in slowly. '
                               'No zoom, no orbit. She is not rushed. She says "No, never again."'), [])


if __name__ == '__main__':
    unittest.main()
