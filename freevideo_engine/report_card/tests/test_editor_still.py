"""Still pictures (logos) on the layer track: kept once, saved by the same rules on both sides, laid through their
see-through parts in the export."""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_layer, editor_still
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def logo_png(width=40, height=20):
    """Green on the left half, see-through on the right half."""
    from PIL import Image
    pixels = np.zeros((height, width, 4), np.uint8)
    pixels[:, :width // 2] = (0, 255, 0, 255)
    out = io.BytesIO()
    Image.fromarray(pixels, 'RGBA').save(out, 'PNG')
    return out.getvalue()


def project(picture='0123456789abcdef', layer=None, **changes):
    background = dict(id='c1', start=0, frames=48, **{'in': 0}, length=48, source={'kind': 'import', 'id': 'red'},
                      link=None, text='', extend=True, versions=[])
    still = dict(id='c2', start=0, frames=48, **{'in': 0}, length=editor_layer.STILL_LENGTH, source=None, picture=picture,
                 layer=layer or {'fill': True})
    still.update(changes)
    return dict(version=1, id=None, revision=0, serial=2, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[background]), dict(id='a1', kind='audio', clips=[]),
                        dict(id='v2', kind='layer', clips=[still])])


class Kept(unittest.TestCase):
    def test_saved_once_with_its_size(self):
        with tempfile.TemporaryDirectory() as root:
            item = editor_still.save('logo.png', logo_png(), root)
            self.assertEqual((item['name'], item['width'], item['height']), ('logo.png', 40, 20))
            self.assertEqual(editor_still.save('again.png', logo_png(), root)['id'], item['id'])
            self.assertEqual([row['id'] for row in editor_still.listed(root)], [item['id']])
            self.assertEqual(editor_still.load(item['id'], root).shape, (20, 40, 4))
            for wrong in (b'', b'not a picture', b'GIF89a' + b'\0' * 20):
                with self.assertRaises(ValueError):
                    editor_still.save('x', wrong, root)
            with self.assertRaises(ValueError):
                editor_still.path('../etc', root)


class Saved(unittest.TestCase):
    def test_rules(self):
        clip = validate(project())['tracks'][-1]['clips'][0]
        self.assertEqual((clip['picture'], clip['source']), ('0123456789abcdef', None))
        for wrong in (project(picture='nope'), project(**{'in': 4}), project(length=48),
                      project(source={'kind': 'import', 'id': 'red'})):
            with self.assertRaises(ValueError):
                validate(wrong)

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_page_matches(self):
        script = ("import * as m from './editor_model.js'; import * as l from './editor_layer_model.js';"
                  "const base={version:1,id:null,revision:0,serial:1,fps:24,width:640,height:360,name:'x',settings:null,tracks:["
                  "{id:'v1',kind:'video',clips:[{id:'c1',start:0,frames:240,in:0,length:240,source:{kind:'import',id:'red'},link:null,text:'',extend:true,versions:[]}]},{id:'a1',kind:'audio',clips:[]}]};"
                  "const {record,id}=l.addLayer(m.parse(base),{picture:'0123456789abcdef',at:24,frames:216,width:400,height:200});"
                  "const trimmed=l.trimLayer(record,id,'start',2); const later=l.trimLayer(trimmed,id,'start',48);"
                  "let refused=false; try{l.addLayer(m.parse(base),{picture:'BAD',at:0,frames:10})}catch{refused=true}"
                  "console.log(JSON.stringify({record:m.serialize(record),trimmed:m.find(trimmed,id),later:m.find(later,id),refused,state:m.clipState(m.find(record,id))}))")
        out = subprocess.run(['node', '--input-type=module'], input=script, cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        page = json.loads(out.stdout)
        self.assertTrue(page['refused'])
        self.assertEqual(page['state'], 'done')
        saved = validate(page['record'])['tracks'][-1]['clips'][0]
        self.assertEqual((saved['picture'], saved['start'], saved['frames'], saved['in'], saved['length']),
                         ('0123456789abcdef', 24, 216, 0, editor_layer.STILL_LENGTH))
        self.assertEqual(saved['layer']['size'], .2)
        self.assertGreater(saved['layer']['x'], .5)           # top right
        self.assertLess(saved['layer']['y'], .5)
        self.assertEqual((page['trimmed']['start'], page['trimmed']['in'], page['trimmed']['frames']), (2, 0, 238))
        self.assertEqual((page['later']['start'], page['later']['in']), (48, 0))


@unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clip')
class Export(unittest.TestCase):
    def test_see_through_parts_show_the_picture_under(self):
        from freevideo_engine import editor_export
        import av
        with tempfile.TemporaryDirectory() as folder:
            red = Path(folder) / 'red.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0xff0000:s=64x36:r=24:d=2',
                            '-pix_fmt', 'yuv420p', str(red)], check=True)
            editor_still.set_root(folder)
            try:
                item = editor_still.save('logo.png', logo_png(64, 36), folder)
                resolve = lambda key: {'video': red}
                frame = editor_export.render_frame(project(item['id']), resolve, 10).astype(int)
                self.assertGreater(frame[18, 10, 1], 200)    # left half: the logo's green
                self.assertLess(frame[18, 10, 0], 60)
                self.assertGreater(frame[18, 54, 0], 200)    # right half: see-through, the red under it
                self.assertLess(frame[18, 54, 1], 60)
                half = editor_export.render_frame(project(item['id'], layer={'fill': True, 'opacity': .5}), resolve, 10).astype(int)
                self.assertTrue(100 < half[18, 10, 1] < 160 and 100 < half[18, 10, 0] < 160, half[18, 10])
                target = Path(folder) / 'out.mp4'
                editor_export.render(project(item['id']), resolve, target)
                with av.open(str(target)) as video:
                    frames = [f.to_ndarray(format='rgb24').astype(int) for f in video.decode(video=0)]
                self.assertEqual(len(frames), 48)
                self.assertGreater(frames[30][18, 10, 1], 180)
                self.assertGreater(frames[30][18, 54, 0], 180)
            finally:
                editor_still.set_root(None)


if __name__ == '__main__':
    unittest.main()
