"""The editor's slow zoom/pan on a part and the animated ways a text comes in."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_motion, editor_text
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def node(script):
    out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def record(**extra):
    clip = dict(id='c1', start=0, frames=24, **{'in': 0}, length=24, source={'kind': 'import', 'id': 'abc'},
                link=None, text='', extend=True, versions=[], **extra)
    return dict(version=1, id=None, revision=0, serial=1, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[clip]), dict(id='a1', kind='audio', clips=[])])


class Motion(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(editor_motion.fields({'kind': 'zoom_in'}), {'kind': 'zoom_in', 'amount': .15})
        self.assertEqual(editor_motion.fields({'kind': 'pan_left', 'amount': 9}), {'kind': 'pan_left', 'amount': .5})
        self.assertEqual(editor_motion.fields({'kind': 'spin'}), {})
        kept = validate(record(motion={'kind': 'zoom_out', 'amount': .2}))['tracks'][0]['clips'][0]
        self.assertEqual(kept['motion'], {'kind': 'zoom_out', 'amount': .2})
        with self.assertRaises(ValueError):
            editor_motion.clip_fields({'motion': {'kind': 'zoom_in'}}, 'audio')

    def test_the_move_always_covers_the_frame(self):
        for kind in editor_motion.KINDS:
            for local in (0, 11, 23):
                s, dx, dy = editor_motion.at({'kind': kind, 'amount': .3}, 24, local)
                self.assertGreaterEqual(s, 1)
                self.assertLessEqual(abs(dx), (s - 1) / 2 + 1e-9)
                self.assertLessEqual(abs(dy), (s - 1) / 2 + 1e-9)

    def test_zoom_in_grows_the_middle(self):
        pixels = np.zeros((36, 64, 3), np.uint8)
        pixels[14:22, 28:36] = 255
        start = editor_motion.apply(pixels, {'frames': 24, 'motion': {'kind': 'zoom_in', 'amount': .5}}, 0)
        end = editor_motion.apply(pixels, {'frames': 24, 'motion': {'kind': 'zoom_in', 'amount': .5}}, 23)
        self.assertGreater((end > 128).sum(), (start > 128).sum() * 1.8)
        self.assertGreater(int(end[18, 32, 0]), 200)

    @unittest.skipUnless(shutil.which('node'), 'node reads the page module')
    def test_page_matches(self):
        cases = [[kind, a, local] for kind in editor_motion.KINDS for a, local in ((.15, 0), (.4, 13), (.5, 23))]
        page = node("import * as m from './editor_motion_fields.js'; import * as e from './editor_model.js';"
                    f"const c={json.dumps(cases)}; const p=e.parse({json.dumps(record())});"
                    "const q=e.setMotion(p,'c1',{kind:'pan_up',amount:.7}); const r=e.setMotion(q,'c1',{});"
                    "console.log(JSON.stringify({at:c.map(([k,a,l])=>m.motionAt({kind:k,amount:a},24,l)),q:q.tracks[0].clips[0].motion,r:r.tracks[0].clips[0].motion??null}))")
        for (kind, a, local), got in zip(cases, page['at']):
            np.testing.assert_allclose(got, editor_motion.at({'kind': kind, 'amount': a}, 24, local), atol=1e-12)
        self.assertEqual(page['q'], {'kind': 'pan_up', 'amount': .5})
        self.assertIsNone(page['r'])


class TextComesIn(unittest.TestCase):
    clip = dict(id='c9', start=10, frames=48, text='Hello\nthere', text_kind='text')

    def test_animation_numbers(self):
        style = dict(editor_text.TEXT_DEFAULTS, animate='rise')
        first, held = editor_text.animation(style, self.clip, 10), editor_text.animation(style, self.clip, 30)
        self.assertGreater(first['drop'], .7)
        self.assertLess(first['alpha'], .1)
        self.assertEqual((held['drop'], held['alpha']), (0, 1))
        typing = [editor_text.animation(dict(style, animate='type'), self.clip, n)['chars'] for n in (10, 15, 40, 57)]
        self.assertEqual(typing, sorted(typing))
        self.assertEqual(typing[-1], 10)
        self.assertEqual(editor_text.clean_style({'animate': 'pop'}), {'animate': 'pop'})
        with self.assertRaises(ValueError):
            editor_text.clean_style({'animate': 'spin'})

    @unittest.skipUnless(shutil.which('node'), 'node reads the page module')
    def test_page_matches(self):
        frames = [10, 12, 16, 21, 22, 40, 57]
        page = node("import * as x from './editor_text_model.js';"
                    f"const c={json.dumps(self.clip)}; const f={json.dumps(frames)};"
                    "console.log(JSON.stringify(['rise','pop','type','none'].map(a=>f.map(n=>x.animation({...x.TEXT_DEFAULTS,animate:a},c,n)))))")
        for kind, row in zip(['rise', 'pop', 'type', 'none'], page):
            for n, got in zip(frames, row):
                want = editor_text.animation(dict(editor_text.TEXT_DEFAULTS, animate=kind), self.clip, n)
                for key in ('drop', 'scale', 'alpha'):
                    self.assertAlmostEqual(got[key], want[key], 9)
                self.assertEqual(got['chars'], want['chars'])

    def test_painted_text_moves_and_types(self):
        width, height = 320, 180
        base = np.zeros((height, width, 3), np.uint8)
        style = dict(editor_text.TEXT_DEFAULTS, animate='rise')
        clip = dict(self.clip, text='Hello')
        def lit_rows(number, animate):
            entries = [dict(clip, style=dict(style, animate=animate), opacity=1,
                            motion=dict(editor_text.animation(dict(style, animate=animate), clip, number), alpha=1))]
            out = editor_text.paint(base, entries, width, height)
            return np.nonzero(out.max(axis=(1, 2)) > 100)[0], (out > 100).sum()
        early, _ = lit_rows(12, 'rise')
        settled, full = lit_rows(40, 'rise')
        self.assertGreater(early.mean(), settled.mean() + 5)  # still coming up from below
        _, typed = lit_rows(12, 'type')
        self.assertLess(typed, full * .7)
        _, small = lit_rows(10, 'pop')
        self.assertLess(small, full * .8)


if __name__ == '__main__':
    unittest.main()
