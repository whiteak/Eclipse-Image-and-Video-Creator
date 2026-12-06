"""A film's shots that asked for no music lose the score a video model added anyway, before the film is joined."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine.agent import drama, sound
from freevideo_engine.report_card.tests.test_join_sound import clip, rms_db, sound_of
from freevideo_engine.stems.separate import SAMPLE_RATE, write_wav


class Service:
    """Stands in for the separation worker: writes the three parts it was built with."""
    class Preempted(Exception):
        pass

    class StemsError(Exception):
        code = reason = 'stems_failed'

    def __init__(self, music, fail=False, bare=False):
        self.music, self.fail, self.bare, self.calls = music, fail, bare, 0

    def separate(self, source, out, *, server=None, cancelled=None, phase=None):
        self.calls += 1
        if self.fail:
            raise self.StemsError()
        t = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
        tone = (.2 * np.sin(2 * np.pi * 440 * t) + .1 * np.sin(2 * np.pi * 660 * t)) if self.music else np.zeros_like(t)
        noise = np.zeros_like(t) if self.bare else np.random.default_rng(1).normal(0, .02, t.size)
        write_wav(Path(out) / 'music.wav', np.stack([tone, tone]))
        write_wav(Path(out) / 'dialogue.wav', np.zeros((2, t.size)))
        write_wav(Path(out) / 'ambience.wav', np.stack([noise, noise]))
        return dict(seconds=2., elapsed=.1)


class Jobs:
    port = None


class Take(unittest.TestCase):
    def test_a_made_up_score_is_taken_out_and_the_take_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            before = take.read_bytes()
            service = Service(music=True)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=service, supported=True)
            self.assertEqual(used, take.with_suffix('.unscored.mp4'))
            self.assertTrue(finding['removed'])
            self.assertEqual(take.read_bytes(), before)
            self.assertLess(rms_db(sound_of(used)[:, 24000:72000]), rms_db(sound_of(take)[:, 24000:72000]) - 12)
            # A second join reads the finding and does not separate again.
            again, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=service, supported=True)
            self.assertEqual((again, service.calls, finding.get('again')), (used, 1, True))

    def test_a_take_that_was_all_music_gets_room_tone_instead_of_silence(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=Service(music=True, bare=True), supported=True)
            self.assertEqual(finding.get('room_tone'), 'made')
            level = rms_db(sound_of(used)[:, 24000:72000])
            self.assertGreater(level, -66)
            self.assertLess(level, -54)

    def test_background_without_music_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=Service(music=False), supported=True)
            self.assertEqual(used, take)
            self.assertFalse(finding['removed'])
            self.assertFalse(take.with_suffix('.unscored.mp4').exists())
            self.assertFalse(json.loads(take.with_suffix('.music.json').read_text())['removed'])

    def test_no_separation_here_or_a_failure_joins_the_take_as_it_is(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            service = Service(music=True)
            self.assertEqual(sound.clip_without_music(Jobs(), {}, take, way='separate', service=service, supported=False),
                             (take, dict(removed=False, skipped='stems_unavailable')))
            self.assertEqual(service.calls, 0)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=Service(music=True, fail=True), supported=True)
            self.assertEqual((used, finding['removed']), (take, False))
            self.assertIn('skipped', finding)


class Rebuild(unittest.TestCase):
    """The default way: no separation model (its weights are non-commercial), so nothing in a sold film depends on it."""
    def test_it_is_the_default_and_the_separator_needs_asking_for(self):
        from unittest import mock
        with mock.patch.dict('os.environ', {'FREEVIDEO_STRAY_MUSIC': ''}):
            self.assertEqual(sound.stray_music_way(), 'rebuild')
        with mock.patch.dict('os.environ', {'FREEVIDEO_STRAY_MUSIC': 'Separate'}):
            self.assertEqual(sound.stray_music_way(), 'separate')

    def test_a_shot_without_lines_that_is_all_score_gets_room_tone(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            service = Service(music=True)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='rebuild', service=service)
            self.assertEqual((used, finding['removed'], finding['way'], service.calls), (take.with_suffix('.unscored.mp4'), True, 'rebuild', 0))
            level = rms_db(sound_of(used)[:, 24000:72000])
            self.assertGreater(level, -66)
            self.assertLess(level, -54)
            again, finding = sound.clip_without_music(Jobs(), {}, take, way='rebuild')
            self.assertEqual((again, finding.get('again')), (used, True))
            # Asking for the separator later checks the take again rather than reusing this finding.
            other, finding = sound.clip_without_music(Jobs(), {}, take, way='separate', service=Service(music=False), supported=True)
            self.assertEqual((other, finding['way']), (take, 'separate'))

    def test_speaking_shots_keep_their_sound(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            used, finding = sound.clip_without_music(Jobs(), {}, take, way='rebuild', speaking=True)
            self.assertEqual((used, finding['removed'], finding['kept']), (take, False, 'speaking'))

    def test_sound_that_is_not_a_score_is_left_alone(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            with mock.patch.object(sound, 'score_like', return_value=(False, {})):
                used, finding = sound.clip_without_music(Jobs(), {}, take, way='rebuild')
            self.assertEqual((used, finding['removed']), (take, False))
            self.assertFalse(take.with_suffix('.unscored.mp4').exists())

    def test_under_the_films_own_score_a_no_line_shot_gets_room_tone_without_asking(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / 'video.mp4'
            clip(take, .3)
            with mock.patch.object(sound, 'score_like', return_value=(False, {})):
                sound.clip_without_music(Jobs(), {}, take, way='rebuild')       # missed once, as in the 7 Sins arrival
                used, finding = sound.clip_without_music(Jobs(), {}, take, way='rebuild', certain=True)
            self.assertEqual((used, finding['removed']), (take.with_suffix('.unscored.mp4'), True))


class Shots(unittest.TestCase):
    def test_which_shots_are_meant_to_have_no_music(self):
        self.assertTrue(drama.no_music(dict(action='She walks down the wet street.', sound='Rain, footsteps.')))
        self.assertFalse(drama.no_music(dict(action='She walks.', music='Slow piano.')))            # asked for
        self.assertFalse(drama.no_music(dict(action='A band plays in the corner of the bar.')))     # music in the scene
        self.assertFalse(drama.no_music(dict(action='He drives.', sound='The car radio plays quietly.')))
        self.assertFalse(drama.no_music(dict(cuts=[dict(action='She sings to herself.')])))
        self.assertTrue(drama.no_music(dict(cuts=[dict(action='He counts the money.', sound='Paper rustling.')])))


if __name__ == '__main__':
    unittest.main()
