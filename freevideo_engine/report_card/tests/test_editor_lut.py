"""Imported .cube LUTs: kept once, applied exactly by the export, and previewed by a close fit on the page."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_color, editor_lut
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def node(script):
    out = subprocess.run(['node', '--input-type=module'], input=script, cwd=WEB, capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def look(rgb):
    """A typical creative look: warmer, a little less saturated, a soft S-curve."""
    r, g, b = rgb
    y = .2126 * r + .7152 * g + .0722 * b
    r, g, b = (y + (c - y) * .85 for c in (r, g, b))
    r, b = r * 1.06 + .02, b * .92
    s = lambda v: min(1, max(0, v)) ** 1.1 * .9 + .05
    return s(r), s(g), s(b)


def cube(size=17, f=look, title='Warm'):
    lines = [f'TITLE "{title}"', f'LUT_3D_SIZE {size}']
    for b in range(size):
        for g in range(size):
            for r in range(size):
                lines.append(' '.join('%.6f' % v for v in f((r / (size - 1), g / (size - 1), b / (size - 1)))))
    return '\n'.join(lines) + '\n'


class Lut(unittest.TestCase):
    def test_identity_changes_nothing_and_amount_mixes(self):
        pixels = np.random.default_rng(1).integers(0, 256, (8, 8, 3), dtype=np.uint8)
        same = editor_lut.parse_cube(cube(5, lambda c: c))
        self.assertLessEqual(np.abs(editor_lut.apply(pixels, same).astype(int) - pixels).max(), 1)
        invert = editor_lut.parse_cube(cube(2, lambda c: tuple(1 - v for v in c)))
        self.assertLessEqual(np.abs(editor_lut.apply(pixels, invert).astype(int) - (255 - pixels.astype(int))).max(), 1)
        half = editor_lut.apply(pixels, invert, .5).astype(int)
        self.assertLessEqual(np.abs(half - 127.5).max(), 1)

    def test_bad_files_are_refused(self):
        for text in ('LUT_3D_SIZE 2\n0 0 0\n', 'LUT_1D_SIZE 4\n0 0 0\n', 'hello', cube(2, lambda c: c).replace('1.000000', 'nan', 1)):
            with self.assertRaises(ValueError):
                editor_lut.parse_cube(text)

    def test_kept_once_listed_and_used_by_the_export(self):
        with tempfile.TemporaryDirectory() as root:
            first = editor_lut.save('Warm look', cube(), root)
            again = editor_lut.save('Warm look', cube(), root)
            self.assertEqual(first, again)
            self.assertEqual(editor_lut.listed(root), [first])
            with self.assertRaises(ValueError):
                editor_lut.path('../x', root)
            editor_lut.set_root(root)
            try:
                pixels = np.full((4, 4, 3), 128, np.uint8)
                clip = {'frames': 1, 'color': {'lut': first['id']}}
                out = editor_color.apply(pixels, clip, 0)
                want = np.array(look((128 / 255,) * 3)) * 255
                self.assertLessEqual(np.abs(out[0, 0].astype(float) - want).max(), 1.5)
                # A LUT whose file is gone is left out rather than stopping the export.
                gone = editor_color.apply(pixels, {'frames': 1, 'color': {'lut': '0' * 16}}, 0)
                self.assertTrue((gone == pixels).all())
            finally:
                editor_lut.set_root(None)

    def test_record_fields(self):
        self.assertEqual(editor_color.color_fields({'lut': 'abcdef0123456789', 'lut_amount': .5}), {'lut': 'abcdef0123456789', 'lut_amount': .5})
        self.assertEqual(editor_color.color_fields({'lut': 'abcdef0123456789', 'lut_amount': 1}), {'lut': 'abcdef0123456789'})
        self.assertEqual(editor_color.color_fields({'lut': '../etc', 'lut_amount': .5}), {})
        clip = dict(id='c1', start=0, frames=24, **{'in': 0}, length=24, source={'kind': 'import', 'id': 'abc'},
                    link=None, text='', extend=True, versions=[], color={'lut': 'abcdef0123456789', 'exposure': .2})
        record = dict(version=1, id=None, revision=0, serial=1, fps=24, width=64, height=36, name='x', settings=None,
                      tracks=[dict(id='v1', kind='video', clips=[clip]), dict(id='a1', kind='audio', clips=[])])
        self.assertEqual(validate(record)['tracks'][0]['clips'][0]['color'], {'exposure': .2, 'lut': 'abcdef0123456789'})


@unittest.skipUnless(shutil.which('node'), 'node reads the page modules')
class Page(unittest.TestCase):
    def test_page_reads_the_same_lut_and_its_fit_is_close(self):
        text = cube()
        rng = np.random.default_rng(2)
        colours = rng.random((200, 3)).round(4).tolist()
        page = node("import {parseCube, sampleLUT, fitLUT, applyFit, lutFields} from './editor_lut.js'; import {colorFields} from './editor_color_fields.js';"
                    f"const lut=parseCube({json.dumps(text)}); const c={json.dumps(colours)}; const fit=fitLUT(lut,1), half=fitLUT(lut,.5);"
                    "console.log(JSON.stringify({exact:c.map(x=>sampleLUT(lut,x)),fit:c.map(x=>applyFit(fit,x)),half:c.map(x=>applyFit(half,x)),"
                    "fields:colorFields({lut:'abcdef0123456789',lut_amount:.5,exposure:.2}),bad:lutFields({lut:'nope'})}))")
        lut = editor_lut.parse_cube(text)
        pixels = (np.array(colours) * 255 + .5).astype(np.uint8)[None]
        exported = editor_lut.apply(pixels, lut)[0].astype(float) / 255
        rounded = np.array(colours)
        # The page's exact sample and the export agree.
        self.assertLess(np.abs(np.array(page['exact']) - editor_lut.apply((rounded * 255)[None].astype(np.uint8), lut)[0] / 255).max(), 3 / 255)
        # The preview's fit is close to the export: within 2% on average, 6% at worst for a usual look.
        error = np.abs(np.array(page['fit']) - exported)
        self.assertLess(error.mean(), .02)
        self.assertLess(error.max(), .06)
        half_error = np.abs(np.array(page['half']) - (rounded + (exported - rounded) * .5))
        self.assertLess(half_error.mean(), .02)
        self.assertEqual(page['fields'], {'exposure': .2, 'lut': 'abcdef0123456789', 'lut_amount': .5})
        self.assertEqual(page['bad'], {})
