"""Sound Studio: python -m unittest freevideo_engine.agent.tests.test_sound_studio"""
import json
import os
import subprocess
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import sound_studio as studio


def done(stdout='', code=0, stderr=''):
    return types.SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)


def process(run, slow=0):
    """A stand-in for subprocess.Popen: `run(command, input=...)` answers once `slow` polls have timed out."""
    class Process:
        killed = []

        def __init__(self, command, **options):
            self.command, self.waits, self.returncode, self.dead = command, slow, None, False

        def communicate(self, sent=None, timeout=None):
            if sent is not None:
                self.sent = sent
            if self.dead:
                return '', ''
            if self.waits:
                self.waits -= 1
                raise subprocess.TimeoutExpired(self.command, timeout)
            answer = run(self.command, input=self.sent)
            self.returncode = answer.returncode
            return answer.stdout, answer.stderr

        def kill(self):
            self.dead = True
            Process.killed.append(self)
    return Process


class Request(unittest.TestCase):
    def test_words_length_and_seed_are_checked(self):
        value = studio.validate({'text': '  heavy   rain on a roof ', 'seconds': 8})
        self.assertEqual((value['text'], value['seconds']), ('heavy rain on a roof', 8.0))
        for bad in ({'text': 'a'}, {'text': 'rain', 'seconds': 31}, {'text': 'rain', 'seconds': 0}, {'text': 'rain', 'seconds': True},
                    {'text': 'rain', 'model': 'x'}, {'text': 'rain', 'seed': -1}, {'text': 'x' * 401}, 'rain'):
            with self.assertRaises(ValueError):
                studio.validate(bad)


