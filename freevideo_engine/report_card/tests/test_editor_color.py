"""The editor's Colour tab: record fields, the export's pixels, and the preview's numbers matching them."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_color
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def record(**clip_extra):
    clip = dict(id='c1', start=0, frames=24, **{'in': 0}, length=24, source={'kind': 'import', 'id': 'abc'},
                link=None, text='', extend=True, versions=[], **clip_extra)
    return dict(version=1, id=None, revision=0, serial=1, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[clip]), dict(id='a1', kind='audio', clips=[])])


class Fields(unittest.TestCase):
    def test_only_changed_values_are_kept_and_big_ones_clamp(self):
        self.assertEqual(editor_color.color_fields({}), {})
        self.assertEqual(editor_color.color_fields({'exposure': 0, 'saturation': 1}), {})
        self.assertEqual(editor_color.color_fields({'exposure': 9, 'tint': 'red', 'vignette': -1, 'contrast': .25}),
                         {'exposure': 2, 'contrast': .25})

    def test_fades_are_whole_frames_and_white_only_with_a_fade(self):
        self.assertEqual(editor_color.fade_fields({'in': 12, 'out': 0, 'to': 'white'}), {'in': 12, 'to': 'white'})
        self.assertEqual(editor_color.fade_fields({'to': 'white'}), {})
        self.assertEqual(editor_color.fade_fields({'in': 1.5, 'out': 999}), {})

    def test_the_record_keeps_colour_on_pictures_only(self):
        kept = validate(record(color={'exposure': .5, 'saturation': 1}, picture_fade={'in': 6}))
        clip = kept['tracks'][0]['clips'][0]
        self.assertEqual(clip['color'], {'exposure': .5})
        self.assertEqual(clip['picture_fade'], {'in': 6})
        self.assertNotIn('color', validate(record(color={'saturation': 1}))['tracks'][0]['clips'][0])
        with self.assertRaises(ValueError):
            editor_color.clip_fields({'color': {'exposure': 1}}, 'audio')

    def test_an_untouched_part_gets_no_look_of_its_own(self):
        clip = validate(record())['tracks'][0]['clips'][0]
        self.assertFalse(editor_color.active(clip))
        pixels = np.full((4, 4, 3), 100, np.uint8)
        self.assertIs(editor_color.apply(pixels, clip, 0), pixels)


class Pixels(unittest.TestCase):
    grey = np.full((36, 64, 3), 128, np.uint8)

    def test_exposure_and_saturation(self):
        out = editor_color.apply(self.grey, {'frames': 24, 'color': {'exposure': 1}}, 0)
        self.assertEqual(int(out[0, 0, 0]), 255)
        red = np.zeros((2, 2, 3), np.uint8); red[..., 0] = 200
        mono = editor_color.apply(red, {'frames': 24, 'color': {'saturation': 0}}, 0)
        self.assertTrue(np.all(mono[..., 0] == mono[..., 1]))

    def test_warm_adds_red_and_takes_blue(self):
        out = editor_color.apply(self.grey, {'frames': 24, 'color': {'temperature': .5}}, 0)
        self.assertGreater(int(out[0, 0, 0]), 128)
        self.assertLess(int(out[0, 0, 2]), 128)

    def test_vignette_darkens_corners_not_the_middle(self):
        out = editor_color.apply(self.grey, {'frames': 24, 'color': {'vignette': 1}}, 0)
        self.assertEqual(int(out[18, 32, 0]), 128)
        self.assertLess(int(out[0, 0, 0]), 60)

    def test_fades_start_and_end_in_black_or_white(self):
        clip = {'frames': 24, 'picture_fade': {'in': 6, 'out': 6}}
        self.assertLess(int(editor_color.apply(self.grey, clip, 0)[0, 0, 0]), 25)
        self.assertEqual(int(editor_color.apply(self.grey, clip, 12)[0, 0, 0]), 128)
        self.assertLess(int(editor_color.apply(self.grey, clip, 23)[0, 0, 0]), 25)
        white = {'frames': 24, 'picture_fade': {'out': 6, 'to': 'white'}}
        self.assertGreater(int(editor_color.apply(self.grey, white, 23)[0, 0, 0]), 230)


@unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
class PreviewMatchesExport(unittest.TestCase):
    """The page's filter numbers come from web/editor_color_fields.js; they must be the export's."""
    samples = [{}, {'exposure': .7, 'contrast': -.4, 'highlights': .3, 'shadows': -.6, 'temperature': .8, 'tint': -.3},
               {'midtones': .5, 'saturation': 1.6, 'vignette': .4}, {'saturation': 0, 'contrast': 1}]

    def node(self, script):
        out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_filter_numbers(self):
        page = self.node("import * as c from './editor_color_fields.js';"
                         f"const s={json.dumps(self.samples)};"
                         "console.log(JSON.stringify(s.map(x=>({l:c.lines(x),e:c.exponent(x),m:c.saturationMatrix(x),"
                         "v:[0,.3,.5,.8,1].map(d=>c.vignetteShade(x.vignette||0,d)),"
                         "f:[0,3,12,20,23].map(n=>c.fadeAmount({in:5,out:4},24,n))}))))")
        for color, got in zip(self.samples, page):
            slopes, intercepts = editor_color.lines(color)
            self.assertEqual(len(got['l']['slopes']), 3)
            for a, b in zip(got['l']['slopes'], slopes):
                self.assertAlmostEqual(a, b, 9)
            self.assertAlmostEqual(got['l']['intercept'], intercepts[0], 9)
            self.assertAlmostEqual(got['e'], editor_color.exponent(color), 9)
            np.testing.assert_allclose(got['m'], editor_color.saturation_matrix(color), atol=1e-9)
            np.testing.assert_allclose(got['v'], [editor_color.vignette_shade(color.get('vignette', 0), d) for d in (0, .3, .5, .8, 1)], atol=1e-9)
            np.testing.assert_allclose(got['f'], [editor_color.fade_amount({'in': 5, 'out': 4}, 24, n) for n in (0, 3, 12, 20, 23)], atol=1e-9)

    def test_fields_and_the_model(self):
        raw = {'exposure': 9, 'tint': 'red', 'vignette': -1, 'contrast': .25, 'midtones': .123456}
        page = self.node("import * as c from './editor_color_fields.js'; import * as m from './editor_model.js';"
                         f"const r={json.dumps(record())};"
                         f"const raw={json.dumps(raw)};"
                         "let p=m.parse(r); p=m.setColor(p,['c1'],{color:raw,picture_fade:{in:6,out:300,to:'white'}});"
                         "const one=p.tracks[0].clips[0];"
                         "let q=m.split(p,'c1',10); const [a,b]=q.tracks[0].clips;"
                         "const off=m.setColor(p,'c1',{color:{}}).tracks[0].clips[0];"
                         "console.log(JSON.stringify({fields:c.colorFields(raw),one,a:a.picture_fade,b:b.picture_fade,bc:b.color,off:off.color??null,"
                         "back:m.parse(JSON.parse(JSON.stringify(m.serialize(p)))).tracks[0].clips[0].color}))")
        self.assertEqual(page['fields'], editor_color.color_fields(raw))
        self.assertEqual(page['one']['color'], editor_color.color_fields(raw))
        self.assertEqual(page['one']['picture_fade'], {'in': 6, 'to': 'white'})  # 300 is past the most a fade can be
        self.assertEqual(page['a'], {'in': 6, 'to': 'white'})
        self.assertIsNone(page.get('b'))
        self.assertEqual(page['bc'], editor_color.color_fields(raw))
        self.assertIsNone(page['off'])
        self.assertEqual(page['back'], editor_color.color_fields(raw))
        # And the server keeps what the page saves.
        saved = validate(record(color=page['one']['color'], picture_fade=page['one']['picture_fade']))
        self.assertEqual(saved['tracks'][0]['clips'][0]['color'], page['one']['color'])


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clip')
class Export(unittest.TestCase):
    def test_the_saved_frame_and_the_export_carry_the_colour(self):
        from freevideo_engine import editor_export
        import av
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'grey.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x808080:s=64x36:r=24:d=1',
                            '-pix_fmt', 'yuv420p', str(source)], check=True)
            project = record(color={'saturation': 0, 'exposure': -1}, picture_fade={'in': 4})
            resolve = lambda key: {'video': source}
            middle = editor_export.render_frame(project, resolve, 12)
            self.assertAlmostEqual(float(middle.mean()), 64, delta=4)
            first = editor_export.render_frame(project, resolve, 0)
            self.assertLess(float(first.mean()), 16)
            target = Path(folder) / 'out.mp4'
            editor_export.render(project, resolve, target)
            with av.open(str(target)) as video:
                frames = [f.to_ndarray(format='rgb24').mean() for f in video.decode(video=0)]
            self.assertLess(frames[0], 16)
            self.assertAlmostEqual(frames[12], 64, delta=4)


if __name__ == '__main__':
    unittest.main()
