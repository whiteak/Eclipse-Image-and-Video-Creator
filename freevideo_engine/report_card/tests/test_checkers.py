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
        for test in (checkers.FACE_TEST, checkers.SPEECH_TEST):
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
