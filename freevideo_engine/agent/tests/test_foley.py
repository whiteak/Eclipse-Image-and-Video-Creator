"""Sound Studio "Match a video" (HunyuanVideo-Foley), CPU only, no network, no model:
python -m unittest freevideo_engine.agent.tests.test_foley"""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from freevideo_engine import foley, sound_studio as studio
from freevideo_engine.agent.tests.test_sound_studio import done, process

CLIP = '2026-12-11/' + 'a' * 32


def tiny_video(path, seconds=2., fps=24, sound=True):
    """A small H.264 clip with a quiet tone, made with PyAV."""
    import av
    from fractions import Fraction
    with av.open(str(path), 'w', format='mp4') as writer:
        picture = writer.add_stream('libx264', rate=fps)
        picture.width, picture.height, picture.pix_fmt = 64, 48, 'yuv420p'
        audio = writer.add_stream('aac', rate=48000, layout='stereo') if sound else None
        for index in range(int(seconds * fps)):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), index * 4 % 255, np.uint8), format='rgb24')
            for packet in picture.encode(frame):
                writer.mux(packet)
        for packet in picture.encode():
            writer.mux(packet)
        if audio is not None:
            n = int(seconds * 48000)
            tone = (np.sin(np.arange(n) * 2 * np.pi * 220 / 48000) * .1).astype(np.float32)
            for at in range(0, n, 1024):
                block = np.ascontiguousarray(np.stack([tone[at:at + 1024]] * 2))
                frame = av.AudioFrame.from_ndarray(block, format='fltp', layout='stereo')
                frame.sample_rate, frame.pts, frame.time_base = 48000, at, Fraction(1, 48000)
                for packet in audio.encode(frame):
                    writer.mux(packet)
            for packet in audio.encode(None):
                writer.mux(packet)


class Request(unittest.TestCase):
    def test_clip_words_and_times_are_checked(self):
        value = foley.validate({'clip': CLIP, 'text': '  a mug   set down ', 'start': 1, 'seconds': 5, 'seed': 3})
        self.assertEqual((value['text'], value['start'], value['seconds'], value['seed']), ('a mug set down', 1.0, 5.0, 3))
        self.assertEqual(foley.validate({'clip': CLIP})['text'], '')        # words are optional: the picture leads
        for bad in ({'clip': '../x'}, {'clip': CLIP, 'seconds': 16}, {'clip': CLIP, 'seconds': .5}, {'clip': CLIP, 'start': -1},
                    {'clip': CLIP, 'text': 'x' * 301}, {'clip': CLIP, 'seconds': True}, {'clip': CLIP, 'model': 'xl'},
                    {'clip': CLIP, 'seed': -1}, {}, 'clip'):
            with self.assertRaises(ValueError):
                foley.validate(bad)


