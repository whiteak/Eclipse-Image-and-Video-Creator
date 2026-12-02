"""Faults the stress film "The Late Table" found (2 Dec 2026): python -m unittest freevideo_engine.agent.tests.test_stress_film"""
import unittest

from freevideo_engine.agent import drama
from freevideo_engine.report_card import VOICE_SOUND, face_summary


class SceneMusic(unittest.TestCase):
    def test_a_piano_in_the_room_is_music_in_the_scene(self):
        shot = dict(id='piano', action='The empty restaurant.', sound='A slow, quiet piano tune played in the room.')
        self.assertTrue(drama.music_in_scene(shot))
        self.assertFalse(drama.no_music(shot))

    def test_a_shot_with_no_music_words_has_none(self):
        shot = dict(id='pour', action='Wine is poured into a glass.', sound='Rain on the windows.')
        self.assertFalse(drama.music_in_scene(shot))
        self.assertTrue(drama.no_music(shot))


class Laughter(unittest.TestCase):
    def test_laughs_and_sighs_are_not_words(self):
        for word in ('ha', 'hahaha', 'ha-ha', 'heh', 'hmm', 'mm', 'oh', 'ah'):
            self.assertTrue(VOICE_SOUND.fullmatch(word), word)

    def test_words_are_words(self):
        for word in ('yo', 'you', 'should', 'i', 'he', 'a', 'hello', 'hot'):
            self.assertFalse(VOICE_SOUND.fullmatch(word), word)


class Rounding(unittest.TestCase):
    def test_a_face_that_shows_as_the_bar_passes(self):
        card = dict(name='Scarlett', bar=.72)
        track = [dict(score=.716, size=200, t=i) for i in range(5)]
        self.assertTrue(face_summary(card, track)['passed'])
        self.assertFalse(face_summary(card, [dict(score=.714, size=200, t=i) for i in range(5)])['passed'])


if __name__ == '__main__':
    unittest.main()
