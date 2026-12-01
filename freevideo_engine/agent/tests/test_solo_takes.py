import unittest

from freevideo_engine.agent.production import SOLO_TAKES, plan

PLAY = {'title': 'Test', 'aspect': '9:16', 'quality': 'light',
        'characters': {'ava': {'name': 'Ava', 'look': 'a woman', 'card': 'c111111111111'},
                       'ben': {'name': 'Ben', 'look': 'a man', 'card': 'c222222222222'}},
        'shots': [{'id': 'one', 'seconds': 5, 'action': 'Ava smiles at the camera.'},
                  {'id': 'two', 'seconds': 5, 'action': 'Ava and Ben smile at the camera.'},
                  {'id': 'more', 'seconds': 5, 'continue': True, 'action': 'Ava keeps smiling.'}]}


class SoloTakes(unittest.TestCase):
    def test_one_carded_person_alone_gets_more_takes(self):
        shots = plan(dict(screenplay=PLAY, director='builtin'))['request']['screenplay']['shots']
        self.assertEqual([s.get('takes') for s in shots], [SOLO_TAKES, None, None])

    def test_a_given_count_or_the_agent_director_is_left_alone(self):
        for request in (dict(screenplay=PLAY, director='builtin', takes_per_shot=2), dict(screenplay=PLAY, director='agent')):
            self.assertNotIn('takes', plan(request)['request']['screenplay']['shots'][0])


if __name__ == '__main__':
    unittest.main()
