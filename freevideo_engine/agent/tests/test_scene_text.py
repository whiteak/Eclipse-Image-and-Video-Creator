"""A shot's words made ready for the model (1 Jan 2027): sides, speech, timed lines, interaction beats, spoken names."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from freevideo_engine import ensemble, scene_text
from freevideo_engine.agent import drama
from freevideo_engine.agent.screen import side_of
from freevideo_engine.report_card.lips import spoken_by

NAMES = ['Anna', 'Ben', 'Cara']


def card(name, voice=False):
    made = dict(id=name.lower() + '00', name=name, kind='character', images=[dict(label='face', media=dict(file='%s.png' % name))])
    return dict(made, voice=dict(clip=dict(file=name + '.wav'))) if voice else made


def finished(text, names=('Anna', 'Ben'), seconds=10, beats='', layout='standard'):
    cards = [card(n) for n in names]
    head = ensemble.plan(cards, {}, 'open.png', False, text)[1]
    return head + ensemble.sections(cards, scene_text.scene(text, list(names), seconds, beats), False, layout)


class Sides(unittest.TestCase):
    CASES = [
        ('Anna and Ben talk in a cafe, Anna on the left and Ben on the right.', 'left', 'right', None),
        ('Anna stands on the left and Ben stands on the right at a counter.', 'left', 'right', None),
        ('Anna and Ben stand together. Ben is on the left. Anna is on the right.', 'right', 'left', None),
        ('Anna stands on the left, Cara stands between them, and Ben stands on the right.', 'left', 'right', None),
        ('Anna, on the left, looks at Ben.', 'left', None, None),
        ('Anna says: <d>[English] Turn left.</d> Ben waits.', None, None, None),
        ('Anna says "Turn left." Ben waits.', None, None, None),
        ('Anna raises her right hand. Ben, on the right, nods.', None, 'right', None),
        ('Annabel stands on the left. Anna stands on the right.', 'right', None, None),
    ]

    def test_each_person_gets_their_own_side(self):
        for text, *sides in self.CASES:
            self.assertEqual([side_of(text, n, NAMES) for n in NAMES], sides, text)

    def test_an_article_in_a_name_does_not_end_the_search(self):
        play = dict(characters=dict(barman=dict(name='The Barman'), anna=dict(name='Anna')),
                    blocking=dict(bar='Anna stands on the left. The Barman stands on the right.'), shots=[])
        self.assertEqual(drama.sides_of_scene(play, 'bar'), dict(anna='left', barman='right'))


class Speech(unittest.TestCase):
    CASES = [
        ('Anna and Ben smile; then Anna says clearly: "You came back."',
         'Anna and Ben smile; then Anna (S1) says clearly: <d>[English] You came back.</d>'),
        ('Ben asks "Are you sure?" Anna replies: "Yes."',
         'Ben (S1) asks: <d>[English] Are you sure?</d> Anna (S2) replies: <d>[English] Yes.</d>'),
        ('Anna turns to Ben and says, "Wait"', 'Anna (S1) turns to Ben and says: <d>[English] Wait.</d>'),
        ('Anna smiles and Ben says: "Hello." Then they wait.', 'Anna smiles and Ben (S1) says: <d>[English] Hello.</d> Then they wait.'),
        ('Anna says: \u201cOne.\u201d Ben says: \u201cTwo.\u201d Anna adds: \u201cThree.\u201d',
         'Anna (S1) says: <d>[English] One.</d> Ben (S2) says: <d>[English] Two.</d> Anna (S1) adds: <d>[English] Three.</d>'),
        ('Anna stands under a neon sign reading "OPEN".', 'Anna stands under a neon sign reading "OPEN".'),
        ('A voice says: "Now."', 'A voice says: "Now."'),
        ('Anna (S1) says: <d>[English] Hi.</d> The sign says "OPEN".', 'Anna (S1) says: <d>[English] Hi.</d> The sign says "OPEN".'),
    ]

    def test_quoted_lines_become_speech(self):
        for typed, sent in self.CASES:
            self.assertEqual(scene_text.speech(typed, NAMES), sent)

    def test_the_lip_check_finds_the_lines(self):
        self.assertEqual(spoken_by(finished(self.CASES[0][0])), [('Anna', 'You came back.')])
        self.assertEqual(spoken_by(finished(self.CASES[1][0])), [('Ben', 'Are you sure?'), ('Anna', 'Yes.')])

    def test_the_two_people_starter(self):
        source = (Path(__file__).parents[3] / 'web' / 'recipes.js').read_text(encoding='utf-8')
        block = source[source.index("id: 'two-people'"):]
        block = block[block.index('prompt: ['):block.index("id: 'scenery'")]
        english = ''.join(re.findall(r"'([^']*)'", block)[:2])
        text = english.replace('[Name 1]', 'Anna').replace('[Name 2]', 'Ben').replace('[A short line]', 'You came back')
        made = finished(text)
        self.assertEqual(spoken_by(made), [('Anna', 'You came back.')])
        self.assertEqual(re.findall(r'on the (left|right) of the frame', made), ['left', 'right'])


    def test_the_scene_form(self):
        """web/scene_prompt.js writes this for two people (scripts/test_scene_prompt.mjs holds the same words)."""
        source = (Path(__file__).parents[3] / 'scripts' / 'test_scene_prompt.mjs').read_text(encoding='utf-8')
        block = source[source.index('const TWO = '):source.index("test('two people'")]
        text = ''.join(re.findall(r"'([^'\n]*)'", block)).replace('\\n', '\n')
        self.assertIn('Ben (S2) replies', text)
        made = finished(text)
        self.assertEqual(scene_text.scene(text, ['Anna', 'Ben'], 10), text)
        self.assertEqual(spoken_by(made), [('Anna', 'You came back.'), ('Ben', 'I promised I would.')])
        self.assertEqual(re.findall(r'on the (left|right) of the frame', made), ['left', 'right'])
        self.assertIn('summary: <Subject 1> is on the left and <Subject 2> is on the right', made)


class SpokenNames(unittest.TestCase):
    def test_a_name_in_a_line_is_said_as_the_name(self):
        out = ensemble.sections([card('Mia'), card('Tom')], 'Tom (S1) says to Mia: <d>[English] Thank you, Mia.</d>')
        self.assertIn('<Subject 2> (S1) says to <Subject 1>: <d>[English] Thank you, Mia.</d>', out)

    def test_films_too(self):
        text = 'integrated_multimodal_description: [Shot 1] Mia (S1) says: <d>[English] Come on, Tom.</d>\n\noverall_soundscape: quiet'
        out = drama.ref2va(text, dict(references=[1], subjects=[dict(name='Mia', pictures=(1, 1)), dict(name='Tom', pictures=(2, 2))]))
        self.assertIn('<Subject 1> (S1) says: <d>[English] Come on, Tom.</d>', out)


class Timed(unittest.TestCase):
    def test_typed_times_are_converted(self):
        made = finished('A two-shot in a cafe.\n0:02 Anna: You came back.\n0:05 Ben says quietly: "I promised."')
        self.assertIn('At 00:02.000, <Subject 1> (S1) begins saying: <d>[English] You came back.</d>', made)
        self.assertIn('At 00:05.000, <Subject 2> (S2) says quietly: <d>[English] I promised.</d>', made)
        self.assertNotRegex(made, r'(?m)^0:0')
        self.assertTrue(re.search(r'summary: A two-shot in a cafe\.', made), made)

    def test_speakers_are_numbered_by_who_is_heard_first(self):
        made = finished('A cafe.\n0:01 Ben: One.\n0:04 Anna says: "Two."')
        self.assertIn('<Subject 2> (S1) begins saying', made)
        self.assertIn('<Subject 1> (S2) says', made)

    def test_a_time_past_the_end_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Line 2 has a time past the end'):
            scene_text.scene('A cafe.\n0:12 Anna: Late.', NAMES, 10)

    def test_plain_text_is_kept(self):
        self.assertEqual(scene_text.scene('Anna waves at Ben.', NAMES, 10), 'Anna waves at Ben.')


class Beats(unittest.TestCase):
    SOUND = '\n\noverall_soundscape: Room tone.\n\nnon_diegetic_music: N/A'

    def made(self, text, **options):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = root / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            from PIL import Image
            for name in ('Anna', 'Ben', 'open'):
                Image.new('RGB', (8, 8)).save(root / (name + '.png'))
            for name in ('Anna', 'Ben'):
                (store / (name.lower() + '00.json')).write_text(json.dumps(dict(card=card(name))))
            return ensemble.prepare(root, root, ['anna00', 'ben00'], 'open.png', text, **options)[1]

    def test_beats_are_inside_the_scene_in_h3_times(self):
        for text in ('A warm hall.' + self.SOUND, '[Shot 1] A warm hall.' + self.SOUND,
                     'summary: A hall.\n\ndetailed_description:\n[Shot 1] A warm hall.' + self.SOUND):
            made = self.made(text, interaction='handshake')
            scene, sound = made.split('overall_soundscape:')
            self.assertIn('At 00:02.500, <Subject 2> slowly reaches across', scene, made)
            self.assertEqual(sound.strip(), 'Room tone.\n\nnon_diegetic_music: N/A')
            self.assertNotRegex(made, r'\b0:0\d\.\d')
            self.assertEqual(scene.split('detailed_description:')[1].count('[Shot 1]'), 1, made)

    def test_the_short_layout(self):
        made = self.made('Anna waves at Ben.', layout='short')
        self.assertNotIn('summary:', made)
        self.assertIn('retention_analysis:\n<Subject 1> (appears in all shots): fully_preserved - face, hair and clothes.', made)
        self.assertIn('detailed_description:\n<Subject 1> waves at <Subject 2>.', made)
        self.assertIn('summary: ', self.made('Anna waves at Ben.'))


if __name__ == '__main__':
    unittest.main()
