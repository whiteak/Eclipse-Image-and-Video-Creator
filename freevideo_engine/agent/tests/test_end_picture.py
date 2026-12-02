"""A shot's end picture reaches its film takes: python -m unittest freevideo_engine.agent.tests.test_end_picture"""
import unittest

from freevideo_engine.agent import production

FIRST, LAST = {'file': 'freevideo/storyboard/a-start.png'}, {'file': 'freevideo/storyboard/a-end.png'}


def film(shot):
    play = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
            'shots': [dict({'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}, **shot)]}
    state = production.new('film-1', dict(screenplay=play, director='builtin'), now='2026-12-02T00:00:00Z')
    return [take['spec'].get('media') for take in state['shots'][0]['takes'] + state['shots'][0]['pending']]


class EndPicture(unittest.TestCase):
    def test_first_and_last_both_reach_the_take(self):
        media = film(dict(first=FIRST, last=LAST))
        self.assertTrue(media)
        for row in media:
            self.assertEqual(row['first'], FIRST)
            self.assertEqual(row['last'], LAST)

    def test_a_shot_without_an_end_picture_has_none(self):
        for row in film(dict(first=FIRST)):
            self.assertNotIn('last', row)


if __name__ == '__main__':
    unittest.main()
