import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from freevideo_engine import polish_pack


def _film(root):
    out, inp = root / 'output', root / 'input'
    cast = out / 'FreeVideo/.agent/jobs/cast'
    films = out / 'FreeVideo/.agent/jobs/productions'
    cast.mkdir(parents=True)
    films.mkdir(parents=True)
    (inp / 'freevideo/agent/c1').mkdir(parents=True)
    (inp / 'freevideo/agent/c1/face.png').write_bytes(b'png')
    (cast / 'c1.json').write_text(json.dumps(dict(card=dict(kind='character', name='Ann', id='c1',
        images=[dict(label='face', media=dict(file='freevideo/agent/c1/face.png'))]))))
    for take in ('2026-12-06/t1', '2026-12-06/t2', '2026-12-06/spare'):
        (out / 'FreeVideo' / take).mkdir(parents=True)
        (out / 'FreeVideo' / take / 'video.mp4').write_bytes(take.encode())
        (out / 'FreeVideo' / take / 'video.face-detail-x.mp4').write_bytes(b'old clip')
    (out / 'finished').mkdir()
    (out / 'finished/film-branded.mp4').write_bytes(b'film')
    shots = [dict(id='a', chosen=1, takes=[dict(take=1, library_id='2026-12-06/t1'), dict(take=2, library_id='2026-12-06/spare')]),
             dict(id='b', chosen=1, takes=[dict(take=1, library_id='2026-12-06/t2')])]
    record = dict(state=dict(id='f1', title='Test', shots=shots, outputs=[dict(job='j1')]),
                  branded=dict(j1=dict(video=str(out / 'finished/film-branded.mp4'))))
    (films / 'f1.json').write_text(json.dumps(record))
    return out, inp


class PolishPackTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            out, inp = _film(root / 'pc')
            manifest = polish_pack.make(out, inp, 'f1', root / 'pack.zip')
            self.assertEqual([r['take'] for r in manifest['takes']], ['2026-12-06/t1', '2026-12-06/t2'])
            names = zipfile.ZipFile(root / 'pack.zip').namelist()
            self.assertIn('input/freevideo/agent/c1/face.png', names)
            self.assertIn('output/finished/film-branded.mp4', names)
            self.assertFalse(any('spare' in n or 'face-detail-x' in n for n in names))
            pod = root / 'pod'
            polish_pack.unpack(root / 'pack.zip', pod)
            # the rented card redraws t1 and t2 and makes a 4K copy; t2 is reshot on the PC meanwhile
            for take in ('t1', 't2'):
                folder_ = pod / 'output/FreeVideo/2026-12-06' / take
                (folder_ / 'video.before-face.mp4').write_bytes((folder_ / 'video.mp4').read_bytes())
                (folder_ / 'video.mp4').write_bytes(b'polished ' + take.encode())
            (pod / 'output/finished/film-branded-polish-4k.mp4').write_bytes(b'4k')
            polish_pack.results(pod, root / 'back.zip')
            (out / 'FreeVideo/2026-12-06/t2/video.mp4').write_bytes(b'reshot')
            answer = polish_pack.restore(out, inp, root / 'back.zip')
            self.assertEqual((out / 'FreeVideo/2026-12-06/t1/video.mp4').read_bytes(), b'polished t1')
            self.assertEqual((out / 'FreeVideo/2026-12-06/t1/video.before-face.mp4').read_bytes(), b'2026-12-06/t1')
            self.assertEqual((out / 'FreeVideo/2026-12-06/t2/video.mp4').read_bytes(), b'reshot')
            self.assertEqual([s['take'] for s in answer['skipped']], ['2026-12-06/t2'])
            self.assertEqual((out / 'finished/film-branded-polish-4k.mp4').read_bytes(), b'4k')
            # restoring the same results again changes nothing and skips nothing new
            again = polish_pack.restore(out, inp, root / 'back.zip')
            self.assertEqual((out / 'FreeVideo/2026-12-06/t1/video.before-face.mp4').read_bytes(), b'2026-12-06/t1')
            self.assertEqual([s['take'] for s in again['skipped']], ['2026-12-06/t2'])

    def test_refuses_paths_outside(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / 'bad.zip'
            with zipfile.ZipFile(bad, 'w') as pack:
                pack.writestr(polish_pack.MANIFEST, json.dumps(dict(takes=[])))
                pack.writestr('../evil.txt', 'x')
            with self.assertRaises(polish_pack.PolishError):
                polish_pack.unpack(bad, Path(folder) / 'pod')


if __name__ == '__main__':
    unittest.main()