class Effects(unittest.TestCase):
    def make(self, root, run, slow=0, **options):
        def convert(wav, target):
            Path(target).write_bytes(b'mp4')
            return 5.0
        self.spawned = process(run, slow)
        return studio.Effects(root, spawn=self.spawned, convert=convert, is_ready=lambda: True, sleep=lambda s: None, **options)

    def wait(self, effects, identity):
        effects.worker and effects.worker.join(10)
        return effects.get(identity)

    def test_a_sound_is_made_saved_with_its_note_and_listed(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            seen = []

            def run(command, **options):
                seen.append((command, json.loads(options['input'])))
                Path(seen[-1][1]['output']).write_bytes(b'wav')
                return done('loading\n{"ok": true, "rate": 48000, "seconds": 5.0}\n')
            effects = self.make(root, run)
            job = self.wait(effects, effects.submit({'text': 'a door slams', 'seconds': 5, 'seed': 7})['id'])
            self.assertEqual(job['state'], 'done')
            request = seen[0][1]
            self.assertEqual((request['prompt'], request['seconds'], request['seed'], request['steps']), ('a door slams', 5.0, 7, 100))
            self.assertTrue(seen[0][0][0].startswith(home))
            saved = Path(root) / job['result']['id']
            self.assertTrue(saved.is_file())
            self.assertFalse(saved.with_name('sound.wav').exists())
            self.assertEqual(json.loads(saved.with_name('sound.json').read_text())['text'], 'a door slams')
            music = Path(root) / studio.MUSIC_FOLDER
            music.mkdir()
            (music / 'film-0a1b.mp4').write_bytes(b'm')
            (music / 'notes.txt').write_bytes(b'n')
            rows = studio.library(root)
            self.assertEqual(sorted(row['kind'] for row in rows), ['effect', 'music'])
            self.assertEqual([row['name'] for row in rows if row['kind'] == 'effect'], ['a door slams'])

    def test_a_failed_sound_says_why_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as root:
            effects = self.make(root, lambda command, **options: done('{"ok": false, "why": "out_of_memory"}', 1))
            job = self.wait(effects, effects.submit({'text': 'a door slams'})['id'])
            self.assertEqual((job['state'], job['reason']), ('failed', 'out_of_memory'))
            self.assertEqual(list((Path(root) / studio.FOLDER).glob('*')), [])

    def test_a_sound_waits_for_a_render_and_is_refused_before_set_up(self):
        with tempfile.TemporaryDirectory() as root:
            busy = [True, True, False]

            def run(command, **options):
                Path(json.loads(options['input'])['output']).write_bytes(b'wav')
                return done('{"ok": true}')
            effects = self.make(root, run, gpu_busy=lambda: busy.pop(0) if busy else False)
            self.assertEqual(self.wait(effects, effects.submit({'text': 'footsteps on gravel'})['id'])['state'], 'done')
            self.assertEqual(busy, [])
            effects.is_ready = lambda: False
            with self.assertRaises(studio.Busy):
                effects.submit({'text': 'footsteps on gravel'})

    def test_a_render_that_starts_stops_the_sound_and_it_is_made_again_after(self):
        with tempfile.TemporaryDirectory() as root:
            # free at the start, a render appears while the model runs, then the card is free again
            busy = [False, True, True, False]

            def run(command, **options):
                Path(json.loads(options['input'])['output']).write_bytes(b'wav')
                return done('{"ok": true}')
            effects = self.make(root, run, slow=1, gpu_busy=lambda: busy.pop(0) if busy else False)
            job = self.wait(effects, effects.submit({'text': 'a car passes'})['id'])
            self.assertEqual(job['state'], 'done')
            self.assertEqual(len(self.spawned.killed), 1)

    def test_cancel_stops_the_model(self):
        with tempfile.TemporaryDirectory() as root:
            started = threading.Event()

            def gpu_busy():
                started.set()
                return False
            effects = self.make(root, lambda command, **options: done('{"ok": true}'), slow=10**6, gpu_busy=gpu_busy)
            identity = effects.submit({'text': 'a long wind'})['id']
            started.wait(5)
            effects.cancel(identity)
            job = self.wait(effects, identity)
            self.assertEqual(job['state'], 'cancelled')
            self.assertEqual(len(self.spawned.killed), 1)
            self.assertEqual(list((Path(root) / studio.FOLDER).glob('*')), [])


class Library(unittest.TestCase):
    def test_only_the_librarys_own_sounds_can_be_deleted(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / studio.FOLDER / (studio.PREFIX + 'a' * 32)
            folder.mkdir(parents=True)
            (folder / 'sound.mp4').write_bytes(b'x')
            music = Path(root) / studio.MUSIC_FOLDER
            music.mkdir()
            (music / 'one.mp4').write_bytes(b'x')
            (Path(root) / 'film.mp4').write_bytes(b'x')
            for bad in ('film.mp4', '../x.mp4', studio.FOLDER + '/voice/sound.mp4', studio.MUSIC_FOLDER + '/../film.mp4', None):
                with self.assertRaises(ValueError):
                    studio.delete(root, bad)
            with self.assertRaises(FileNotFoundError):
                studio.delete(root, studio.MUSIC_FOLDER + '/two.mp4')
            studio.delete(root, studio.FOLDER + '/' + folder.name + '/sound.mp4')
            studio.delete(root, studio.MUSIC_FOLDER + '/one.mp4')
            self.assertFalse(folder.exists())
            self.assertEqual(studio.library(root), [])
            self.assertTrue((Path(root) / 'film.mp4').is_file())


class SetUp(unittest.TestCase):
    def test_set_up_makes_the_python_installs_the_fixed_package_and_fetches_the_model(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            calls = []

            def run(command, **options):
                calls.append(command)
                if '-m' in command and 'venv' in command:
                    studio.own_python().parent.mkdir(parents=True)
                    studio.own_python().write_text('')
                if '-c' in command:
                    (studio.model_folder() / 'model_index.json').write_text('{}')   # the first file in, long before the rest
                    self.assertFalse(studio.ready())
                return done()
            setup = studio.Setup(run=run, free=lambda folder: 100 * 2**30)
            short = studio.Setup(run=run, free=lambda folder: 5 * 2**30)
            short.start(wait=True)
            self.assertEqual((short.state()['phase'], calls), ('failed', []))
            self.assertIn('5 GB free', short.state()['error'])
            self.assertFalse(setup.state()['ready'])
            setup.start(wait=True)
            self.assertEqual((setup.state()['phase'], setup.state()['ready']), ('done', True))
            self.assertEqual(len(calls), 3)
            self.assertIn(studio.PACKAGE, calls[1])
            self.assertIn('@' + studio.PACKAGE_COMMIT, studio.PACKAGE)
            failing = studio.Setup(run=lambda command, **options: done(code=1, stderr='no network'), free=lambda folder: 100 * 2**30)
            failing.start(wait=True)
            self.assertEqual(failing.state()['phase'], 'failed')
            self.assertIn('no network', failing.state()['error'])


class Sound(unittest.TestCase):
    def test_a_wav_becomes_an_mp4_the_timeline_takes(self):
        import av
        import numpy
        with tempfile.TemporaryDirectory() as root:
            wav, target = Path(root) / 'in.wav', Path(root) / 'sound.mp4'
            with av.open(str(wav), 'w') as writer:
                stream = writer.add_stream('pcm_s16le', rate=44100, layout='mono')
                frame = av.AudioFrame.from_ndarray((numpy.sin(numpy.arange(44100) / 20) * 9000).astype('int16')[None], format='s16', layout='mono')
                frame.sample_rate = 44100
                for packet in stream.encode(frame):
                    writer.mux(packet)
                for packet in stream.encode():
                    writer.mux(packet)
            seconds = studio.wav_to_mp4(wav, target)
            self.assertAlmostEqual(seconds, 1.0, delta=.1)
            with av.open(str(target)) as made:
                self.assertEqual((made.streams.audio[0].codec_context.name, made.streams.audio[0].rate), ('aac', 48000))
            self.assertEqual([p.name for p in Path(root).iterdir() if p.name.startswith('.')], [])


if __name__ == '__main__':
    unittest.main()
