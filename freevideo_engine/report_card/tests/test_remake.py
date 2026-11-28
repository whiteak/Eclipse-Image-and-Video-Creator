import json
import tempfile
import unittest
from pathlib import Path

from freevideo_engine.remake import missing_files, remake_graph

GRAPH = {'media': {'class_type': 'FreeVideoMedia', 'inputs': {'assets': json.dumps([
             {'file': 'refs/a.png', 'role': 'reference', 'enabled': True},
             {'file': 'refs/gone.png', 'role': 'reference', 'enabled': True},
             {'file': 'refs/off.png', 'role': 'reference', 'enabled': False}])}},
         'video': {'class_type': 'FreeVideoGenerate', 'inputs': {'text': 'x', 'seed': 7, 'media': ['media', 0]}}}


class RemakeTest(unittest.TestCase):
    def test_seeds(self):
        same, seed = remake_graph(GRAPH)
        self.assertEqual((seed, same['video']['inputs']['force_regenerate']), (7, True))
        new, seed = remake_graph(GRAPH, 'new')
        self.assertNotEqual(seed, 7)
        self.assertEqual(new['video']['inputs']['seed'], seed)
        self.assertEqual(GRAPH['video']['inputs']['seed'], 7)          # the saved graph is left as it was

    def test_missing_pictures(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'refs').mkdir()
            (Path(root) / 'refs' / 'a.png').write_bytes(b'x')
            self.assertEqual(missing_files(GRAPH, root), ['refs/gone.png'])


if __name__ == '__main__':
    unittest.main()
