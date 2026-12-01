"""A film that names a brand preset is finished with it once joined: python -m unittest freevideo_engine.agent.tests.test_film_brand"""
import threading
import unittest
from unittest import mock

from freevideo_engine.agent import drama, production
from freevideo_engine.agent.productions import Productions

PLAY = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
        'shots': [{'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}]}


class Brand(unittest.TestCase):
    def test_the_script_keeps_a_brand_name_and_refuses_a_path(self):
        made = production.plan(dict(screenplay=dict(PLAY, brand='my-brand'), director='builtin'))
        self.assertEqual(made['request']['screenplay']['brand'], 'my-brand')
        for bad in ('../x', 'a/b', '', 5):
            with self.assertRaises(drama.Screenplay):
                drama.check(dict(PLAY, brand=bad))

    def films(self, brand):
        films = Productions.__new__(Productions)
        films._branding, films.changed, films.note = set(), threading.RLock(), None
        films.jobs = mock.Mock(cpu=threading.RLock())
        films.jobs.port.output_root, films.jobs.port.input_root = 'out', 'in'
        record = dict(state=dict(screenplay=dict(PLAY, **({'brand': brand} if brand else {})), revision=1,
                                 outputs=[dict(job='join1', library_id='2026-01-01/' + '0' * 32)]))
        films.records = {'d1': record}
        films._record = lambda identity: films.records[identity]
        films._save = lambda draft: films.records.__setitem__('d1', draft)
        films._bump = lambda draft: draft['state'].__setitem__('revision', draft['state']['revision'] + 1)
        return films

    def run_brand(self, films):
        films._brand('d1')
        for thread in threading.enumerate():
            if thread.name == 'brand-d1':
                thread.join(5)

    def test_a_joined_film_is_finished_once(self):
        films, calls = self.films('my-brand'), []
        def finish_take(output_root, input_root, identity, name):
            calls.append((identity, name))
            return dict(video='out/finished/x.mp4', card_start=5.2)
        with mock.patch('freevideo_engine.finish.finish_take', finish_take):
            self.run_brand(films)
            self.run_brand(films)       # already done: not finished twice
        self.assertEqual(calls, [('2026-01-01/' + '0' * 32, 'my-brand')])
        self.assertEqual(films.records['d1']['branded']['join1'], dict(done=True, video='out/finished/x.mp4', card_start=5.2))

    def test_a_failed_finish_is_recorded_and_no_brand_does_nothing(self):
        films = self.films('my-brand')
        def broken(*args):
            raise ValueError('Unknown brand preset: my-brand')
        with mock.patch('freevideo_engine.finish.finish_take', broken):
            self.run_brand(films)
        self.assertIsNone(films.records['d1']['branded']['join1']['video'])
        self.assertIn('Unknown brand', films.records['d1']['branded']['join1']['error'])
        plain = self.films(None)
        with mock.patch('freevideo_engine.finish.finish_take') as finish_take:
            self.run_brand(plain)
            finish_take.assert_not_called()
        self.assertNotIn('branded', plain.records['d1'])


if __name__ == '__main__':
    unittest.main()
