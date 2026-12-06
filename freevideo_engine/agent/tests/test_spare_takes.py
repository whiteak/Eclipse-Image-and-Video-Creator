"""A finished film's unused takes are deleted SPARE_DAYS after it was finished:
python -m unittest freevideo_engine.agent.tests.test_spare_takes"""
import threading
import unittest
from unittest import mock

from freevideo_engine.agent import productions
from freevideo_engine.agent.productions import Productions, spare_days


def take(job, number):
    return dict(job=job, take=number, library_id='2026-01-01/' + job, state='succeeded', stale=False)


class Spares(unittest.TestCase):
    def films(self):
        films = Productions.__new__(Productions)
        films._mastering, films._branding, films._clearing = set(), set(), set()
        films.changed = threading.RLock()
        films.jobs = mock.Mock()
        films.jobs.port.output_root = '/out'
        shots = [dict(id='a', chosen=2, takes=[take('a1', 1), take('a2', 2), take('a3', 3)]),
                 dict(id='b', chosen=1, takes=[take('b1', 1), take('b2', 2), take('b3', 3)])]
        state = dict(status='finished', revision=1, screenplay=dict(master='1080p'), shots=shots,
                     outputs=[dict(job='join1', library_id='2026-01-01/join1')],
                     joins=[dict(ref='join1', takes=['a2', 'b1'], pieces={'b': [dict(job='b3', start=0, end=2)]})])
        films.records = {'d1': dict(state=state, mastered={'join1': dict(done=True)})}
        films._record = lambda identity: films.records[identity]
        films._save = lambda draft: films.records.__setitem__('d1', draft)
        films._bump = lambda draft: None
        films.notes = []
        films._noted = lambda identity, event: films.notes.append(event)
        return films

    def run_clear(self, films):
        films._clear_spares('d1')
        for thread in threading.enumerate():
            if thread.name == 'clear-d1':
                thread.join(5)

    def test_days_setting(self):
        self.assertEqual(spare_days({}), 7)
        self.assertIsNone(spare_days({'FREEVIDEO_SPARE_DAYS': 'off'}))
        self.assertEqual(spare_days({'FREEVIDEO_SPARE_DAYS': '2'}), 2)

    def test_unused_takes_go_after_the_wait_and_used_ones_stay(self):
        films, gone = self.films(), []
        def delete_video(root, library):
            gone.append(library.split('/')[-1])
            return dict(freed_bytes=10_000_000)
        clock = [1000.]
        with mock.patch('freevideo_engine.comfy_library.delete_video', delete_video), \
                mock.patch.object(productions.time, 'time', lambda: clock[0]):
            self.run_clear(films)            # first sight: the wait starts
            self.run_clear(films)
            self.assertEqual(gone, [])
            clock[0] += 7 * 86400
            self.run_clear(films)
            self.run_clear(films)            # once only
        self.assertEqual(sorted(gone), ['a1', 'a3', 'b2'])   # a2 and b1 chosen/joined, b3 used in pieces
        self.assertEqual(set(films.records['d1']['spares_cleared']), {'a1', 'a3', 'b2'})
        self.assertIn('Cleared 3 spare takes', films.notes[-1]['reason'])

    def test_nothing_goes_while_the_film_is_not_finished_or_after_a_new_join(self):
        films = self.films()
        films.records['d1']['state']['status'] = 'needs_choice'
        with mock.patch('freevideo_engine.comfy_library.delete_video') as delete_video:
            self.run_clear(films)
            films.records['d1']['state']['status'] = 'finished'
            del films.records['d1']['mastered']['join1']    # master still to come
            self.run_clear(films)
            delete_video.assert_not_called()
        self.assertNotIn('spares_since', films.records['d1'])
        films.records['d1']['mastered']['join1'] = dict(done=True)
        films.records['d1']['spares_since'] = dict(join='join0', at=0.)   # an older join: the wait starts again
        with mock.patch('freevideo_engine.comfy_library.delete_video') as delete_video:
            self.run_clear(films)
            delete_video.assert_not_called()
        self.assertEqual(films.records['d1']['spares_since']['join'], 'join1')

    def test_a_refused_take_is_tried_once_and_stays_listed(self):
        films = self.films()
        films.records['d1']['spares_since'] = dict(join='join1', at=0.)
        from freevideo_engine.comfy_library import DeleteRefused
        with mock.patch('freevideo_engine.comfy_library.delete_video', side_effect=DeleteRefused('editor-in-use')) as d:
            self.run_clear(films)
            self.run_clear(films)
        self.assertEqual(d.call_count, 3)
        self.assertEqual(films.records['d1']['spares_kept']['a1'], 'editor-in-use')
        self.assertFalse(films.records['d1'].get('spares_cleared'))


if __name__ == '__main__':
    unittest.main()
