"""dots.tts dubbing voice (11 Dec 2026), CPU only, no network, no model:
python -m unittest freevideo_engine.agent.tests.test_dots_voice"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import av  # noqa: F401 - imported before the module patches, which drop what is first imported inside them
import numpy as np

from freevideo_engine.dubbing import backends, dots, service, wavio, worker

RATE = 48000
LONG = ' '.join(['word'] * 40)


def voice(seconds, rate=RATE):
    """A voiced-looking tone (with a short quiet edge) of `seconds`."""
    n = int(seconds * rate)
    tone = (np.sin(np.arange(n) * 2 * np.pi * 180 / rate) * .3).astype(np.float32)
    edge = np.zeros(int(.05 * rate), np.float32)
    return np.concatenate([edge, tone, edge])


class FakeRuntime:
    """Stands in for dots_tts.runtime.DotsTtsRuntime: 0.08 s of voice per word."""
    calls = []

    def __init__(self, path):
        self.path, self.sample_rate = path, RATE

    @classmethod
    def from_pretrained(cls, path, precision='bfloat16'):
        return cls(path)

    def generate(self, *, text, prompt_audio_path, prompt_text, num_steps):
        import torch_stub
        FakeRuntime.calls.append(dict(text=text, prompt_audio_path=prompt_audio_path, prompt_text=prompt_text,
                                      num_steps=num_steps))
        return dict(audio=torch_stub.Tensor(voice(.08 * len(text.split()))), sample_rate=RATE)


def fake_modules():
    """dots_tts.runtime and a tiny tensor with .float().cpu().numpy(), so no torch is needed."""
    class Tensor:
        def __init__(self, data):
            self.data = data

        def float(self):
            return self

        def cpu(self):
            return self

        def numpy(self):
            return self.data[None, :]
    stub = types.ModuleType('torch_stub')
    stub.Tensor = Tensor
    package = types.ModuleType('dots_tts')
    runtime = types.ModuleType('dots_tts.runtime')
    runtime.DotsTtsRuntime = FakeRuntime
    package.runtime = runtime
    return {'dots_tts': package, 'dots_tts.runtime': runtime, 'torch_stub': stub}


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, ECLIPSE_HOME=self.home.name)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.home.cleanup)

    def run_setup(self, free=100 * 2**30):
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            if command[1:3] == ['-m', 'venv']:
                dots.own_python().parent.mkdir(parents=True, exist_ok=True)
                dots.own_python().write_text('')
            if command[1] == '-c':
                (Path(command[-1]) / dots.MODEL_FILE).write_text('weights')
            return types.SimpleNamespace(returncode=0, stdout='', stderr='')
        setup = dots.Setup(run=run, free=lambda folder: free)
        setup.start(wait=True)
        return setup.state(), commands

    def test_setup_makes_python_packages_model_in_order(self):
        state, commands = self.run_setup()
        self.assertEqual(state['phase'], 'done')
        self.assertTrue(state['ready'] and dots.ready())
        self.assertEqual(commands[0][1:3], ['-m', 'venv'])
        self.assertIn('--extra-index-url', commands[1])
        self.assertIn('transformers==4.57.0', commands[1])
        self.assertNotIn(dots.PACKAGE, commands[1])
        self.assertEqual(commands[2][-2:], ['--no-deps', dots.PACKAGE])
        self.assertIn(dots.MODEL_REVISION, commands[3][2])
        for name in ('gradio', 'WeTextProcessing', 'lingua'):   # left out on purpose, see dots.py
            self.assertFalse(any(name.lower() in part.lower() for command in commands for part in command))

    def test_second_setup_does_nothing(self):
        self.run_setup()
        state, commands = self.run_setup()
        self.assertEqual((state['phase'], commands), ('done', []))

    def test_small_drive_refused_before_anything(self):
        state, commands = self.run_setup(free=2 * 2**30)
        self.assertEqual(state['phase'], 'failed')
        self.assertIn('GB free', state['error'])
        self.assertEqual(commands, [])
        self.assertFalse(dots.ready())

    def test_failed_packages_leave_no_marker(self):
        def run(command, **kwargs):
            if command[1:3] == ['-m', 'venv']:
                dots.own_python().parent.mkdir(parents=True, exist_ok=True)
                dots.own_python().write_text('')
                return types.SimpleNamespace(returncode=0, stdout='', stderr='')
            return types.SimpleNamespace(returncode=1, stdout='', stderr='boom\nERROR: no matching torch')
        setup = dots.Setup(run=run, free=lambda folder: 100 * 2**30)
        setup.start(wait=True)
        self.assertIn('no matching torch', setup.state()['error'])
        self.assertFalse((dots.home() / 'packages.ok').exists())


class ShimTest(unittest.TestCase):
    def test_shim_imports_what_dots_text_module_imports(self):
        folder = str(dots.shim_folder())
        saved = {name: sys.modules.pop(name) for name in list(sys.modules) if name.split('.')[0] in ('tn', 'lingua')}
        sys.path.append(folder)
        try:
            from lingua import Language, LanguageDetectorBuilder   # noqa: F401
            from tn.chinese.normalizer import Normalizer as Zh
            from tn.english.normalizer import Normalizer as En
            self.assertEqual(Language.all(), ())
            with self.assertRaises(RuntimeError):
                En().normalize('12 dollars')
            Zh()
        finally:
            sys.path.remove(folder)
            for name in [name for name in sys.modules if name.split('.')[0] in ('tn', 'lingua')]:
                del sys.modules[name]
            sys.modules.update(saved)


class BackendTest(unittest.TestCase):
    def setUp(self):
        FakeRuntime.calls = []
        patch = mock.patch.dict(sys.modules, fake_modules())
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: str(dots.shim_folder()) in sys.path and sys.path.remove(str(dots.shim_folder())))

    def test_registered_and_one_take_per_line(self):
        self.assertIn('dots', backends.names())
        backend = backends.create('dots', '/models/dots', device='cpu')
        self.assertEqual(backend.sample_rate, RATE)
        self.assertIn(str(dots.shim_folder()), sys.path)
        natural, _ = backend.synth(LONG, 'ref.wav', 'hello there', 1.0)
        faster, _ = backend.synth(LONG, 'ref.wav', 'hello there', 1.25)
        slower, _ = backend.synth(LONG, 'ref.wav', 'hello there', 0.8)
        self.assertEqual(len(FakeRuntime.calls), 1)          # the speed passes reuse the one take
        self.assertEqual(FakeRuntime.calls[0]['num_steps'], dots.STEPS)
        self.assertEqual(FakeRuntime.calls[0]['prompt_text'], 'hello there')
        self.assertAlmostEqual(len(faster) / len(natural), 1 / 1.25, delta=.03)
        self.assertAlmostEqual(len(slower) / len(natural), 1 / .8, delta=.03)
        backend.synth('a new line', 'ref.wav', 'hello there', 1.0)
        self.assertEqual(len(FakeRuntime.calls), 2)
        self.assertEqual(len(backend.takes), 1)
        backend.close()
        self.assertIsNone(backend.model)

    def test_worker_fits_dots_lines_to_their_time(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = os.path.join(folder, 'ref.wav')
            wavio.write(reference, voice(3., 24000), 24000)
            text = 'this line has exactly ten words in it for the test'
            natural = .08 * len(text.split())
            request = dict(backend='dots', output_dir=folder, reference=dict(path=reference, text='a reference line'),
                           lines=[dict(id='a', text=text, seconds=natural * 1.15)])
            with mock.patch.object(worker, 'emit'):
                result = worker.run(request, '/models/dots', device='cpu')
            self.assertEqual(result['backend'], 'dots')
            self.assertEqual(result['sample_rate'], RATE)
            row = result['lines'][0]
            self.assertTrue(row['fitted'], row)
            self.assertEqual(len(FakeRuntime.calls), 1)
            data, rate = wavio.read(os.path.join(folder, 'a.wav'))
            self.assertEqual(rate, RATE)
            self.assertAlmostEqual(len(data) / rate, natural * 1.15, delta=.05)


class ServiceTest(unittest.TestCase):
    def spawned(self, backend):
        seen = {}

        def popen(command, **kwargs):
            seen['command'] = command
            return 'child'
        with mock.patch('freevideo_engine.processes.popen', popen):
            service.Service.spawn('/root', dict(comfy_python='/comfy/python'), {}, None, backend)
        return seen['command']

    def test_dots_runs_in_its_own_python(self):
        command = self.spawned('dots')
        self.assertEqual(command[0], str(dots.own_python()))
        self.assertIn('freevideo_engine.dubbing.worker', command)
        self.assertIn(str(dots.model_folder()), command)

    def test_other_backends_keep_the_comfy_python(self):
        self.assertEqual(self.spawned(None)[0], '/comfy/python')
        self.assertEqual(self.spawned('cosyvoice3')[0], '/comfy/python')

    def test_dots_job_needs_dots_set_up_not_the_cosyvoice_pack(self):
        svc = service.Service(lambda: ('/root', {}), lambda: '/input')
        job = dict(lines=[dict(text='hello there', seconds=1.5)], reference=dict(file='voice.wav', text='hi'),
                   backend='dots')
        with mock.patch.object(dots, 'ready', return_value=False), \
                mock.patch.object(service.pack, 'settle', return_value=True):
            with self.assertRaisesRegex(ValueError, 'model_missing'):
                svc.start('dub', dict(job))
        with mock.patch.object(dots, 'ready', return_value=True), \
                mock.patch.object(service.pack, 'settle', return_value=False), \
                mock.patch.object(service.Service, 'resolve', return_value='/input/voice.wav'), \
                mock.patch.object(service.Service, 'work'):
            self.assertIn('job', svc.start('dub', dict(job)))


if __name__ == '__main__':
    unittest.main()
