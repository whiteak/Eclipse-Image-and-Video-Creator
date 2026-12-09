"""faces.py scores a turned face against the angled pictures, with a stand-in face model (no insightface here)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

try:
    import cv2
except ImportError:   # pragma: no cover
    cv2 = None

STUB = '''
import numpy as np
class _Face:
    def __init__(self, vector, turned):
        self.normed_embedding = vector / np.linalg.norm(vector)
        self.bbox = np.array([10., 10., 110., 130.])
        # eyes at x 40 and 80; the nose half way (front on) or a quarter span further right (turn 0.5)
        self.kps = np.array([[40., 50.], [80., 50.], [70. if turned else 60., 70.]])
class FaceAnalysis:
    def __init__(self, **kwargs): pass
    def prepare(self, **kwargs): pass
    def get(self, image):
        b, g, r = (float(v) for v in image.reshape(-1, 3).mean(0))
        return [_Face(np.array([r, g, b]) + 1e-6, turned=b > 100)]
'''


@unittest.skipIf(cv2 is None, 'needs opencv')
class FacesProcess(unittest.TestCase):
    def test_turned_face_gets_an_angle_score(self):
        with tempfile.TemporaryDirectory() as root:
            stub = Path(root) / 'stub' / 'insightface'
            stub.mkdir(parents=True)
            (stub / '__init__.py').write_text('')
            (stub / 'app.py').write_text(STUB)
            def picture(name, bgr):
                path = Path(root) / name
                cv2.imwrite(str(path), np.full((64, 64, 3), bgr, np.uint8))
                return str(path)
            front = picture('front.png', (0, 0, 255))          # red: the front-on card picture
            turned = picture('turned.png', (0, 200, 0))        # green: the three-quarter picture
            shot = picture('shot.png', (120, 200, 30))          # a turned face that looks like the turned picture
            job = dict(video=shot, refs={'Ann': [front]}, angles={'Ann': [turned]}, step=1)
            env = dict(os.environ, PYTHONPATH=str(Path(root) / 'stub'))
            script = Path(__file__).resolve().parents[1] / 'faces.py'
            out = subprocess.run([sys.executable, str(script)], input=json.dumps(job), capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            face, = json.loads(out.stdout)['samples'][0]['faces']
            self.assertEqual(face['name'], 'Ann')
            self.assertAlmostEqual(face['look'], .5, places=2)
            self.assertGreater(face['angle'], .8)
            self.assertLess(face['score'], .3)


if __name__ == '__main__':
    unittest.main()
