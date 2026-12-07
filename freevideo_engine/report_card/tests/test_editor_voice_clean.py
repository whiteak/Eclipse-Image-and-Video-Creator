"""Clearer voice and less noise: the cleaning itself, the saved field, and the page's matching edits."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import editor_voice_clean
from freevideo_engine.comfy_editor import validate

WEB = Path(__file__).resolve().parents[3] / 'web'
RATE = 44100


def speech_like(seconds=6, noise=.02):
    t = np.arange(RATE * seconds) / RATE
    voice = sum(np.sin(2 * np.pi * 180 * k * t) / k for k in range(1, 12)) * .15 * ((t % 2) < 1)
    mixed = voice + np.random.default_rng(1).normal(0, noise, t.size)
    return np.stack([mixed, mixed]).astype(np.float32), t


def rms(values):
    return float(np.sqrt(np.mean(values ** 2)))


def project(cleaned=None):
    sound = dict(id='c2', start=0, frames=48, **{'in': 0}, length=48, source={'kind': 'generated', 'id': 'FreeVideo/cleaned-voice/ab.mp4'},
                 link=None, text='', extend=True, versions=[], volume=1)
    if cleaned is not None:
        sound['cleaned'] = cleaned
    return dict(version=1, id=None, revision=0, serial=3, fps=24, width=64, height=36, name='x', settings=None,
                tracks=[dict(id='v1', kind='video', clips=[]), dict(id='a1', kind='audio', clips=[sound])])


class Cleaning(unittest.TestCase):
    def test_strengths(self):
        self.assertEqual(editor_voice_clean.amounts(.53, 1), (.55, 1))
        for wrong in ((0, 0), (-.1, .5), (.5, 2), ('1', 0), (True, 0) if False else (None, .5)):
            with self.assertRaises(ValueError):
                editor_voice_clean.amounts(*wrong)

    def test_nothing_asked_changes_nothing(self):
        audio, _ = speech_like(2)
        out = editor_voice_clean.clean_audio(audio, RATE, 0, 0)
        self.assertEqual(out.shape, audio.shape)
        self.assertLess(np.abs(out - audio).max(), 1e-5)

    def test_less_noise_keeps_the_voice(self):
        audio, t = speech_like()
        out = editor_voice_clean.clean_audio(audio, RATE, 0, 1)
        self.assertEqual(out.shape, audio.shape)
        pause, words = (t % 2) > 1.2, ((t % 2) > .2) & ((t % 2) < .8)
        self.assertLess(rms(out[0, pause]), rms(audio[0, pause]) / 5)        # at least 14 dB less hiss in the pauses
        self.assertGreater(rms(out[0, words]), rms(audio[0, words]) * .8)    # the words stay

    def test_clearer_voice_keeps_the_level_and_cuts_rumble(self):
        audio, t = speech_like(noise=0)
        hum = (.05 * np.sin(2 * np.pi * 40 * t)).astype(np.float32)
        out = editor_voice_clean.clean_audio(audio + hum, RATE, 1, 0)
        words = ((t % 2) > .2) & ((t % 2) < .8)
        self.assertAlmostEqual(rms(out[0, words]) / rms((audio + hum)[0, words]), 1, delta=.12)
        spectrum = lambda x: np.abs(np.fft.rfft(x[0, RATE * 3 + RATE // 4: RATE * 3 + RATE // 4 + 8192]))   # a pause: only the hum
        bin40 = round(40 * 8192 / RATE)
        self.assertLess(spectrum(out)[bin40], spectrum(audio + hum)[bin40] / 4)
        self.assertLessEqual(np.abs(out).max(), .98 + 1e-6)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test file')
    def test_file_is_made_once_and_kept_the_same_length(self):
        import av
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'talk.m4a'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'anoisesrc=d=3:a=0.05', '-ar', '48000', str(source)], check=True)
            made = editor_voice_clean.clean(folder, 'import:abc', .5, .5, resolve=lambda key: {'audio': source})
            self.assertTrue(made.startswith('generated:FreeVideo/cleaned-voice/') and made.endswith('.mp4'))
            path = Path(folder) / made.split(':', 1)[1]
            with av.open(str(path)) as file:
                seconds = float(file.duration / 1e6)
            self.assertAlmostEqual(seconds, 3, delta=.05)
            stamp = path.stat().st_mtime_ns
            self.assertEqual(editor_voice_clean.clean(folder, 'import:abc', .5, .5, resolve=lambda key: {'audio': source}), made)
            self.assertEqual(path.stat().st_mtime_ns, stamp)
            with self.assertRaises(ValueError):
                editor_voice_clean.clean(folder, 'import:abc', .5, .5, resolve=lambda key: {'audio': None})


class Saved(unittest.TestCase):
    good = {'source': {'kind': 'import', 'id': 'tone'}, 'clarity': .6, 'denoise': 0}

    def test_kept_and_refused(self):
        self.assertEqual(validate(project(self.good))['tracks'][1]['clips'][0]['cleaned'], self.good)
        for wrong in ({**self.good, 'clarity': .33}, {**self.good, 'clarity': 0}, {**self.good, 'source': {'kind': 'x', 'id': 'y'}},
                      {'source': self.good['source'], 'clarity': .5}, 'yes'):
            with self.assertRaises(ValueError, msg=wrong):
                validate(project(wrong))

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_page_matches(self):
        start = project()
        start['tracks'][1]['clips'][0]['source'] = {'kind': 'import', 'id': 'tone'}
        script = ("import * as m from './editor_model.js'; import * as a from './editor_audio_model.js';"
                  f"const p=m.parse({json.dumps(start)});"
                  "const q=a.cleanVoice(p,'c2',{kind:'generated',id:'FreeVideo/cleaned-voice/ab.mp4'},{clarity:.62,denoise:0});"
                  "const r=a.originalVoice(q,'c2'); let refused=false;"
                  "try{m.parse({...JSON.parse(JSON.stringify(q)),tracks:[q.tracks[0],{...q.tracks[1],clips:[{...q.tracks[1].clips[0],cleaned:{...q.tracks[1].clips[0].cleaned,clarity:.33}}]}]})}catch{refused=true}"
                  "console.log(JSON.stringify({q:m.serialize?m.serialize(q):q,r:r.tracks[1].clips[0],refused}))")
        out = subprocess.run(['node', '--input-type=module'], input=script, cwd=WEB, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        page = json.loads(out.stdout)
        self.assertTrue(page['refused'])
        saved = validate({**page['q'], 'id': None, 'revision': 0})
        self.assertEqual(saved['tracks'][1]['clips'][0]['cleaned'], self.good)
        self.assertEqual(page['r']['source'], {'kind': 'import', 'id': 'tone'})
        self.assertNotIn('cleaned', page['r'])


if __name__ == '__main__':
    unittest.main()
