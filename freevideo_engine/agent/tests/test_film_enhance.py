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


BASE = 'Mara lifts the brass key in her right hand, wearing a red coat in the hotel lobby as the camera holds still.'
MARA = {'characters': {'mara': {'name': 'Mara'}, 'ivan': {'name': 'Ivan'}},
        'shots': [{'id': 's%d' % i, 'action': BASE, 'cast': ['mara'], 'camera': 'Locked off'} for i in range(3)]}


class Facts(unittest.TestCase):
    """Found by the outside audit of 9 Dec 2026: rewrites that swapped story facts were taken as they came."""

    def test_a_swapped_side_colour_number_or_camera_move_is_dropped(self):
        shot = MARA['shots'][0]
        for bad, why in ((BASE.replace('right hand', 'left hand'), 'side'), (BASE.replace('red coat', 'blue jacket'), 'colour'),
                         (BASE.replace('brass key', 'silver pistol'), 'colour'), (BASE.replace('holds still', 'whip-pans left'), 'side'),
                         (BASE.replace('holds still', 'pans across the room'), 'camera'), (BASE.replace('the brass key', 'two brass keys'), 'number'),
                         (BASE + ' Ivan enters.', 'Ivan')):
            text, reason = film_enhance.judge(MARA, shot, bad)
            self.assertIsNone(text, bad)
            self.assertIn(why, reason)

    def test_a_swap_the_rules_cannot_see_is_shown_as_left_out_words(self):
        made = film_enhance.rewrite({**MARA, 'shots': MARA['shots'][:1]}, lambda questions: [dict(text=BASE.replace('hotel lobby', 'car park'))])
        self.assertEqual(made['reports'][0]['status'], 'changed')
        self.assertEqual(made['reports'][0]['lost'], ['hotel', 'lobby'])
        self.assertEqual(made['changed'][0]['index'], 0)

    def test_good_rewrites_still_pass(self):
        self.assertEqual(film_enhance.accept(PLAY, PLAY['shots'][0], GOOD_A), GOOD_A)
        self.assertEqual(film_enhance.accept(PLAY, PLAY['shots'][2], GOOD_C), GOOD_C)
        self.assertEqual(film_enhance.lost_words(PLAY['shots'][2]['action'], GOOD_C, ['James']), [])


class Answers(unittest.TestCase):
    """An answer can never land on the wrong shot, and every shot is accounted for."""

    def test_too_few_too_many_or_no_list_changes_nothing(self):
        third = BASE.replace('brass key', 'sealed letter')
        play = {**MARA, 'shots': [dict(row) for row in MARA['shots']]}
        play['shots'][2]['action'] = third
        for reply in ([dict(text=BASE + ' She waits.'), dict(text=third + ' She waits.')], [dict(text=BASE)] * 4, [], {}, None):
            made = film_enhance.rewrite(play, lambda questions: reply)
            self.assertEqual(made['screenplay'], play, reply)
            self.assertEqual(made['changed'], [])
            self.assertEqual(made['kept'], ['s0', 's1', 's2'])
            self.assertEqual([row['status'] for row in made['reports']], ['failed'] * 3)

    def test_one_row_per_shot_by_place_even_with_shared_ids(self):
        shots = [dict(row, id='same') for row in MARA['shots']] + [{'id': 'same', 'prompt': 'By hand.'}]
        shots += [dict(MARA['shots'][0], id='n%d' % i) for i in range(9)]     # 12 wanted shots: two asks of 8 and 4
        play = {**MARA, 'shots': shots}
        asked = []
        def ask(questions):
            asked.append(len(questions))
            return [dict(error='context_length', text='') if i == 1 else dict(text=BASE + ' A beat passes.') for i in range(len(questions))]
        made = film_enhance.rewrite(play, ask)
        self.assertEqual(asked, [8, 4])
        self.assertEqual([row['index'] for row in made['reports']], list(range(13)))
        self.assertEqual([row['status'] for row in made['reports']][:5], ['changed', 'failed', 'changed', 'skipped', 'changed'])
        self.assertEqual(made['reports'][10]['status'], 'failed')           # second place of the second ask
        self.assertEqual(made['screenplay']['shots'][1]['action'], BASE)     # the failed shot keeps its words; nothing shifted
        self.assertEqual(made['screenplay']['shots'][3], shots[3])
        self.assertEqual(len(made['changed']) + len(made['kept']), 12)
        self.assertIn('context_length', made['reports'][1]['reason'])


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
