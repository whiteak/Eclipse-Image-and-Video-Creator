"""A joined film gets a larger master copy (when the script asks: master 1080p or 4k; off by default since 7 Dec 2026), after its end card:
python -m unittest freevideo_engine.agent.tests.test_film_master"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine.agent import drama
from freevideo_engine.agent.productions import Productions

PLAY = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
        'shots': [{'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}], 'master': '1080p'}  # no master unless asked (7 Dec 2026)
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
        record = dict(state=dict(screenplay=dict(PLAY, **play), revision=1, outputs=[dict(job='join1', library_id=LIBRARY)]),
                      mastered={}, master_from=1.)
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
        for good in ('1080p', '4k', '4k-quick', 'off'):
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

    def test_a_master_made_by_the_fallback_upscaler_says_so(self):
        films, notes = self.films(), []
        films._noted = lambda identity, event: notes.append(event['reason'])
        def upscale_file(video, out, *, long_side, interrupted=None):
            return dict(width=1920, height=1088, seconds=40., fallback_reason='model file missing')
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
        self.assertEqual(films.records['d1']['mastered']['join1']['fallback'], 'model file missing')
        self.assertIn('fallback upscaler', notes[-1])

    def test_a_branded_film_waits_for_its_end_card_and_masters_that_copy(self):
        films, calls = self.films(brand='my-brand'), []
        def upscale_file(video, out, *, long_side, interrupted=None):
            calls.append((Path(video), Path(out).name, long_side))
            return dict(width=3840, height=2160)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
            self.assertEqual(calls, [])
            films.records['d1']['branded'] = {'join1': dict(done=True, video='/out/finished/film-my-brand-speech.mp4')}
            films.records['d1']['state']['screenplay']['master'] = '4k'
            self.run_master(films)
        self.assertEqual(calls, [(Path('/out/finished/film-my-brand-speech.mp4'), 'film-my-brand-speech-4k.mp4', 3840)])

    def test_a_master_whose_detail_crawls_says_so(self):
        # 11 Dec 2026: film masters get the shimmer check single upscaled takes already had; advice only.
        films, notes = self.films(), []
        films._noted = lambda identity, event: notes.append(event['reason'])
        def upscale_file(video, out, *, long_side, interrupted=None):
            return dict(width=1920, height=1088)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file), \
                mock.patch('freevideo_engine.report_card.shimmer.added', return_value={1.0: .02, 3.5: .3, 4.0: .25}):
            self.run_master(films)
        saved = films.records['d1']['mastered']['join1']
        self.assertEqual(saved['shimmer'], dict(worst=.3, first=3.5))
        self.assertIn('crawls in the master from 3.5 s', notes[-1])

    def test_a_steady_master_has_no_shimmer_note(self):
        films, notes = self.films(), []
        films._noted = lambda identity, event: notes.append(event['reason'])
        def upscale_file(video, out, *, long_side, interrupted=None):
            return dict(width=1920, height=1088)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file), \
                mock.patch('freevideo_engine.report_card.shimmer.added', return_value={1.0: .02}):
            self.run_master(films)
        self.assertNotIn('shimmer', films.records['d1']['mastered']['join1'])
        self.assertNotIn('crawls', notes[-1])

    def test_a_quick_4k_master_uses_relayvsr(self):
        films, calls = self.films(master='4k-quick'), []
        def upscale_file(video, out, *, long_side, interrupted=None, upscaler=None):
            calls.append((Path(out).name, long_side, upscaler))
            return dict(width=3840, height=2160)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
        self.assertEqual(calls, [('2026-01-01-' + '0' * 32 + '-4k-quick.mp4', 3840, 'relayvsr')])

    def test_cuts_joined_before_master_copies_are_left_alone(self):
        films = self.films()
        del films.records['d1']['mastered'], films.records['d1']['master_from']
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file') as upscale_file:
            self.run_master(films)
            self.run_master(films)
            upscale_file.assert_not_called()
        self.assertEqual(films.records['d1']['mastered']['join1']['skipped'], 'joined before master copies')

    def test_films_an_earlier_start_touched_are_still_left_alone_but_made_masters_kept(self):
        films = self.films()
        films.records['d1']['state']['outputs'].append(dict(job='join2', library_id=LIBRARY))
        del films.records['d1']['master_from']
        films.records['d1']['mastered'] = {'join2': dict(done=True, video='/out/finished/x-1080p.mp4')}
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file') as upscale_file:
            self.run_master(films)
            self.run_master(films)
            upscale_file.assert_not_called()
        mastered = films.records['d1']['mastered']
        self.assertEqual(mastered['join1']['skipped'], 'joined before master copies')
        self.assertEqual(mastered['join2']['video'], '/out/finished/x-1080p.mp4')

    def test_only_the_latest_cut_gets_a_master(self):
        films, calls = self.films(), []
        films.records['d1']['state']['outputs'].append(dict(job='join2', library_id='2026-01-01/' + '1' * 32))
        def upscale_file(video, out, *, long_side, interrupted=None):
            calls.append(Path(out).name)
            return dict(width=1920, height=1080)
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file', upscale_file):
            self.run_master(films)
            self.run_master(films)
        self.assertEqual(calls, ['2026-01-01-' + '1' * 32 + '-1080p.mp4'])
        self.assertNotIn('join1', films.records['d1']['mastered'])

    def test_one_master_at_a_time_across_films(self):
        films = self.films()
        films._mastering.add(('d0', 'other'))
        with mock.patch('freevideo_engine.comfy_bridge.upscale_file') as upscale_file:
            self.run_master(films)
            upscale_file.assert_not_called()
        self.assertNotIn('join1', films.records['d1']['mastered'])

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


class Score(unittest.TestCase):
    def test_only_a_described_score_is_composed(self):
        from freevideo_engine.agent.productions import score_words
        self.assertIsNone(score_words(PLAY))
        self.assertIsNone(score_words(dict(PLAY, score='none')))
        self.assertIsNone(score_words(dict(PLAY, music='Slow piano.')))    # Autopilot's own field stays its own
        self.assertEqual(score_words(dict(PLAY, score='warm  jazz trio')), 'warm jazz trio, instrumental film score, no vocals')

    def test_a_scored_film_gets_its_score_under_the_end_card(self):
        films = Master('test_a_joined_film_gets_one_1080p_master')
        films.setUp()
        self.addCleanup(films.folder.cleanup)
        film = films.films(brand='my-brand', score='warm jazz trio')
        film._branding, film._scoring = set(), set()
        composed, finished = [], []

        def compose(jobs, row, service, out, frames, seed, quiet, phase, poll, **kwargs):
            composed.append((row['spec']['caption'], frames))
            Path(out).write_bytes(b'RIFF')

        def finish_take(output_root, input_root, identity, name, music=None):
            finished.append((name, Path(music).name if music else None))
            return dict(video='out/finished/x.mp4', card_start=5.)

        def wait():
            for thread in threading.enumerate():
                if thread.name in ('score-d1', 'brand-d1'):
                    thread.join(5)
        with mock.patch('freevideo_engine.agent.music._compose', compose), \
                mock.patch('freevideo_engine.agent.media.inspect', return_value=dict(seconds=30.)), \
                mock.patch('freevideo_engine.finish.finish_take', finish_take):
            film._brand('d1')
            wait()
            self.assertEqual(finished, [])          # the score first
            film._brand('d1')
            wait()
        self.assertEqual(composed, [('warm jazz trio, instrumental film score, no vocals', round(38 * 24))])
        self.assertEqual(finished, [('my-brand', '2026-01-01-' + '0' * 32 + '-score.wav')])
