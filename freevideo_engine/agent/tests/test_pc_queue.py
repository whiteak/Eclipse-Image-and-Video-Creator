"""The PC test queue: python -m unittest freevideo_engine.agent.tests.test_pc_queue"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('pc_queue', ROOT / 'scripts' / 'pc_queue.py')
pc_queue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc_queue)


class Fake:
    """Eclipse as the queue sees it: a film that finishes on the third read, sounds that are done at once."""
    def __init__(self, film_status='finished'):
        self.calls, self.reads, self.film_status = [], 0, film_status

    def agent(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.endswith('/drama/start'):
            return (200, {'id': 'd1'}) if body['screenplay'].get('shots') else (400, {'error': {'message': 'no shots'}})
        if path.startswith('/freevideo/agent/cast'):
            return 200, {'cards': [{'id': 'c0123456789ab', 'name': 'Ava'}]}
        if path.endswith('/drama/plan'):
            return (200, {'request': {'screenplay': dict(body['screenplay'], planned=True)}}) if body['screenplay'].get('shots') else (400, {'error': {'message': 'no shots'}})
        self.reads += 1
        if self.reads < 3:
            return 200, {'status': 'running'}
        if self.film_status == 'finished':
            return 200, {'status': 'finished', 'outputs': [{'library_id': 'L1', 'report': {'summary': '2 shots, 12 seconds.'}}]}
        return 200, {'status': 'failed', 'error_en': 'A shot had no good take.'}

    def call(self, method, path, body=None, headers=None, timeout=120):
        self.calls.append((method, path, body))
        if path == '/freevideo/sound-studio/effects' and method == 'GET':
            return 200, {'setup': {'ready': True}}
        if path == '/freevideo/sound-studio/effects':
            return 200, {'job': {'id': 'x-1', 'state': 'queued'}}
        if path.startswith('/freevideo/sound-studio/effects?id='):
            return 200, {'job': {'id': 'x-1', 'state': 'done', 'result': {'seconds': 5}}}
        return (200, {'ok': True}) if path == '/freevideo/switches' else (404, None)


def quiet(*words):
    pass


class Queue(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / 'film.json').write_text(json.dumps({'title': 'T', 'characters': {'ava': {'card': 'ava'}, 'bo': {'card': 'Nobody'}}, 'shots': [{'id': 'a', 'action': 'x'}]}))
        (self.root / 'empty.json').write_text(json.dumps({'title': 'T', 'shots': []}))
        self.steps = [
            {'id': 'ok', 'type': 'command', 'run': [sys.executable, '-c', 'print("fine")']},
            {'id': 'bad', 'type': 'command', 'run': [sys.executable, '-c', 'import sys; print("broke"); sys.exit(3)']},
            {'id': 'setup', 'type': 'sound_setup'},
            {'id': 'door', 'type': 'sound', 'text': 'a door slams'},
            {'id': 'film', 'type': 'film', 'script': '{here}/film.json', 'name': 'Two-shot film'},
            {'id': 'nofilm', 'type': 'film', 'script': '{here}/empty.json'},
            {'id': 'needs', 'type': 'command', 'run': ['{python}', '-c', 'print(1)', '{output}']},
            {'id': 'read', 'type': 'http', 'path': '/freevideo/switches'},
            {'id': 'ears', 'type': 'note', 'say': 'Listen to the door.'},
        ]
        (self.root / 'list.json').write_text(json.dumps({'steps': self.steps}))

    def tearDown(self):
        self.folder.cleanup()

    def go(self, eclipse, **more):
        steps = pc_queue.read_steps(self.root / 'list.json')
        return pc_queue.run(steps, self.root / 'out', eclipse, names={'here': str(self.root)}, sleep=lambda seconds: None, say=quiet, **more)

    def test_every_step_runs_and_a_failure_does_not_stop_the_rest(self):
        self.eclipse = Fake()
        results = self.go(self.eclipse)
        self.assertEqual({key: row['passed'] for key, row in results.items()},
                         {'ok': True, 'bad': False, 'setup': True, 'door': True, 'film': True, 'nofilm': False, 'needs': False, 'read': True, 'ears': None})
        self.assertIn('--set output=', results['needs']['said'])
        self.assertIn('L1', results['film']['said'])
        started = [call[2] for call in self.eclipse.calls if call[1].endswith('/drama/start')][0]['screenplay']
        self.assertEqual(started['characters'], {'ava': {'card': 'c0123456789ab'}, 'bo': {}})   # names became card ids
        self.assertTrue(started['planned'])                                                    # the checked script is the one filmed
        self.assertIn('Check refused', results['nofilm']['said'])
        self.assertFalse((self.root / 'out' / 'nofilm.json').exists())   # no view saved for a film that never started
        self.assertIn('Exit 3', results['bad']['said'])
        words = (self.root / 'out' / 'results.md').read_text()
        self.assertIn('[PASSED] Two-shot film', words)
        self.assertIn('[TO DO BY HAND] ears', words)
        self.assertTrue((self.root / 'out' / 'film.json').is_file())

    def test_a_second_run_carries_on_and_tries_only_the_failed_steps_again(self):
        self.go(Fake())
        again = Fake()
        self.go(again)
        self.assertEqual([call[1] for call in again.calls if call[1].endswith('/drama/plan')], ['/freevideo/agent/drama/plan'])   # only the failed film
        self.assertFalse(any('sound-studio' in call[1] for call in again.calls))

    def test_a_film_that_does_not_start_leaves_no_old_view_behind(self):
        (self.root / 'out').mkdir()
        (self.root / 'out' / 'nofilm.json').write_text('{"status": "finished"}')   # left by an earlier run in the same folder
        self.go(Fake())
        self.assertFalse((self.root / 'out' / 'nofilm.json').exists())

    def test_a_film_that_fails_says_why_and_the_stop_file_stops_between_steps(self):
        results = self.go(Fake(film_status='failed'))
        self.assertFalse(results['film']['passed'])
        self.assertIn('no good take', results['film']['said'])
        (self.root / 'out' / 'STOP').write_text('')
        self.assertEqual(self.go(Fake(), again=True), {})

    def test_a_bad_list_is_refused(self):
        for steps in ([], [{'id': 'a', 'type': 'dance'}], [{'id': 'a b', 'type': 'note', 'say': 'x'}], [{'id': 'a', 'type': 'film'}],
                      [{'id': 'a', 'type': 'note', 'say': 'x'}, {'id': 'a', 'type': 'note', 'say': 'y'}]):
            (self.root / 'bad.json').write_text(json.dumps({'steps': steps}))
            with self.assertRaises(ValueError):
                pc_queue.read_steps(self.root / 'bad.json')


class PageSession(unittest.TestCase):
    def test_film_calls_carry_the_page_key_and_ask_again_after_a_restart(self):
        seen = []
        class Opener:
            keys = iter(['k1', 'k2'])
            def open(self, request, timeout=None):
                import io, urllib.error
                seen.append((request.get_method(), request.full_url, request.get_header('X-freevideo-csrf')))
                if request.full_url.endswith('/agent/session'):
                    body = json.dumps({'csrf': next(Opener.keys)}).encode()
                elif request.get_header('X-freevideo-csrf') == 'k1':
                    raise urllib.error.HTTPError(request.full_url, 403, 'Forbidden', {}, io.BytesIO(b'{}'))
                else:
                    body = b'{"id": "d9"}'
                answer = io.BytesIO(body); answer.status = 200
                answer.__enter__ = lambda *a: answer; answer.__exit__ = lambda *a: None
                return answer
        status, value = pc_queue.Eclipse(opener=Opener()).agent('POST', '/freevideo/agent/drama/start', {'screenplay': {}})
        self.assertEqual((status, value), (200, {'id': 'd9'}))
        self.assertEqual([row[2] for row in seen], [None, 'k1', None, 'k2'])


if __name__ == '__main__':
    unittest.main()
