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


if __name__ == '__main__':
    unittest.main()
