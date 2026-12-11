"""Conversation coverage (spec 3, 11 Dec 2026): a single in a conversation looks toward where the other person stands."""
import copy
import unittest

from freevideo_engine.agent import drama, film_warnings

CHARS = {'scarlett': {'name': 'Scarlett'}, 'james': {'name': 'James'}}


def play(blocking=None, shots=None):
    p = dict(aspect='9:16', characters=copy.deepcopy(CHARS), shots=shots or [
        dict(id='two', seconds=6, scene='kitchen', framing='medium shot', action='Scarlett and James stand at the counter.'),
        dict(id='her', seconds=5, scene='kitchen', framing='close-up', action='Scarlett leans on the counter.',
             lines=[dict(who='scarlett', line='Are we too late?')]),
        dict(id='him', seconds=5, scene='kitchen', framing='close-up', action='James smiles.',
             lines=[dict(who='james', line='Never.')]),
    ])
    if blocking is not None:
        p['blocking'] = blocking
    return p


class Sides(unittest.TestCase):
    def test_from_blocking(self):
        self.assertEqual(drama.sides_of_scene(play({'kitchen': 'Scarlett stands left, James right'}), 'kitchen'),
                         {'scarlett': 'left', 'james': 'right'})

    def test_from_two_shot(self):
        p = play()
        p['shots'][0]['action'] = 'James on the right, Scarlett on the left, at the counter.'
        self.assertEqual(drama.sides_of_scene(p, 'kitchen'), {'scarlett': 'left', 'james': 'right'})

    def test_nothing_said(self):
        self.assertEqual(drama.sides_of_scene(play(), 'kitchen'), {})


class SingleEyeLine(unittest.TestCase):
    def setUp(self):
        self.p = play({'kitchen': 'Scarlett stands left, James right'})

    def test_singles_look_at_each_other(self):
        her = drama.prompt(self.p, self.p['shots'][1])
        him = drama.prompt(self.p, self.p['shots'][2])
        self.assertIn('off screen to the right', her)
        self.assertIn('screen right', her)
        self.assertIn('off screen to the left', him)
        self.assertEqual(drama.partner(self.p, 1), 'james')

    def test_no_sides_no_line(self):
        p = play()
        self.assertNotIn('off screen to the', drama.prompt(p, p['shots'][1]))

    def test_shot_directs_its_own_eyes(self):
        self.p['shots'][1]['action'] = 'Scarlett glances down at the letter.'
        self.assertNotIn('off screen to the', drama.prompt(self.p, self.p['shots'][1]))

    def test_push_in_single_with_partner(self):
        self.p['shots'][1]['camera'] = 'slow push-in'
        out = drama.prompt(self.p, self.p['shots'][1])
        self.assertIn('off screen to the right', out)
        self.assertNotIn('steady gaze on the camera', out)

    def test_push_in_without_partner_unchanged(self):
        p = play({'kitchen': 'Scarlett stands left, James right'}, shots=[
            dict(id='solo', seconds=5, scene='kitchen', framing='close-up', action='Scarlett speaks to us.', camera='slow push-in',
                 lines=[dict(who='scarlett', line='Welcome.')])])
        out = drama.prompt(p, p['shots'][0])
        self.assertIn('steady gaze on the camera', out)
        self.assertNotIn('off screen', out)

    def test_names_only(self):
        her = drama.prompt(self.p, self.p['shots'][1])
        line = her[her.index('Scarlett talks with James'):]
        line = line[:line.index('open space on the right.')]
        for word in (' he ', ' she ', ' his ', ' her '):
            self.assertNotIn(word, ' %s ' % line.lower())

    def test_same_as_before_when_no_scene(self):
        p = play({'kitchen': 'Scarlett stands left, James right'})
        for shot in p['shots']:
            del shot['scene']
        self.assertIsNone(drama.single_eye_line(p, p['shots'][1]))


class Warnings(unittest.TestCase):
    def test_missing_sides(self):
        found = film_warnings.warnings(play(), {})
        self.assertTrue(any('"kitchen" scene' in w for w in found))

    def test_sides_given(self):
        found = film_warnings.warnings(play({'kitchen': 'Scarlett stands left, James right'}), {})
        self.assertFalse(any('"kitchen" scene' in w for w in found))

    def test_scene_name_with_space_checks(self):
        drama.check(play({'front door': 'Scarlett left, James right'}, shots=[dict(id='a', seconds=5, scene='front door', action='Scarlett waits.')]))


if __name__ == '__main__':
    unittest.main()
