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


class BestOfTest(unittest.TestCase):
    def test_finds_each_new_take_by_its_seed_and_skips_a_stopped_one(self):
        import io
        import time
        from unittest import mock
        from freevideo_engine import remake as rm
        with tempfile.TemporaryDirectory() as root:
            library = Path(root, 'FreeVideo', '2026-11-29')
            seeds, folders = iter([11, 22, 33]), {}
            def queue(url, output_root, input_root, identity, seed):
                s = next(seeds)
                return dict(prompt_id='p%d' % s, seed=s)
            def history(url, timeout=60):
                pid = url.rsplit('/', 1)[1]
                s = int(pid[1:])
                if s != 22:   # take 22 is stopped; 11 and 33 save a video (33 first, then an unrelated take)
                    for seed in (s, 99):
                        folder = library / ('%032d' % (seed * 10 + len(folders)))
                        folder.mkdir(parents=True); (folder / 'video.mp4').write_bytes(b'v'); folders[folder] = seed
                        time.sleep(.01)
                status = 'error' if s == 22 else 'success'
                return io.BytesIO(json.dumps({pid: {'status': {'status_str': status}}}).encode())
            states = []
            with mock.patch.object(rm, 'remake', queue), mock.patch('urllib.request.urlopen', history), \
                    mock.patch.object(rm, 'take_seed', lambda folder: folders.get(Path(folder))):
                made = rm.best_of('u', root, root, 'first/take', 4, lambda **v: states.append(v), poll=0)
            self.assertEqual(made[0], 'first/take')
            self.assertEqual(len(made), 3)
            self.assertEqual(sorted(folders[library / m.split('/')[1]] for m in made[1:]), [11, 33])
            self.assertEqual(states[-1]['phase'], 'complete')

    def test_takes_bounds(self):
        from freevideo_engine import remake as rm
        with self.assertRaises(ValueError):
            rm.best_of('u', 'o', 'i', 'x', 1)
