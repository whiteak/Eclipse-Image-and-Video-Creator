"""The Colour tab's scopes and Match colour: the page grades pixels as the export does, and a match lands close."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_color

WEB = Path(__file__).resolve().parents[3] / 'web'


def node(script):
    out = subprocess.run(['node', '--input-type=module'], input=script, cwd=WEB, capture_output=True, encoding='utf-8', timeout=120)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which('node'), 'node reads the page modules')
class Page(unittest.TestCase):
    def test_graded_pixels_match_the_export(self):
        rng = np.random.default_rng(3)
        pixels = rng.integers(0, 256, (12, 12, 3), dtype=np.uint8)
        rgba = np.concatenate([pixels, np.full((12, 12, 1), 255, np.uint8)], axis=2)
        looks = [{'exposure': .4, 'contrast': .3}, {'temperature': .6, 'tint': -.3, 'saturation': 1.4},
                 {'midtones': .5, 'shadows': .4, 'highlights': -.3, 'saturation': .2}, {'saturation': 0}]
        page = node("import {gradePixels} from './editor_scopes.js';"
                    f"const px={json.dumps(rgba.ravel().tolist())}; const looks={json.dumps(looks)};"
                    "console.log(JSON.stringify(looks.map(l=>Array.from(gradePixels(new Uint8ClampedArray(px),l)))))")
        for look, got in zip(looks, page):
            want = editor_color.apply(pixels, {'frames': 1, 'color': look}, 0).astype(int)
            got = np.array(got, int).reshape(12, 12, 4)[..., :3]
            self.assertLessEqual(np.abs(got - want).max(), 1, look)

    def test_match_finds_its_way_back(self):
        rng = np.random.default_rng(5)
        pixels = rng.integers(20, 236, (36, 64, 3), dtype=np.uint8)
        # The same picture with a grade put on it: the match should take it most of the way back.
        graded = editor_color.apply(pixels, {'frames': 1, 'color': {'exposure': -.4, 'temperature': .5}}, 0)
        rgba = lambda p: np.concatenate([p, np.full((36, 64, 1), 255, np.uint8)], axis=2).ravel().tolist()
        page = node("import {matchColor, pictureStats} from './editor_color_match.js';"
                    f"const a=new Uint8ClampedArray({json.dumps(rgba(pixels))}), b=new Uint8ClampedArray({json.dumps(rgba(graded))});"
                    "console.log(JSON.stringify({back:matchColor(b,pictureStats(a)),same:matchColor(a,pictureStats(a))}))")
        self.assertEqual(page['same'], {})
        back = editor_color.apply(graded, {'frames': 1, 'color': page['back']}, 0).astype(float)
        self.assertLess(abs(back.mean() - pixels.mean()), 4)
        self.assertLess(page['back']['temperature'], -.15)
        self.assertGreater(page['back']['exposure'], .15)
