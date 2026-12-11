"""A film that asks for its sound finished (spec 9, 11 Dec 2026): the editor's sound finish then an export, once, and
the end card and master start from the mixed copy."""
import threading
import unittest
from unittest import mock

from freevideo_engine.agent import drama
from freevideo_engine.agent.productions import Productions

PLAY = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
        'shots': [{'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}]}
MIXED = '2026-01-02/' + '1' * 32


def films(**play):
    made = Productions.__new__(Productions)
    made._branding, made._scoring, made._mastering = set(), set(), set()
    made.changed, made.note = threading.RLock(), None
    made.jobs = mock.Mock(cpu=threading.RLock())
    made.jobs.port.output_root, made.jobs.port.input_root = 'out', 'in'
    made.jobs.projects.get.return_value = {'project': {'revision': 7}}
    made.jobs.projects.finish_sound.return_value = {'job': {'id': 'j-sound'}}
    made.jobs.projects.export.return_value = {'job': {'id': 'j-export'}}
    rows = {'j-sound': dict(status='running'), 'j-export': dict(status='queued')}
    made.jobs.get.side_effect = lambda identity: rows[identity]
    record = dict(state=dict(screenplay=dict(PLAY, **play), revision=1,
                             outputs=[dict(job='join1', library_id='2026-01-01/' + '0' * 32)]),
                  projects={'join1': dict(id='e-' + 'a' * 32, done=True)})
    made.records = {'d1': record}
    made._record = lambda identity: made.records[identity]
    made._save = lambda draft: made.records.__setitem__('d1', draft)
    made._bump = lambda draft: draft['state'].__setitem__('revision', draft['state']['revision'] + 1)
    return made, rows


class FilmSound(unittest.TestCase):
    def test_off_does_nothing(self):
        made, _ = films()
        made._sound('d1')
        made.jobs.projects.finish_sound.assert_not_called()
        self.assertEqual(made._mixed(made.records['d1'], 'join1'), (False, None))

    def test_sound_then_export_once(self):
        made, rows = films(finish_sound=True, score='soft piano')
        made._sound('d1')
        value = made.jobs.projects.finish_sound.call_args[0][1]
        self.assertEqual(value['revision'], 7)
        self.assertIn('soft piano', value['music']['caption'])
        made._sound('d1')                         # still running: nothing new
        self.assertEqual(made.jobs.projects.finish_sound.call_count, 1)
        self.assertEqual(made._mixed(made.records['d1'], 'join1'), (True, None))
        rows['j-sound'] = dict(status='succeeded')
        made._sound('d1')
        made.jobs.projects.export.assert_called_once()
        rows['j-export'] = dict(status='succeeded', result=dict(library_id=MIXED))
        made._sound('d1')
        self.assertEqual(made.records['d1']['sounded']['join1'], dict(done=True, library_id=MIXED))
        made._sound('d1')                         # done: never again, also after a reload of the record
        self.assertEqual(made.jobs.projects.finish_sound.call_count, 1)
        self.assertEqual(made._mixed(made.records['d1'], 'join1'), (False, MIXED))

    def test_brand_gets_no_score_and_waits_then_uses_mixed(self):
        made, rows = films(finish_sound=True, score='soft piano', brand='my-brand')
        made._sound('d1')
        self.assertNotIn('music', made.jobs.projects.finish_sound.call_args[0][1])
        with mock.patch('threading.Thread') as thread:
            made.records['d1']['scored'] = {'join1': dict(done=True, audio=None)}
            made._brand('d1')
            thread.assert_not_called()             # waits for the mixed copy
            made.records['d1']['sounded'] = {'join1': dict(done=True, library_id=MIXED)}
            made._brand('d1')
            self.assertEqual(thread.call_args.kwargs['args'][2], MIXED)

    def test_failed_finish_lets_the_film_go_on(self):
        made, rows = films(finish_sound=True)
        made._sound('d1')
        rows['j-sound'] = dict(status='failed')
        with mock.patch('threading.Thread'):
            made._sound('d1')
        step = made.records['d1']['sounded']['join1']
        self.assertTrue(step['done'])
        self.assertIsNone(step['library_id'])
        self.assertEqual(made._mixed(made.records['d1'], 'join1'), (False, None))

    def test_check(self):
        drama.check(dict(PLAY, finish_sound=True))
        with self.assertRaises(drama.Screenplay):
            drama.check(dict(PLAY, finish_sound='yes'))


if __name__ == '__main__':
    unittest.main()
