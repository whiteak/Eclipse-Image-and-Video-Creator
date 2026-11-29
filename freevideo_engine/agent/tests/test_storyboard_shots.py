import unittest

from freevideo_engine.agent import drama

CARDS = {'c1e0f8e94cd37': dict(id='c1e0f8e94cd37', revision=1, name='Ada', description='Ada.', images=[dict(label='face', media=dict(file='a/face.png'))]),
         'cd141dc592b95': dict(id='cd141dc592b95', revision=1, name='Ben', description='Ben.', images=[dict(label='face', media=dict(file='b/face.png'))])}
PLAY = {'aspect': '9:16', 'characters': {'a': {'name': 'Ada', 'card': 'c1e0f8e94cd37'}, 'b': {'name': 'Ben', 'card': 'cd141dc592b95'}},
        'shots': [{'id': 'door', 'seconds': 6, 'action': 'Ada waits; Ben opens the door.', 'first': {'file': 's/start.png'}, 'last': {'file': 's/end.png'}},
                  {'id': 'solo', 'seconds': 6, 'action': 'A quiet street.', 'first': {'file': 's/street.png'}}]}


class StoryboardShots(unittest.TestCase):
    def test_two_people_keep_their_pictures_after_the_first_frame(self):
        drama.check(PLAY)
        refs = drama.cast_references(PLAY, PLAY['shots'][0], CARDS)
        self.assertEqual([r['file'] for r in refs['references']], ['s/start.png', 'a/face.png', 'b/face.png'])
        self.assertIn('<Picture 1> is the first frame', refs['prefix'])
        self.assertIn('Ada', refs['prefix'])

    def test_last_frame_reaches_the_job_and_continue_refuses_it(self):
        job = drama.shot_job(PLAY, PLAY['shots'][0], 1, 'r1')
        self.assertEqual(job['media'], {'first': {'file': 's/start.png'}, 'last': {'file': 's/end.png'}})
        bad = {**PLAY, 'shots': [PLAY['shots'][1], {'id': 'next', 'seconds': 6, 'action': 'x', 'continue': True, 'last': {'file': 's/e.png'}}]}
        with self.assertRaises(drama.Screenplay):
            drama.check(bad)


class StoryboardFields(unittest.TestCase):
    def test_the_film_request_accepts_a_last_frame(self):
        from freevideo_engine.agent import production
        problems = []
        production._fields(PLAY, problems)
        self.assertEqual(problems, [])


if __name__ == '__main__':
    unittest.main()
