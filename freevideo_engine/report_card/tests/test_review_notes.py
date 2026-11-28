import unittest

from freevideo_engine.remake import remake_graph
from freevideo_engine.review_notes import clean


class ReviewNotesTest(unittest.TestCase):
    def test_clean(self):
        notes = clean([{'t': 4.234, 'text': 'dress turns purple', 'fix': 'keep her dress black'},
                       {'t': 1, 'text': ' ', 'fix': ''}, {'t': 0.5, 'text': 'pop'}])
        self.assertEqual([n['t'] for n in notes], [0.5, 4.23])           # empty notes dropped, sorted by time
        with self.assertRaises(ValueError):
            clean([{'t': 'soon', 'text': 'x'}])
        with self.assertRaises(ValueError):
            clean([{'t': 1, 'text': 'x'}] * 51)

    def test_fixes_go_on_the_prompt(self):
        graph = {'v': {'class_type': 'FreeVideoGenerate', 'inputs': {'text': 'She walks in.', 'seed': 7}}}
        made, seed = remake_graph(graph, 'new', ['keep her dress black.', 'he stays by the door'])
        self.assertEqual(made['v']['inputs']['text'], 'She walks in. keep her dress black. he stays by the door.')
        self.assertNotEqual(seed, 7)


if __name__ == '__main__':
    unittest.main()