class SetUp(unittest.TestCase):
    def run_setup(self, home, free=100 * 2**30):
        calls = []

        def run(command, **options):
            calls.append(command)
            if 'venv' in command:
                foley.own_python().parent.mkdir(parents=True)
                foley.own_python().write_text('')
            return done()
        setup = foley.Setup(run=run, free=lambda folder: free)
        setup.start(wait=True)
        return setup, calls

    def test_nothing_is_fetched_until_the_licence_is_accepted(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            setup, calls = self.run_setup(home)
            self.assertEqual((setup.state()['phase'], calls), ('failed', []))
            self.assertIn('licence', setup.state()['error'])
            foley.accept()
            short, calls = self.run_setup(home, free=5 * 2**30)
            self.assertEqual(calls, [])
            self.assertIn('5 GB free', short.state()['error'])

    def test_set_up_installs_cuda_torch_first_then_the_rest_then_fetches_only_the_listed_files(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            foley.accept()
            self.assertFalse(foley.ready())
            setup, calls = self.run_setup(home)
            self.assertEqual((setup.state()['phase'], setup.state()['ready']), ('done', True))
            self.assertEqual(len(calls), 4)
            self.assertIn('venv', calls[0])
            self.assertEqual(calls[1][-5:], ['--index-url', foley.TORCH_INDEX, 'torch', 'torchvision', 'torchaudio'])
            self.assertNotIn('torch', calls[2])
            self.assertNotIn('gradio', ' '.join(calls[2]))
            fetch = calls[3][calls[3].index('-c') + 1]
            self.assertIn(repr(foley.MODEL_FILES), fetch)
            self.assertNotIn('hunyuanvideo_foley_xl.pth', fetch)
            self.assertIn('allow_patterns=%r' % foley.CODE_FILES, fetch)     # the code, not the demo's videos
            self.assertEqual(calls[3][-1], home + os.sep + 'foley')
            (Path(home) / 'foley' / foley.LICENCE).unlink()
            self.assertFalse(foley.ready())


class Mix(unittest.TestCase):
    def test_effects_land_at_their_time_under_the_takes_sound_at_the_same_loudness(self):
        from freevideo_engine.audio_loudness import integrated, true_peak
        rate, n = 48000, 48000 * 4
        own = np.stack([np.sin(np.arange(n) * 2 * np.pi * 300 / rate) * .2] * 2).astype(np.float32)
        effects = np.zeros((2, rate), np.float32)
        effects[:, 100:200] = .9                                          # a click 100 samples in
        mixed = foley.under(own, effects, 1.5)
        self.assertEqual(mixed.shape, own.shape)
        self.assertAlmostEqual(integrated(mixed, rate), integrated(own, rate), delta=.5)
        self.assertLessEqual(true_peak(mixed, rate), foley.CEILING_DB + .05)
        difference = np.abs(mixed - own * (mixed[:, :rate].std() / own[:, :rate].std())).max(axis=0)
        self.assertEqual(int(np.argmax(difference)) // 100, (int(1.5 * rate) + 100) // 100)
        silent = foley.under(np.zeros((2, n), np.float32), effects, 0)
        self.assertGreater(np.abs(silent).max(), .2)                      # a silent take still gets its effects

    def test_a_clip_is_cut_for_the_model_and_returned_with_the_effects_under_its_sound(self):
        import av
        with tempfile.TemporaryDirectory() as root:
            video, clip, effect, out = (Path(root) / name for name in ('take.mp4', 'cut.mp4', 'fx.wav', 'with.mp4'))
            tiny_video(video, seconds=3)
            seconds = foley.cut(video, 1., 1.5, clip)
            self.assertAlmostEqual(seconds, 1.5, delta=.05)
            with av.open(str(clip)) as made:
                self.assertEqual(len(made.streams.audio), 0)
            foley.save_wav(effect, np.full((2, 48000), .3, np.float32))
            foley.with_effects(video, effect, 1., out)
            with av.open(str(out)) as made, av.open(str(video)) as before:
                self.assertEqual(made.streams.video[0].frames or 72, before.streams.video[0].frames or 72)
                self.assertEqual(made.streams.audio[0].rate, 48000)
            self.assertFalse((Path(root) / '.mix.wav').exists())


class Jobs(unittest.TestCase):
    def make(self, root, run, slow=0, **options):
        def convert(wav, target):
            Path(target).write_bytes(b'mp4')
            return 4.0

        def cut(video, start, seconds, target):
            Path(target).write_bytes(b'clip')
            return seconds

        def mix(video, effects, at, target):
            Path(target).write_bytes(b'with')
        self.spawned, self.released = process(run, slow), []
        return foley.Foley(root, spawn=self.spawned, convert=convert, cut=cut, mix=mix, is_ready=lambda: True,
                           sleep=lambda s: None, release=lambda: self.released.append(1), **options)

    def saved(self, root):
        folder = Path(root) / 'FreeVideo' / CLIP
        folder.mkdir(parents=True)
        (folder / 'video.mp4').write_bytes(b'take')

    def wait(self, jobs, identity):
        jobs.worker and jobs.worker.join(10)
        return jobs.get(identity)

    def test_a_match_is_made_saved_as_a_studio_effect_with_its_clip_and_listed(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            self.saved(root)
            seen = []

            def run(command, **options):
                seen.append((command, json.loads(options['input'])))
                Path(seen[-1][1]['output']).write_bytes(b'wav')
                return done('{"ok": true, "rate": 48000, "seconds": 4.0}')
            jobs = self.make(root, run)
            job = self.wait(jobs, jobs.submit({'clip': CLIP, 'text': 'a mug set down', 'start': 2, 'seconds': 4, 'seed': 5})['id'])
            self.assertEqual(job['state'], 'done')
            command, request = seen[0]
            self.assertEqual(command[1:], ['-I', str(Path(foley.__file__).with_name('foley_worker.py'))])
            self.assertEqual((request['prompt'], request['seconds'], request['seed'], request['steps']), ('a mug set down', 4, 5, 50))
            self.assertIn('speech', request['negative'])
            self.assertTrue(request['hf_home'].startswith(home))
            self.assertEqual(self.released, [1])
            sound = Path(root) / job['result']['id']
            note = json.loads(sound.with_name('sound.json').read_text())
            self.assertEqual((note['kind'], note['licence'], note['clip']), ('foley', foley.LICENCE_NAME, CLIP))
            self.assertEqual(sorted(p.name for p in sound.parent.iterdir()), ['sound.json', 'sound.mp4', 'video.mp4'])
            rows = studio.library(root)
            self.assertEqual(rows[0]['video'], job['result']['video'])

    def test_out_of_memory_is_said_plainly_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            self.saved(root)
            jobs = self.make(root, lambda command, **options: done('{"ok": false, "why": "out_of_memory"}'))
            job = self.wait(jobs, jobs.submit({'clip': CLIP})['id'])
            self.assertEqual((job['state'], job['reason']), ('failed', 'out_of_memory'))
            self.assertEqual(list((Path(root) / studio.FOLDER).glob('*')), [])

    def test_a_missing_clip_fails_and_a_render_that_starts_stops_the_match_which_is_made_again(self):
        with tempfile.TemporaryDirectory() as root:
            jobs = self.make(root, lambda command, **options: done('{"ok": true}'))
            self.assertEqual(self.wait(jobs, jobs.submit({'clip': CLIP})['id'])['reason'], 'the video is no longer in the library')
            self.saved(root)
            busy = [False, True, True, False]

            def run(command, **options):
                Path(json.loads(options['input'])['output']).write_bytes(b'wav')
                return done('{"ok": true}')
            jobs = self.make(root, run, slow=1, gpu_busy=lambda: busy.pop(0) if busy else False)
            self.assertEqual(self.wait(jobs, jobs.submit({'clip': CLIP})['id'])['state'], 'done')
            self.assertEqual(len(self.spawned.killed), 1)

    def test_cancel_stops_the_model(self):
        with tempfile.TemporaryDirectory() as root:
            self.saved(root)
            started = threading.Event()

            def gpu_busy():
                started.set()
                return False
            jobs = self.make(root, lambda command, **options: done('{"ok": true}'), slow=10**6, gpu_busy=gpu_busy)
            identity = jobs.submit({'clip': CLIP})['id']
            started.wait(5)
            jobs.cancel(identity)
            self.assertEqual(self.wait(jobs, identity)['state'], 'cancelled')
            self.assertEqual(list((Path(root) / studio.FOLDER).glob('*')), [])


if __name__ == '__main__':
    unittest.main()
