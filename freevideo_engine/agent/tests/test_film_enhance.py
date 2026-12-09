"""The film action rewriter (trial): python -m unittest freevideo_engine.agent.tests.test_film_enhance"""
import unittest

from freevideo_engine import film_enhance, switches

PLAY = {
    'title': 'Night', 'style': 'modern digital cinema', 'seconds': 6,
    'characters': {'scarlett': {'name': 'Scarlett', 'look': 'a black dress'}, 'james': {'name': 'James'}},
    'shots': [
        {'id': 'a', 'cast': ['scarlett'], 'framing': 'medium close-up', 'action': 'Scarlett walks to the bar and sits.',
         'lines': [{'who': 'scarlett', 'line': 'One more, please.'}]},
        {'id': 'b', 'cast': ['james'], 'prompt': 'A whole prompt, written by hand.'},
        {'id': 'c', 'cast': ['james'], 'action': 'James turns from the window.'},
    ],
}
GOOD_A = 'Scarlett crosses the room with unhurried steps, her hand trailing along the bar. She settles onto a stool and speaks to the barman, eyes on the glass in front of her.'
GOOD_C = 'James turns slowly from the window, one hand leaving the glass. His eyes move across the room as the city light falls on his shoulder.'


class Rewrite(unittest.TestCase):
    def test_only_action_lines_change_and_the_rest_is_kept(self):
        asked = []
        def ask(questions):
            asked.extend(questions)
            return [dict(text='Action: ' + GOOD_A), dict(text=GOOD_C)]
        made = film_enhance.rewrite(PLAY, ask)
        self.assertEqual(len(asked), 2)                       # the hand-written prompt is not sent
        self.assertIn('Action as written: Scarlett walks to the bar and sits.', asked[0]['text'])
        self.assertNotIn('One more, please.', asked[0]['text'])   # spoken words never reach the rewrite
        self.assertNotIn('The shot before:', asked[1]['text'])       # the shot before it has no action line
        shots = made['screenplay']['shots']
        self.assertEqual(shots[0]['action'], GOOD_A)
        self.assertEqual(shots[0]['lines'], PLAY['shots'][0]['lines'])
        self.assertEqual(shots[1], PLAY['shots'][1])
        self.assertEqual([row['id'] for row in made['changed']], ['a', 'c'])
        self.assertEqual(PLAY['shots'][0]['action'], 'Scarlett walks to the bar and sits.')   # the pasted script is not touched

    def test_a_rewrite_that_breaks_a_rule_is_dropped(self):
        shot = PLAY['shots'][0]
        for bad in ('She walks to the bar and sits down on a stool by the window.',            # lost her name
                    'Scarlett walks to the bar and says "One more, please" to the barman there.',   # spoken words
                    'Scarlett walks to the bar where James waits and sits down beside him.',   # someone from another shot
                    'Scarlett sits.', 'Scarlett ' + 'walks ' * 200, '', None,
                    'Scarlett looks at <Picture 1> and walks over to the long bar.'):
            self.assertIsNone(film_enhance.accept(PLAY, shot, bad), bad)
        made = film_enhance.rewrite(PLAY, lambda questions: [dict(error='context_length', text=''), dict(text='James sits.')])
        self.assertEqual(made['changed'], [])
        self.assertEqual(made['kept'], ['a', 'c'])
        self.assertEqual(made['screenplay'], PLAY)

    def test_a_script_without_shots_is_refused(self):
        with self.assertRaises(ValueError):
            film_enhance.rewrite({'shots': []}, lambda questions: [])


class Service(unittest.TestCase):
    def test_it_waits_its_turn_and_reads_the_answers(self):
        calls = []
        class Fake:
            tries = 0
            def start(self, action, value):
                Fake.tries += 1
                if Fake.tries == 1:
                    raise ValueError('busy')
                calls.append((action, value))
                return {'job': 'k'}
            def status(self, key):
                calls.append('status')
                return {'phase': 'complete', 'answers': [{'text': 'x'}]} if calls.count('status') > 1 else {'phase': 'running'}
        ask = film_enhance.service_ask(Fake(), sleep=lambda seconds: None)
        self.assertEqual(ask([{'text': 'q'}]), [{'text': 'x'}])
        self.assertEqual(calls[0][0], 'ask')
        self.assertEqual(calls[0][1]['system'], film_enhance.SYSTEM)
        from freevideo_engine.prompt_vlm import rules
        rules.ask_request(calls[0][1])                         # the request is one the prompt model accepts

    def test_a_failure_is_passed_on(self):
        class Fake:
            def start(self, action, value): return {'job': 'k'}
            def status(self, key): return {'phase': 'failed', 'error': 'model_missing'}
        with self.assertRaises(ValueError) as caught:
            film_enhance.service_ask(Fake(), sleep=lambda seconds: None)([{'text': 'q'}])
        self.assertEqual(str(caught.exception), 'model_missing')


class Switch(unittest.TestCase):
    def test_it_is_off_until_switched_on(self):
        self.assertFalse(film_enhance.enabled({}))
        self.assertTrue(film_enhance.enabled({'FREEVIDEO_FILM_ENHANCE': 'on'}))
        self.assertIs(switches.SWITCHES['film_enhance']['default'], False)
        self.assertEqual(switches.SWITCHES['film_enhance']['env'], film_enhance.ENV)


class StrongerModel(unittest.TestCase):
    def test_the_prompt_model_follows_the_setting_and_its_file_list_is_whole(self):
        import os, re
        from unittest import mock
        from freevideo_engine.prompt_vlm import assets
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('FREEVIDEO_PROMPT_MODEL', None)
            small = assets.catalog()
            self.assertIn('4B', small['repo'])
            os.environ['FREEVIDEO_PROMPT_MODEL'] = '8b'
            big = assets.catalog()
            self.assertEqual(big['repo'], 'Qwen/Qwen3-VL-8B-Instruct')
            self.assertIn(big['revision'], str(assets.directory('/x')))
        self.assertRegex(big['revision'], r'^[0-9a-f]{40}$')
        self.assertEqual({row['file'] for row in big['files']} - {row['file'].replace('of-00002', 'of-00004') for row in small['files']},
                         {'model-00003-of-00004.safetensors', 'model-00004-of-00004.safetensors'})
        for row in big['files']:
            self.assertTrue(re.fullmatch(r'[0-9a-f]{64}', row.get('sha256', '')) or re.fullmatch(r'[0-9a-f]{40}', row.get('git_blob', '')), row)
            self.assertGreater(row['bytes'], 0)
        self.assertEqual(switches.SWITCHES['prompt_model']['env'], 'FREEVIDEO_PROMPT_MODEL')


if __name__ == '__main__':
    unittest.main()
