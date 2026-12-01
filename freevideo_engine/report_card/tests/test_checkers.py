"""Film check status: python -m unittest freevideo_engine.report_card.tests.test_checkers"""
import sys
import unittest
from unittest import mock

from freevideo_engine.report_card import checkers


class Probe(unittest.TestCase):
    def test_runs_the_test_in_that_python(self):
        self.assertEqual(checkers.probe(sys.executable, 'import json; print(json.dumps(dict(ok=True, why="")))'), (True, ''))
        self.assertEqual(checkers.probe(sys.executable, 'import json; print(json.dumps(dict(ok=False, why="x is missing")))'), (False, 'x is missing'))
        self.assertEqual(checkers.probe(None, ''), (False, 'no Python for it was found'))
        self.assertEqual(checkers.probe(sys.executable, 'raise SystemExit(3)'), (False, 'its Python could not be started'))
        self.assertEqual(checkers.probe('/no/such/python', 'print(1)'), (False, 'its Python could not be started'))

    def test_the_real_tests_answer_in_any_python(self):
        # Without the packages each test says so instead of failing.
        for test in (checkers.face_test(), checkers.SPEECH_TEST):
            ok, why = checkers.probe(sys.executable, test)
            self.assertTrue(ok or why)


class Status(unittest.TestCase):
    def test_kept_until_asked_again_and_says_how_to_fix(self):
        calls = []
        def probe(python, test, timeout=0):
            calls.append(python)
            return (python == 'good', '' if python == 'good' else 'a package is missing')
        checkers._kept.clear()
        with mock.patch.object(checkers, 'probe', probe), \
                mock.patch('freevideo_engine.report_card.face_python', lambda: 'good'), \
                mock.patch('freevideo_engine.report_card.speech.speech_python', lambda: None):
            found = checkers.status()
            self.assertEqual((found['faces']['ok'], found['faces']['help']), (True, ''))
            self.assertFalse(found['speech']['ok'])
            self.assertIn('FREEVIDEO_SPEECH_PYTHON', found['speech']['help'])
            checkers.status()
            self.assertEqual(len(calls), 2)               # kept: not started again
            checkers.status(refresh=True)
            self.assertEqual(len(calls), 4)
            self.assertEqual(checkers.ready(), (True, False))
        checkers._kept.clear()


if __name__ == '__main__':
    unittest.main()


class Setup(unittest.TestCase):
    def run_setup(self, fail_at=None):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        calls = []
        with tempfile.TemporaryDirectory() as root:
            def run(command, **options):
                calls.append(command)
                if '-m' in command and 'venv' in command:
                    python = checkers.own_python('speech')
                    python.parent.mkdir(parents=True)
                    python.write_text('')
                wrong = fail_at is not None and len(calls) == fail_at
                return SimpleNamespace(returncode=1 if wrong else 0, stdout='', stderr='line one\nERROR: no wheel' if wrong else '')
            checkers._setups.clear()
            with mock.patch.object(checkers, 'home', lambda: Path(root)):
                started = checkers.start_setup('speech', run=run, wait=True)
                return started, calls, checkers.setup_state('speech')

    def test_environment_then_fixed_packages_then_model(self):
        started, calls, state = self.run_setup()
        self.assertTrue(started)
        self.assertEqual(state, dict(phase='done', error=''))
        self.assertEqual(calls[0][1:3], ['-m', 'venv'])
        self.assertEqual(calls[1][-2:], ['faster-whisper', 'numpy'])
        self.assertIn('small.en', calls[2][-1])

    def test_a_failed_step_is_said_in_plain_words(self):
        _, calls, state = self.run_setup(fail_at=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(state, dict(phase='failed', error='a package could not be installed (ERROR: no wheel)'))

    def test_only_known_checkers(self):
        with self.assertRaises(ValueError):
            checkers.start_setup('anything')

    def test_an_eclipse_made_checker_is_found(self):
        import tempfile
        from pathlib import Path
        from freevideo_engine.report_card import speech
        with tempfile.TemporaryDirectory() as root, mock.patch.object(checkers, 'home', lambda: Path(root)), \
                mock.patch.dict('os.environ', {}, clear=False), mock.patch.object(speech, 'SPEECH_PYTHON_FALLBACK', Path(root) / 'none'):
            __import__('os').environ.pop('FREEVIDEO_SPEECH_PYTHON', None)
            self.assertIsNone(speech.speech_python())
            python = checkers.own_python('speech')
            python.parent.mkdir(parents=True)
            python.write_text('')
            self.assertEqual(speech.speech_python(), str(python))
