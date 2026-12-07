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



def two_parts(transition, **after):
    first = dict(id='c1', start=0, frames=24, **{'in': 0}, length=48, source={'kind': 'import', 'id': 'red'},
                 link=None, text='', extend=True, versions=[])
    second = dict(id='c2', start=24, frames=24, **{'in': 12}, length=48, source={'kind': 'import', 'id': 'blue'},
                  link=None, text='', extend=True, versions=[], transition=transition, **after)
    return dict(version=1, id=None, revision=0, serial=2, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[first, second]), dict(id='a1', kind='audio', clips=[])])


class Transitions(unittest.TestCase):
    def test_fields(self):
        from freevideo_engine import editor_transition as tr
        self.assertEqual(tr.fields({'kind': 'dissolve', 'frames': 12}), {'kind': 'dissolve', 'frames': 12})
        self.assertEqual(tr.fields({'kind': 'spin', 'frames': 12}), {})
        self.assertEqual(tr.fields({'kind': 'wipe', 'frames': 1}), {})
        kept = validate(two_parts({'kind': 'dip_black', 'frames': 12}))['tracks'][0]['clips'][1]
        self.assertEqual(kept['transition'], {'kind': 'dip_black', 'frames': 12})
        with self.assertRaises(ValueError):
            tr.clip_fields({'transition': {'kind': 'dissolve', 'frames': 4}}, 'audio')

    def test_windows_are_centred_and_need_touching_parts(self):
        from freevideo_engine import editor_transition as tr
        clips = two_parts({'kind': 'dissolve', 'frames': 12})['tracks'][0]['clips']
        [window] = tr.windows(clips)
        self.assertEqual((window['start'], window['cut'], window['end']), (18, 24, 30))
        self.assertEqual(tr.other_frame(window, 18)[1], 12 - 6)      # the next part's frames before its start
        self.assertEqual(tr.other_frame(window, 29)[1], 24 + 5)      # the part before plays on past its end
        clips[1]['start'] = 30
        self.assertEqual(tr.windows(clips), [])
        clips[1]['start'] = 24; clips[0]['speed'] = 2
        self.assertEqual(tr.windows(clips), [])
        clips[1]['transition'] = {'kind': 'dip_white', 'frames': 12}
        self.assertEqual(len(tr.windows(clips)), 1)  # a dip needs no handles

    def test_dip_reaches_full_black_at_the_cut(self):
        from freevideo_engine import editor_transition as tr
        self.assertAlmostEqual(tr.dip_amount(.5), 1)
        self.assertAlmostEqual(tr.dip_amount(0), 0)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clips')
    def test_export_dissolve_and_dip(self):
        from freevideo_engine import editor_export
        import av
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, colour in (('red', '0xff0000'), ('blue', '0x0000ff')):
                paths[name] = Path(folder) / f'{name}.mp4'
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c={colour}:s=64x36:r=24:d=2',
                                '-pix_fmt', 'yuv420p', str(paths[name])], check=True)
            resolve = lambda key: {'video': paths[key.split(':')[1]]}
            project = two_parts({'kind': 'dissolve', 'frames': 12})
            middle = editor_export.render_frame(project, resolve, 24).astype(int)   # at the cut, a little past half
            self.assertTrue(80 < middle[..., 0].mean() < 170 and 80 < middle[..., 2].mean() < 170, middle.mean(axis=(0, 1)))
            before = editor_export.render_frame(project, resolve, 10).astype(int)
            self.assertGreater(before[..., 0].mean(), 200)
            target = Path(folder) / 'out.mp4'
            editor_export.render(project, resolve, target)
            with av.open(str(target)) as video:
                frames = [f.to_ndarray(format='rgb24').astype(int).mean(axis=(0, 1)) for f in video.decode(video=0)]
            self.assertGreater(frames[10][0], 200)
            self.assertTrue(60 < frames[21][0] < 200 and 30 < frames[21][2] < 170, frames[21])
            self.assertGreater(frames[40][2], 200)
            dip = two_parts({'kind': 'dip_black', 'frames': 12})
            self.assertLess(editor_export.render_frame(dip, resolve, 23).mean(), 40)
            self.assertLess(editor_export.render_frame(dip, resolve, 24).mean(), 40)

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_page_rules_match(self):
        from freevideo_engine import editor_transition as tr
        project = two_parts({'kind': 'wipe', 'frames': 13})
        script = ("import * as x from './editor_transition_fields.js'; import * as m from './editor_model.js';"
                  f"const r={json.dumps(project)}; const p=m.parse(r); const w=x.transitionWindows(p.tracks[0].clips);"
                  "const at=[17,18,23,24,30,31].map(n=>{const a=x.transitionAt(w,n);return a.window?[a.progress,x.otherFrame(a.window,n).frame]:null;});"
                  "const q=m.setTransition(p,'c2',{}); const s=m.split(p,'c2',30);"
                  "console.log(JSON.stringify({w:w.map(v=>[v.start,v.cut,v.end,v.kind]),at,dip:[0,.25,.5,.9].map(x.dipAmount),"
                  "cleared:q.tracks[0].clips[1].transition??null,halves:s.tracks[0].clips.map(c=>c.transition??null),"
                  "edge:[0,.3,1].map(x.wipeEdge)}))")
        out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        page = json.loads(out.stdout)
        found = tr.windows(validate(project)['tracks'][0]['clips'])
        self.assertEqual(page['w'], [[w['start'], w['cut'], w['end'], w['kind']] for w in found])
        for n, got in zip([17, 18, 23, 24, 30, 31], page['at']):
            window, progress = tr.at(found, n)
            if window is None:
                self.assertIsNone(got)
            else:
                self.assertAlmostEqual(got[0], progress, 9)
                self.assertEqual(got[1], tr.other_frame(window, n)[1])
        np.testing.assert_allclose(page['dip'], [tr.dip_amount(p) for p in (0, .25, .5, .9)])
        np.testing.assert_allclose(page['edge'], [p * (1 + 2 * tr.WIPE_SOFT) - tr.WIPE_SOFT for p in (0, .3, 1)])
        self.assertIsNone(page['cleared'])
        self.assertEqual(page['halves'], [None, {'kind': 'wipe', 'frames': 13}, None])


if __name__ == '__main__':
    unittest.main()
