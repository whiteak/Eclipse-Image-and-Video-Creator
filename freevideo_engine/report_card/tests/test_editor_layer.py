"""The editor's layer track: a picture over the main picture (logo, picture in picture, cutaway)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_layer
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def node(script):
    out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def project(layer=None, start=12, frames=24, **clip):
    picture = dict(id='c1', start=0, frames=48, **{'in': 0}, length=48, source={'kind': 'import', 'id': 'red'},
                   link=None, text='', extend=True, versions=[])
    over = dict(id='c2', start=start, frames=frames, **{'in': 0}, length=48, source={'kind': 'import', 'id': 'blue'},
                layer=layer or {}, **clip)
    return dict(version=1, id=None, revision=0, serial=2, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[picture]), dict(id='a1', kind='audio', clips=[]),
                        dict(id='v2', kind='layer', clips=[over])])


class Record(unittest.TestCase):
    def test_kept_and_ordered(self):
        saved = validate(project({'x': .8, 'size': .35, 'fade_in': 6}))
        self.assertEqual([t['id'] for t in saved['tracks']], ['v1', 'a1', 'v2'])
        self.assertEqual(saved['tracks'][2]['clips'][0]['layer'], {'x': .8, 'fade_in': 6})
        # With text too, every track keeps its place.
        text = project()
        text['serial'] = 3
        text['tracks'].insert(0, dict(id='t1', kind='text', clips=[dict(id='c3', start=0, frames=24, text='Hi')]))
        self.assertEqual([t['id'] for t in validate(text)['tracks']], ['v1', 'a1', 'v2', 't1'])

    def test_refused(self):
        for bad in (project({'size': 2}), project({'spin': 1}), project({'fade_in': 1.5}), project(frames=60),
                    project(pending='running'), project(text='words')):
            with self.assertRaises(ValueError):
                validate(bad)
        two = project()
        two['tracks'][2]['clips'].append(dict(two['tracks'][2]['clips'][0], id='c1'))
        with self.assertRaises(ValueError):
            validate(two)

    def test_box_and_strength(self):
        layer = editor_layer.fields({'layer': {'x': .75, 'y': .5, 'size': .5}})
        self.assertEqual(editor_layer.box(layer, 16, 9, 64, 36), (32., 18 - 9., 32., 18.))
        self.assertEqual(editor_layer.box({**layer, 'fill': True}, 16, 9, 64, 36), (0., 0., 64., 36.))
        clip = {'start': 10, 'frames': 20}
        faded = {**layer, 'fade_in': 4, 'fade_out': 4, 'opacity': .5}
        self.assertAlmostEqual(editor_layer.strength(faded, clip, 10), .5 * .125)
        self.assertAlmostEqual(editor_layer.strength(faded, clip, 20), .5)
        self.assertAlmostEqual(editor_layer.strength(faded, clip, 29), .5 * .125)

    def test_composite_clips_to_the_frame(self):
        under = np.zeros((10, 10, 3), np.uint8)
        over = np.full((4, 4, 3), 200, np.uint8)
        out = editor_layer.composite(under, over, 8, -2, .5)
        self.assertEqual(int(out[0, 9, 0]), 100)
        self.assertEqual(int(out[2, 9, 0]), 0)
        self.assertEqual(int(out[0, 7, 0]), 0)
        self.assertIs(editor_layer.composite(under, over, 20, 20, 1), under)


@unittest.skipUnless(shutil.which('node'), 'node reads the page module')
class Page(unittest.TestCase):
    def test_page_matches(self):
        rec = project({'x': .8, 'fade_in': 6})
        page = node(
            "import * as e from './editor_model.js'; import * as l from './editor_layer_model.js';"
            f"const p=e.parse({json.dumps(rec)});"
            "const moved=e.move(p,'c2',20); const trimmed=e.trim(p,'c2','start',16); const ended=e.trim(p,'c2','end',99);"
            "const set=l.setLayer(p,['c2'],{opacity:.5,fill:true});"
            "const added=e.insertSource(e.parse({...p,tracks:p.tracks.slice(0,2)}),{source:{kind:'import',id:'blue'},frames:30,hasVideo:true,hasAudio:true,width:16,height:9,at:5,targetTrack:'v2'});"
            "const L=l.layerFields(p.tracks[2].clips[0]);"
            "console.log(JSON.stringify({p:e.serialize(p),moved:moved.tracks[2].clips[0].start,trimmed:trimmed.tracks[2].clips[0],"
            "ended:ended.tracks[2].clips[0].frames,set:set.tracks[2].clips[0].layer,added:added.tracks.map(t=>[t.id,t.clips.length]),"
            "addedClip:added.tracks.at(-1).clips[0],box:l.layerBox(L,16,9,64,36),strength:[10,14,20,35].map(f=>l.layerStrength(L,p.tracks[2].clips[0],f)),"
            "corner:l.cornerPlace('bottom right',.35,16,9,1344,768)}))")
        saved = validate(rec)
        self.assertEqual(validate(page['p']), saved)
        self.assertEqual(page['moved'], 20)
        self.assertEqual((page['trimmed']['start'], page['trimmed']['in'], page['trimmed']['frames']), (16, 4, 20))
        self.assertEqual(page['ended'], 48)   # no further than the source
        self.assertEqual(page['set'], {'x': .8, 'fade_in': 6, 'opacity': .5, 'fill': True})
        self.assertEqual(page['added'], [['v1', 1], ['a1', 0], ['v2', 1]])
        self.assertEqual({k: page['addedClip'][k] for k in ('start', 'frames', 'in', 'length')}, {'start': 5, 'frames': 30, 'in': 0, 'length': 30})
        layer = editor_layer.fields(saved['tracks'][2]['clips'][0])
        np.testing.assert_allclose(page['box'], editor_layer.box(layer, 16, 9, 64, 36))
        clip = saved['tracks'][2]['clips'][0]
        np.testing.assert_allclose(page['strength'], [editor_layer.strength(layer, clip, f) for f in (10, 14, 20, 35)])
        x, y = page['corner']['x'], page['corner']['y']
        left, top, w, h = editor_layer.box({**editor_layer.LAYER_DEFAULTS, 'x': x, 'y': y}, 16, 9, 1344, 768)
        self.assertAlmostEqual(1344 - (left + w), 1344 * .04, delta=1)
        self.assertAlmostEqual(768 - (top + h), 1344 * .04, delta=1)


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clips')
class Export(unittest.TestCase):
    def test_the_layer_is_drawn_over_the_picture(self):
        from freevideo_engine import editor_export
        import av
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, colour in (('red', '0xff0000'), ('blue', '0x0000ff')):
                paths[name] = Path(folder) / f'{name}.mp4'
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=c={colour}:s=64x36:r=24:d=2',
                                '-pix_fmt', 'yuv420p', str(paths[name])], check=True)
            resolve = lambda key: {'video': paths[key.split(':')[1]]}
            rec = project({'x': .75, 'y': .5, 'size': .5})
            before = editor_export.render_frame(rec, resolve, 5).astype(int)
            self.assertGreater(before[18, 48, 0], 200)
            during = editor_export.render_frame(rec, resolve, 20).astype(int)
            self.assertGreater(during[18, 48, 2], 200)     # inside the layer: blue
            self.assertLess(during[18, 48, 0], 60)
            self.assertGreater(during[18, 16, 0], 200)     # outside it: still red
            self.assertGreater(during[3, 48, 0], 200)      # above it (a 16:9 box half as wide is 18 high)
            half = editor_export.render_frame(project({'fill': True, 'opacity': .5}), resolve, 20).astype(int)
            self.assertTrue(100 < half[..., 0].mean() < 160 and 100 < half[..., 2].mean() < 160, half.mean(axis=(0, 1)))
            target = Path(folder) / 'out.mp4'
            editor_export.render(rec, resolve, target)
            with av.open(str(target)) as video:
                frames = [f.to_ndarray(format='rgb24').astype(int) for f in video.decode(video=0)]
            self.assertEqual(len(frames), 48)
            self.assertGreater(frames[20][18, 48, 2], 180)
            self.assertGreater(frames[40][18, 48, 0], 180)  # after the layer ends
