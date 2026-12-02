"""A film take's voice is moved onto the lips by itself only when switched on and sure."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import report_card


def flag(ms, match):
    return dict(check='lip_sync', t=0, frames=round(ms / 42), ms=ms, match=match, text='Lip sync off.')


class FilmSync(unittest.TestCase):
    def run_take(self, before, after=None, match=None, env=None):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / 'video.mp4').write_bytes(b'moved')
            (folder / 'video.unsynced.mp4').write_bytes(b'made')
            moved = dict(flags=[after] if after else [], voice_shift_ms=-before['flags'][0]['ms'] if before.get('flags') else 0)
            with mock.patch.dict(os.environ, env or {}, clear=False), \
                    mock.patch.object(report_card, 'saved', return_value=before), \
                    mock.patch.object(report_card, 'take_folder', return_value=folder), \
                    mock.patch.object(report_card, 'build', return_value={}), \
                    mock.patch.object(report_card, 'line_up_voice', return_value=moved) as line_up:
                os.environ.pop('FREEVIDEO_FILM_SYNC_MATCH', None) if env is None else None
                done = report_card.sync_film_take(root, root, 'take', match)
            return done, line_up.call_count, (folder / 'video.mp4').read_bytes()

    def test_off_by_default(self):
        self.assertEqual(self.run_take(dict(flags=[flag(120, .9)]))[:2], (False, 0))

    def test_the_setting_no_longer_switches_it_on(self):
        # A take measured 250 ms out was right by eye (2 Dec 2026): the measurement moves no voice by itself.
        self.assertEqual(self.run_take(dict(flags=[flag(120, .9)]), env=dict(FREEVIDEO_FILM_SYNC_MATCH='0.4'))[:2], (False, 0))

    def test_a_lip_sync_reading_is_advice_only(self):
        report = dict(faces=[], flags=[flag(250, .5)], notes=[])
        self.assertEqual(report_card.take_qa_part(report), ([], []))
        self.assertEqual(report_card.score(dict(report, passed=True))[3], 0)

    def test_an_unsure_measurement_moves_nothing(self):
        self.assertEqual(self.run_take(dict(flags=[flag(120, .3)]), match=.4)[:2], (False, 0))

    def test_far_off_is_a_fault_not_a_delay(self):
        self.assertEqual(self.run_take(dict(flags=[flag(600, .9)]), match=.4)[:2], (False, 0))

    def test_only_once_a_take(self):
        self.assertEqual(self.run_take(dict(flags=[flag(120, .9)], voice_shift_ms=-80), match=.4)[:2], (False, 0))

    def test_a_move_that_does_not_help_is_undone(self):
        done, calls, video = self.run_take(dict(flags=[flag(120, .9)]), after=flag(160, .9), match=.4)
        self.assertEqual((done, calls, video), (False, 1, b'made'))

    def test_a_move_that_helps_is_kept(self):
        done, calls, video = self.run_take(dict(flags=[flag(120, .9)]), after=flag(40, .9), match=.4)
        self.assertEqual((done, calls, video), (True, 1, b'moved'))


if __name__ == '__main__':
    unittest.main()
