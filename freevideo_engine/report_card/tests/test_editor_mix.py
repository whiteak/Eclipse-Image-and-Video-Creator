"""The editor's mixer (track level and left/right) and delivery choices (shape and loudness on export)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_audio, editor_export_options
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'


def project(gain_db=None, pan=None, frames=48):
    sound = dict(id='c2', start=0, frames=frames, **{'in': 0}, length=frames, source={'kind': 'import', 'id': 'tone'},
                 link=None, text='', extend=True, versions=[], volume=1)
    picture = dict(id='c1', start=0, frames=frames, **{'in': 0}, length=frames, source={'kind': 'import', 'id': 'grey'},
                   link=None, text='', extend=True, versions=[])
    a1 = dict(id='a1', kind='audio', clips=[sound])
    if gain_db is not None:
        a1['gain_db'] = gain_db
    if pan is not None:
        a1['pan'] = pan
    return dict(version=1, id=None, revision=0, serial=2, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[picture]), a1])


class Mixer(unittest.TestCase):
    def test_track_fields(self):
        kept = validate(project(gain_db=-6, pan=.5))['tracks'][1]
        self.assertEqual((kept['gain_db'], kept['pan']), (-6, .5))
        self.assertNotIn('gain_db', validate(project(gain_db=0))['tracks'][1])
        with self.assertRaises(ValueError):
            validate(project(gain_db=40))
        with self.assertRaises(ValueError):
            editor_audio.track_fields({'kind': 'video', 'pan': .3})

    def test_level_and_balance(self):
        self.assertEqual(editor_audio.mix_gains({}), (1, 1))
        left, right = editor_audio.mix_gains({'gain_db': -6.0206, 'pan': .5})
        self.assertAlmostEqual(left, .25, 3)
        self.assertAlmostEqual(right, .5, 3)
        track = dict(id='a1', kind='audio', clips=[], gain_db=6.0206, pan=-1)
        out = editor_audio.apply_track_audio(np.full((2, 10), .25), 0, track, [track])
        self.assertAlmostEqual(out[0, 0], .5, 3)
        self.assertEqual(out[1, 0], 0)

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_page_matches(self):
        script = ("import * as a from './editor_audio_model.js'; import * as m from './editor_model.js';"
                  f"const p=m.parse({json.dumps(project())});"
                  "const q=a.setTrackMix(p,'a1',{gain_db:-6.04,pan:2}); const r=a.setTrackMix(q,'a1',{gain_db:0});"
                  "const t={id:'a1',kind:'audio',clips:[],gain_db:6.0206,pan:-1};"
                  "console.log(JSON.stringify({q:[q.tracks[1].gain_db,q.tracks[1].pan],r:[r.tracks[1].gain_db??null,r.tracks[1].pan],"
                  "g:a.mixGains({gain_db:-6.0206,pan:.5}),out:a.applyTrackAudio([[.25,.25],[.25,.25]],0,t,[t]).map(c=>Array.from(c))}))")
        out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        page = json.loads(out.stdout)
        self.assertEqual(page['q'], [-6.04, 1])
        self.assertEqual(page['r'], [None, 1])
        np.testing.assert_allclose(page['g'], editor_audio.mix_gains({'gain_db': -6.0206, 'pan': .5}))
        track = dict(id='a1', kind='audio', clips=[], gain_db=6.0206, pan=-1)
        np.testing.assert_allclose(page['out'], editor_audio.apply_track_audio(np.full((2, 2), .25), 0, track, [track]))
        saved = validate({**project(), 'tracks': [project()['tracks'][0], {**project()['tracks'][1], 'gain_db': -6.04, 'pan': 1}]})
        self.assertEqual(saved['tracks'][1]['gain_db'], -6.04)


class Delivery(unittest.TestCase):
    def test_shapes(self):
        options = editor_export_options.validate({'aspect': '9:16'}, 1344, 768, 48)
        self.assertEqual((options.width, options.height), (768, 1366))
        options = editor_export_options.validate({'aspect': '1:1', 'short': 720}, 1344, 768, 48)
        self.assertEqual((options.width, options.height), (720, 720))
        options = editor_export_options.validate({'aspect': '4:5', 'loudness': 'online'}, 1920, 1080, 48)
        self.assertEqual((options.width, options.height, options.loudness), (1080, 1350, 'online'))
        with self.assertRaises(ValueError):
            editor_export_options.validate({'aspect': '3:1'}, 1344, 768, 48)
        self.assertEqual(editor_export_options.validate({'only': 'sound', 'loudness': 'broadcast'}, 64, 36, 48).loudness, 'broadcast')

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_dialog_sizes_and_options_match(self):
        sizes = [[1344, 768, None, '9:16'], [1344, 768, 720, '16:9'], [1920, 1080, None, '4:5'], [768, 1344, 480, '1:1'], [1000, 562, None, '16:9']]
        script = ("globalThis.document={createElement:()=>({}),head:{append(){}}};"
                  "const d=await import('./editor_export_dialog.js');"
                  f"const s={json.dumps(sizes)};"
                  "console.log(JSON.stringify({sizes:s.map(([w,h,short,a])=>d.shapedSize({width:w,height:h},short,a)),"
                  "o:d.exportOptions({width:1344,height:768,tracks:[{kind:'video',clips:[]},{kind:'audio',clips:[]}]},null,{made_for:'vertical',loudness:'online'})}))")
        out = subprocess.run(['node', '--input-type=module', '-e', script], cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        page = json.loads(out.stdout)
        for (w, h, short, aspect), got in zip(sizes, page['sizes']):
            options = editor_export_options.validate({'aspect': aspect, **({'short': short} if short else {})}, w, h, 48)
            self.assertEqual([got['width'], got['height']], [options.width, options.height], (w, h, short, aspect))
        self.assertEqual(page['o'], {'aspect': '9:16', 'loudness': 'online'})
        editor_export_options.validate(page['o'], 1344, 768, 48)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clips')
    def test_export_reaches_the_loudness_and_shape(self):
        from freevideo_engine import editor_export
        from freevideo_engine.audio_loudness import integrated, true_peak
        import av
        with tempfile.TemporaryDirectory() as folder:
            grey, tone = Path(folder) / 'grey.mp4', Path(folder) / 'tone.wav'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x808080:s=64x36:r=24:d=2', '-pix_fmt', 'yuv420p', str(grey)], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2',
                            '-af', 'volume=-10dB', '-ac', '2', str(tone)], check=True)
            resolve = lambda key: {'video': grey} if key.endswith('grey') else {'audio': tone}
            target = Path(folder) / 'out.mp4'
            seen = []
            editor_export.render(project(pan=-.5), resolve, target, progress=seen.append,
                                 options=editor_export_options.validate({'aspect': '9:16', 'loudness': 'online'}, 64, 36, 48))
            with av.open(str(target)) as media:
                stream = media.streams.video[0]
                self.assertEqual((stream.width, stream.height), (36, 64))
                media.seek(0)
                sound = np.concatenate([f.to_ndarray() for f in media.decode(audio=0)], axis=1).astype(np.float64)
            self.assertAlmostEqual(integrated(sound, 48000), -14, delta=1.)
            self.assertLessEqual(true_peak(sound, 48000), -.5)
            self.assertGreater(np.abs(sound[0]).mean(), 1.8 * np.abs(sound[1]).mean())  # panned left: the right side at half
            self.assertEqual(seen[-1], 1.)
            self.assertEqual(seen, sorted(seen))


if __name__ == '__main__':
    unittest.main()
