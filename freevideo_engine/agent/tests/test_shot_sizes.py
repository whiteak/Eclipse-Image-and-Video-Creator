"""Opt-in shot sizes (8 Dec 2026): a one-person shot with "shot_size" says where the frame cuts, holds it and names only
the clothes that frame shows; everything else (pictures, LoRA routing, dialogue, other shots) stays as it was."""
import json
import tempfile
import unittest
from pathlib import Path

from freevideo_engine.agent import drama
from freevideo_engine.agent.tests.test_cast_photos import card

OUTFIT = 'Long brown hair, ruby earrings. Wears a black leather coat over a black lace-up mini dress, over-knee boots.'


def film(size=None, framing=None, people=('ann',), **shot):
    row = dict(dict(id='s1', action='Ann stands at the counter of a modern bar and looks into the camera.',
                    lines=[dict(who='ann', line='I left my boots at the door, so I stand at the counter.')]), **shot)
    if size:
        row['shot_size'] = size
    if framing:
        row['framing'] = framing
    if len(people) > 1:
        row['cast'] = list(people)
    characters = dict(ann=dict(name='Ann', card='ann'), bo=dict(name='Bo', card='bo'))
    return dict(characters={k: characters[k] for k in people},
                continuity=dict(ann='black leather coat, lace-up mini dress, over-knee boots', set='a bar with a brass counter'),
                shots=[row])


def ann():
    return dict(card('ann', ('sheet', 'face')), description=OUTFIT)


