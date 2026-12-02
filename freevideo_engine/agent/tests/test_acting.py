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


class Delivery(unittest.TestCase):
    PLAY = dict(characters=dict(ava=dict(name='Ava', look='a woman in a red coat')))

    def test_a_speaker_starts_at_once_with_a_steady_head(self):
        line = [dict(who='ava', line='Welcome.')]
        text = drama.prompt(self.PLAY, dict(action='Ava stands at the bar.', lines=line))
        self.assertIn('Ava begins speaking at once as the shot opens and faces the same way through the whole line', text)
        self.assertIn('natural blinks', text)
        waits = drama.prompt(self.PLAY, dict(action='Ava pauses, then says her line.', lines=line))
        self.assertNotIn('begins speaking at once', waits)
        self.assertNotIn('begins speaking at once', drama.prompt(self.PLAY, dict(action='Ava stands at the bar.')))

    def test_a_push_in_on_one_person_holds_their_gaze(self):
        shot = dict(action='Ava stands at the bar.', camera='The camera pushes in slowly toward her face.')
        self.assertIn('Ava holds a steady gaze on the camera for the whole shot', drama.prompt(self.PLAY, shot))
        away = dict(shot, action='Ava looks out at the city.')
        self.assertNotIn('steady gaze on the camera', drama.prompt(self.PLAY, away))
        self.assertNotIn('steady gaze on the camera', drama.prompt(self.PLAY, dict(shot, camera='A still camera.')))
        self.assertNotIn('shift', drama.NATURAL_FACES)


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
