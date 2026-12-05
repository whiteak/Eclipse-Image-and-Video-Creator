"""A joined film gets a larger master copy (1080p unless the script says otherwise), after its end card:
python -m unittest freevideo_engine.agent.tests.test_film_master"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine.agent import drama
from freevideo_engine.agent.productions import Productions

PLAY = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
        'shots': [{'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}]}
LIBRARY = '2026-01-01/' + '0' * 32


class Master(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def films(self, **play):
        films = Productions.__new__(Productions)
        films._mastering, films.changed, films.note = set(), threading.RLock(), None
        films._closed = threading.Event()
        films.jobs = mock.Mock(cpu=threading.RLock())
        films.jobs.runner_busy.return_value = False
        for name in ('queue_busy', 'image_busy', 'vlm_busy'):
            getattr(films.jobs.port, name).return_value = False
        films.jobs.port.output_root = self.folder.name
        record = dict(state=dict(screenplay=dict(PLAY, **play), revision=1, outputs=[dict(job='join1', library_id=LIBRARY)]))
        films.records = {'d1': record}
        films._record = lambda identity: films.records[identity]
        films._save = lambda draft: films.records.__setitem__('d1', draft)
        films._bump = lambda draft: draft['state'].__setitem__('revision', draft['state']['revision'] + 1)
        films._noted = lambda identity, event: None
        return films

    def run_master(self, films):
        films._master('d1')
        for thread in threading.enumerate():
            if thread.name == 'master-d1':
                thread.join(5)

    def test_the_script_may_ask_for_4k_or_none(self):
        for good in ('1080p', '4k', 'off'):
            drama.check(dict(PLAY, master=good))
        with self.assertRaises(drama.Screenplay):
            drama.check(dict(PLAY, master='8k'))

    def test_a_joined_film_gets_one_1080p_master(self):
        films, calls = self.films(), []
        def upscale_file(video, out, *, long_side, interrupted=None):
            calls.append((Path(video).name, Path(out).name, long_side))
            return dict(width=1920, height=1088, seconds=40.)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
            self.run_master(films)     # done once: not again
        self.assertEqual(calls, [('video.mp4', '2026-01-01-' + '0' * 32 + '-1080p.mp4', 1920)])
        saved = films.records['d1']['mastered']['join1']
        self.assertEqual((saved['size'], Path(saved['video']).parent.name), ('1920x1088', 'finished'))

    def test_a_branded_film_waits_for_its_end_card_and_masters_that_copy(self):
        films, calls = self.films(brand='my-brand'), []
        def upscale_file(video, out, *, long_side, interrupted=None):
            calls.append((str(video), Path(out).name, long_side))
            return dict(width=3840, height=2160)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
            self.assertEqual(calls, [])
            films.records['d1']['branded'] = {'join1': dict(done=True, video='/out/finished/film-my-brand-speech.mp4')}
            films.records['d1']['state']['screenplay']['master'] = '4k'
            self.run_master(films)
        self.assertEqual(calls, [('/out/finished/film-my-brand-speech.mp4', 'film-my-brand-speech-4k.mp4', 3840)])

    def test_off_does_nothing_and_a_failure_keeps_the_film(self):
        films = self.films(master='off')
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file') as upscale_file:
            self.run_master(films)
            upscale_file.assert_not_called()
        films = self.films()
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', side_effect=ValueError('Upscaling needs a graphics card')):
            self.run_master(films)
        saved = films.records['d1']['mastered']['join1']
        self.assertIsNone(saved['video'])
        self.assertIn('graphics card', saved['error'])


if __name__ == '__main__':
    unittest.main()