class ShotSizes(unittest.TestCase):
    def prompt(self, play):
        return drama.prompt(play, play['shots'][0])

    def test_waist_up_bounds_and_visible_clothes(self):
        text = self.prompt(film('medium_waist'))
        self.assertIn(drama.SHOT_SIZES['medium_waist']['lens'], text)
        self.assertIn(drama.SHOT_SIZES['medium_waist']['hold'], text)
        self.assertIn('Continuity - Ann: black leather coat, lace-up dress. a bar with a brass counter.', text)
        found = drama.cast_references(film('medium_waist'), film('medium_waist')['shots'][0], dict(ann=ann()))
        self.assertIn('black lace-up dress', found['prefix'])
        for word in ('boots', 'mini'):
            self.assertNotIn(word, found['prefix'])

    def test_mid_thigh_keeps_the_hem_and_drops_footwear(self):
        text = self.prompt(film('medium_long_thigh'))
        self.assertIn('mid-thigh to just above the head', text)
        self.assertIn('Ann: black leather coat, lace-up mini dress.', text)
        found = drama.cast_references(film('medium_long_thigh'), film('medium_long_thigh')['shots'][0], dict(ann=ann()))
        self.assertIn('mini dress', found['prefix'])
        self.assertNotIn('boots', found['prefix'])

    def test_full_body_wide_names_everything_and_no_close_blur(self):
        text = self.prompt(film('full_body_wide'))
        self.assertIn('both feet', text)
        self.assertIn('over-knee boots', text)
        self.assertNotIn(drama.CLOSE_SET, text)
        found = drama.cast_references(film('full_body_wide'), film('full_body_wide')['shots'][0], dict(ann=ann()))
        self.assertIn('over-knee boots', found['prefix'])

    def test_dialogue_and_movement_stay_word_for_word(self):
        play = film('medium_waist', action='Ann stands from the stool and walks to the counter.')
        text = self.prompt(play)
        self.assertIn('I left my boots at the door, so I stand at the counter.', text)
        self.assertIn('Ann stands from the stool and walks to the counter.', text)
        self.assertIn('stands at the counter of a modern bar', self.prompt(film('medium_waist')))

    def test_inputs_are_unchanged(self):
        for size in drama.SHOT_SIZES:
            a = drama.cast_references(film(), film()['shots'][0], dict(ann=ann()))
            b = drama.cast_references(film(size), film(size)['shots'][0], dict(ann=ann()))
            self.assertEqual(a['references'], b['references'])
            self.assertEqual((a['people'], a.get('first_lora'), a.get('ensemble'), a.get('close')),
                             (b['people'], b.get('first_lora'), b.get('ensemble'), b.get('close')))

    def test_legacy_paths_are_untouched(self):
        self.assertEqual(self.prompt(film()), self.prompt(dict(film(), shots=[dict(film()['shots'][0], shot_size=None)])))
        two = film('medium_waist', people=('ann', 'bo'))
        self.assertEqual(self.prompt(two), self.prompt(film(people=('ann', 'bo'))))
        cont = film('medium_waist')
        cont['shots'][0]['continue'] = True
        plain = film()
        plain['shots'][0]['continue'] = True
        self.assertEqual(self.prompt(cont), self.prompt(plain))
        raw = film('medium_waist', prompt='A raw prompt.')
        self.assertEqual(self.prompt(raw), 'A raw prompt.')

    def test_mid_thigh_words_use_the_policy_by_themselves(self):
        # 10 Dec 2026 pilot: the policy held mid-thigh 12/12 at two seeds where the words alone came out full length.
        text = self.prompt(film(framing='medium long shot, mid-thigh up'))
        self.assertIn(drama.SHOT_SIZES['medium_long_thigh']['hold'], text)
        self.assertNotIn('over-knee boots', text)
        for framing in ('medium shot, waist-up', 'full-body wide shot', 'medium full shot, knees up'):
            self.assertNotIn('mid-thigh up for the whole shot', self.prompt(film(framing=framing)), framing)
        self.assertNotIn('mid-thigh up for the whole shot', self.prompt(film(framing='mid-thigh up', people=('ann', 'bo'))))

    def test_waist_up_with_a_picture_takes_the_lora_route(self):
        for kwargs in (dict(framing='medium shot, waist-up'), dict(size='medium_waist')):
            play = film(kwargs.get('size'), kwargs.get('framing'), first=dict(file='waist.png'))
            found = drama.cast_references(play, play['shots'][0], dict(ann=ann()))
            self.assertTrue(found.get('first_lora') and found.get('waist'), kwargs)
            self.assertFalse(found['ensemble'])
        for framing in ('medium long shot, mid-thigh up', 'full-body wide shot'):
            play = film(framing=framing, first=dict(file='x.png'))
            found = drama.cast_references(play, play['shots'][0], dict(ann=ann()))
            self.assertFalse(found.get('first_lora'), framing)
            self.assertTrue(found['ensemble'], framing)
        play = film(framing='medium close-up, chest up', first=dict(file='c.png'))
        found = drama.cast_references(play, play['shots'][0], dict(ann=ann()))
        self.assertTrue(found.get('first_lora'))
        self.assertFalse(found.get('waist'))
        self.assertFalse(drama.waist_framed(dict(framing='medium shot, waist-up', shot_size='medium_long_thigh')))

    def test_validation(self):
        bad = film('medium_waist', framing='close-up, head and shoulders')
        with self.assertRaises(drama.Screenplay) as caught:
            drama.check(bad)
        self.assertIn('framing words say close', json.dumps(caught.exception.problems))
        with self.assertRaises(drama.Screenplay):
            drama.check(film('cowboy_shot'))
        good = film('medium_waist', framing='medium shot, waist-up')
        try:
            drama.check(good)
        except drama.Screenplay as error:
            self.assertNotIn('shot_size', json.dumps(error.problems))

    def test_close_up_rewrite_leaves_lines_alone(self):
        text = self.prompt(film(framing='medium close-up, chest up'))
        self.assertIn('Ann is at the counter of a modern bar', text)
        self.assertIn('so I stand at the counter.', text)
        self.assertNotIn('boots', text.split('detailed_description')[0] if 'detailed_description' in text else
                         text.replace('I left my boots', ''))

    def test_recipe_suffix_is_trimmed_for_the_size(self):
        from freevideo_engine.lora_studio import cast_loras

        class Folders:
            def __init__(self, root):
                self.root = root

            def get_input_directory(self):
                return str(self.root)
        root = Path(tempfile.mkdtemp())
        (root / 'lora-studio').mkdir()
        (root / 'lora-studio' / 'links.json').write_text(json.dumps(
            {'ann': dict(prompt_suffix='Wearing a black mini dress, over-knee boots')}), encoding='utf-8')
        media = dict(references=[dict(file='a.png', cast='ann')])
        text = drama.prompt(film('medium_waist'), film('medium_waist')['shots'][0])
        made = cast_loras.recipe(text, media, 720, 1280, folders=Folders(root))[0]
        self.assertIn('Wearing a black dress', made)
        self.assertNotIn('over-knee boots', made)
        wide = drama.prompt(film('full_body_wide'), film('full_body_wide')['shots'][0])
        self.assertIn('over-knee boots', cast_loras.recipe(wide, media, 720, 1280, folders=Folders(root))[0])


    def test_waist_up_keeps_a_knee_length_coat(self):
        text = 'A knee-length black leather trench coat over a black lace-up mini dress, black over-knee boots.'
        waist = drama.visible_only(text, drama.SHOT_SIZES['medium_waist'])
        self.assertIn('trench coat', waist)
        for word in ('knee', 'boots', 'mini'):
            self.assertNotIn(word, waist.lower())
        thigh = drama.visible_only(text, drama.SHOT_SIZES['medium_long_thigh'])
        self.assertIn('knee-length black leather trench coat', thigh)
        self.assertNotIn('boots', thigh)
        card = ('wearing a glossy black dress, an open knee-length soft black leather trench coat with notch lapels, '
                'black over-knee boots')
        self.assertIn('an open soft black leather trench coat', drama.visible_only(card, drama.SHOT_SIZES['medium_waist']))


if __name__ == '__main__':
    unittest.main()
