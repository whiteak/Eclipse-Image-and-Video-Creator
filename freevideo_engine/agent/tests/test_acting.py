"""Shots with people ask for quiet, living faces, unless the shot's own words ask for a big feeling."""
import unittest

from freevideo_engine.agent import drama


class Acting(unittest.TestCase):
    def test_natural_faces_line(self):
        play = dict(characters=dict(ava=dict(name='Ava', look='a woman in a red coat')))
        calm = drama.prompt(play, dict(action='Ava stands at the bar and looks out at the city.'))
        self.assertIn(drama.NATURAL_FACES, calm)
        self.assertNotIn('smile', drama.NATURAL_FACES)   # the model draws what is named
        self.assertNotIn(drama.NATURAL_FACES, drama.prompt(play, dict(action='Ava throws her head back and laughs.')))
        self.assertNotIn(drama.NATURAL_FACES, drama.prompt(play, dict(action='Rain falls on an empty street.')))


class OffScreen(unittest.TestCase):
    def test_a_person_named_as_off_screen_is_not_in_the_shot(self):
        play = dict(characters=dict(ava=dict(name='Ava'), ben=dict(name='Ben')))
        shot = dict(action='Ava stands facing Ben, who is off screen just past the camera. She smiles.')
        self.assertEqual(drama.cast(play, shot), ['ava'])
        self.assertEqual(drama.cast(play, dict(action='Ava stands facing Ben. The door is off screen.')), ['ava', 'ben'])
        self.assertEqual(drama.cast(play, dict(action='Ava listens to Ben, off-camera.',
                                               lines=[dict(who='ben', line='Hello.')])), ['ben', 'ava'])   # a speaker stays
        self.assertTrue(drama.no_music(dict(action='An empty room.', sound='The hum of the building.')))
        self.assertFalse(drama.no_music(dict(action='She is humming softly.')))


if __name__ == '__main__':
    unittest.main()
