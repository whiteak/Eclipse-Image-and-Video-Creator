"""The 18+ switch and its adults-only rule: python -m unittest freevideo_engine.agent.tests.test_adult"""
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import adult, keeping

ADDON = os.path.join(adult.FOLDER, adult.ADDONS['pictures']['file'])   # as ComfyUI lists it


class Switch(unittest.TestCase):
    def test_off_by_default_and_on_only_when_confirmed(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            loras = Path(home) / 'loras'
            self.assertFalse(adult.enabled())
            with self.assertRaises(ValueError):
                adult.set_enabled(True, loras=loras)
            with self.assertRaises(ValueError):
                adult.set_enabled('yes', confirmed=True, loras=loras)
            keeping.save_settings({'notify_url': 'https://ntfy.sh/topic'})
            self.assertTrue(adult.set_enabled(True, confirmed=True, loras=loras))
            self.assertTrue(adult.enabled())
            self.assertEqual(keeping.settings()['notify_url'], 'https://ntfy.sh/topic')
            keeping.save_settings({'notify_url': ''})
            self.assertTrue(adult.enabled())

    def test_switching_off_takes_the_addons_out_of_the_lora_folder_and_on_puts_them_back(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            loras = Path(home) / 'loras'
            adult.set_enabled(True, confirmed=True, loras=loras)
            listed = loras / ADDON
            listed.parent.mkdir(parents=True)
            listed.write_bytes(b'x')
            adult.set_enabled(False, loras=loras)
            self.assertFalse((loras / adult.FOLDER).exists())
            self.assertTrue((adult.resting_folder() / listed.name).is_file())
            adult.set_enabled(True, confirmed=True, loras=loras)
            self.assertTrue(listed.is_file())


class Rule(unittest.TestCase):
    def test_other_loras_are_never_checked(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            self.assertIsNone(adult.check('a child on a swing', ['scarlett-v6c.safetensors']))
            self.assertIsNone(adult.graph_refusal({'1': {'inputs': {'text': 'a child on a swing', 'lora': 'x.safetensors'}}}))

    def test_an_addon_needs_the_switch_and_an_adult_description(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            self.assertEqual(adult.check('a woman in her thirties', [ADDON]), adult.OFF)
            adult.set_enabled(True, confirmed=True, loras=Path(home) / 'loras')
            self.assertIsNone(adult.check('a woman in her thirties at a bar', [ADDON]))
            for words in ('a teen girl', 'schoolgirl uniform', 'she is 17 years old', 'a 16yo', 'young girl', 'a child', 'underage', 'teenagers', 'she is a minor', 'a baby', 'two minors'):
                self.assertEqual(adult.check(words, [ADDON]), adult.REFUSED, words)
            for words in ('a 25 year old woman', 'she is 18 years old', 'a woman in a kimono', 'a babysitter aged 30', 'baby oil on her skin',
                          'a babydoll nightdress', 'minor scratches on the car'):
                self.assertIsNone(adult.check(words, [ADDON]), words)

    def test_a_queued_graph_is_emptied_when_refused(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            graph = lambda text: {'prompt': {'1': {'inputs': {'adapters': '[{"name": "%s\\\\%s"}]' % (adult.FOLDER, 'x.safetensors')}},
                                             '2': {'inputs': {'text': text}}}}
            self.assertEqual(adult.guard_graph(graph('a woman'))['prompt'], {})          # switch off
            adult.set_enabled(True, confirmed=True, loras=Path(home) / 'loras')
            self.assertEqual(len(adult.guard_graph(graph('a woman'))['prompt']), 2)
            refused = adult.guard_graph(graph('a teenager'))
            self.assertEqual(refused['prompt'], {})
            self.assertEqual(refused['extra_data']['eclipse_refused'], adult.REFUSED)
            plain = {'prompt': {'2': {'inputs': {'text': 'a child on a swing'}}}}
            self.assertEqual(len(adult.guard_graph(plain)['prompt']), 1)


class Download(unittest.TestCase):
    def test_a_download_needs_the_switch_and_is_kept_only_at_its_exact_size(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}), \
                mock.patch.dict(adult.ADDONS['pictures'], {'bytes': 5, 'sha256': hashlib.sha256(b'12345').hexdigest(), 'trigger': ''}):
            loras = Path(home) / 'loras'

            class Answer(io.BytesIO):
                status = 200
            sent = [b'12345']
            downloads = adult.Downloads(lambda: loras, opener=lambda request, timeout: Answer(sent[0]))
            with self.assertRaises(ValueError):
                downloads.start('pictures')
            adult.set_enabled(True, confirmed=True, loras=loras)
            with self.assertRaises(ValueError):
                downloads.start('other')
            sent[0] = b'123'
            downloads.start('pictures', wait=True)
            row = downloads.state()['addons'][0]
            self.assertEqual((row['state'], row['installed']), ('failed', False))
            sent[0] = b'12346'
            downloads.start('pictures', wait=True)
            self.assertIn('published', downloads.state()['addons'][0]['error'])
            sent[0] = b'12345'
            downloads.start('pictures', wait=True)
            row = downloads.state()['addons'][0]
            self.assertEqual((row['state'], row['installed'], row['lora']), ('idle', True, ADDON))
            self.assertEqual((loras / ADDON).read_bytes(), b'12345')


class Catalog(unittest.TestCase):
    def test_every_addon_is_complete_and_lands_in_the_18plus_folder(self):
        files = set()
        for key, addon in adult.ADDONS.items():
            self.assertIn(addon['group'], ('pictures', 'video', 'detail'), key)
            self.assertTrue(addon['file'].endswith('.safetensors') and '/' not in addon['file'], key)
            self.assertGreater(addon['bytes'], 1_000_000, key)
            self.assertTrue(0 < addon['strength'] <= 1, key)
            self.assertRegex(addon.get('sha256', '0' * 64), r'^[0-9a-f]{64}$', key)
            for field in ('name', 'repo', 'licence', 'use'):
                self.assertTrue(addon[field], key)
            files.add(addon['file'])
        self.assertEqual(len(files), len(adult.ADDONS))


if __name__ == '__main__':
    unittest.main()


class FilmAddons(unittest.TestCase):
    """18+ add-ons named by a film script: python -m unittest freevideo_engine.agent.tests.test_adult"""
    PLAY = {'title': 'T', 'addons': ['video'], 'characters': {},
            'shots': [{'id': 'a', 'action': 'Two adults embrace by a window.'},
                      {'id': 'b', 'action': 'She turns to the lamp.', 'addons': [{'id': 'video_soft', 'strength': 0.7}, 'detail_breasts']},
                      {'id': 'c', 'action': 'An empty street at night.', 'addons': []}]}

    def test_a_shot_uses_its_own_list_else_the_films(self):
        from freevideo_engine import adult
        self.assertEqual(adult.film_addons(self.PLAY, self.PLAY['shots'][0]), [('video', None)])
        self.assertEqual(adult.film_addons(self.PLAY, self.PLAY['shots'][1]), [('video_soft', 0.7), ('detail_breasts', None)])
        self.assertEqual(adult.film_addons(self.PLAY, self.PLAY['shots'][2]), [])   # an empty list keeps the film's add-ons off this shot

    def test_the_script_is_refused_while_the_switch_is_off_or_a_file_is_missing(self):
        import tempfile
        from pathlib import Path
        from freevideo_engine import adult
        with tempfile.TemporaryDirectory() as loras:
            off = adult.film_problems(self.PLAY, on=False, loras=loras)
            self.assertIn('switched off', off[0]['message'])
            missing = adult.film_problems(self.PLAY, on=True, loras=loras)
            self.assertEqual([row['path'] for row in missing], ['/addons', '/shots/1/addons', '/shots/1/addons'])
            self.assertIn('not downloaded', missing[0]['message'])
            folder = Path(loras) / adult.FOLDER
            folder.mkdir()
            for key in ('video', 'video_soft', 'detail_breasts'):
                (folder / adult.ADDONS[key]['file']).write_bytes(b'x')
            self.assertEqual(adult.film_problems(self.PLAY, on=True, loras=loras), [])
            young = dict(self.PLAY, shots=[{'id': 'a', 'action': 'A schoolgirl by a window.'}])
            self.assertEqual(adult.film_problems(young, on=True, loras=loras)[-1]['message'], adult.REFUSED)
        self.assertEqual(adult.film_problems({'shots': [{'id': 'a', 'action': 'x'}]}, on=False), [])   # no add-ons: nothing to say

    def test_bad_lists_say_why(self):
        from freevideo_engine import adult
        for value in (['pictures'], ['nope'], ['video', 'video_soft'], ['video', 'video'], [{'id': 'video', 'strength': 9}], 'video',
                      ['detail_breasts'] * 5):
            rows = adult.film_problems({'addons': value, 'shots': []}, on=True, loras='/nowhere')
            self.assertTrue(rows and rows[0]['message'].startswith('"addons"'), value)

    def test_takes_carry_the_add_ons_only_while_the_switch_is_on(self):
        from unittest import mock
        from freevideo_engine import adult
        with mock.patch.object(adult, 'enabled', return_value=False):
            self.assertEqual(adult.film_loras(self.PLAY, self.PLAY['shots'][1]), [])
        with mock.patch.object(adult, 'enabled', return_value=True):
            rows = adult.film_loras(self.PLAY, self.PLAY['shots'][1])
            self.assertEqual([row['strength'] for row in rows], [0.7, 1.0])
            self.assertTrue(all(adult.uses_addon([row['name']]) for row in rows))
            self.assertEqual(adult.film_loras({'shots': []}, {'id': 'x'}), [])

    def test_check_names_the_switch_and_the_film_take_gets_its_loras(self):
        from unittest import mock
        from freevideo_engine import adult
        from freevideo_engine.agent import production
        request = {'screenplay': {'title': 'T', 'addons': ['video'], 'shots': [{'id': 'a', 'seconds': 5, 'action': 'Two adults embrace.'}]}}
        with mock.patch.object(adult, 'enabled', return_value=False):
            with self.assertRaises(Exception) as caught:
                production.plan(request)
        self.assertIn('switched off', repr(vars(caught.exception)) + str(caught.exception))
        with mock.patch.object(adult, 'enabled', return_value=True), mock.patch.object(adult, 'loras_folder', return_value=__import__('pathlib').Path('/nowhere')):
            with self.assertRaises(Exception) as caught:
                production.plan(request)
        self.assertIn('not downloaded', repr(vars(caught.exception)) + str(caught.exception))
        plain = {'screenplay': {'title': 'T', 'shots': [{'id': 'a', 'seconds': 5, 'action': 'Two adults embrace.'}]}}
        production.plan(plain)                                 # a script without add-ons is untouched by all this


class Undressed(unittest.TestCase):
    """An 18+ film shot leaves the card's outfit out (10 Dec 2026: Scarlett kept her coat and boots on a nude shot)."""
    def test_outfit_leaves_the_card_text_and_the_retention_line(self):
        from freevideo_engine.agent import builtin_director, drama
        card = 'Adult woman, 170 cm tall, long brunette waves. Wears an open black leather trench coat and over-knee boots.'
        subjects = [dict(name='Scarlett', description=card, pictures=(1, 2), audio=None)]
        resolved = dict(subjects=subjects, prefix=drama.subject_definitions(subjects), references=[dict(file='a.png')])
        drama.undressed(resolved)
        self.assertNotIn('coat', resolved['prefix'])
        self.assertIn('long brunette waves', resolved['prefix'])
        text = drama.with_cast('integrated_multimodal_description: [Shot 1] Scarlett stands nude.\n\noverall_soundscape: room', resolved)
        self.assertIn(drama.UNDRESSED, text)
        self.assertNotIn('clothing and accessories are kept', text)
        self.assertTrue(builtin_director._COVER_UP.search('use silk robe, avoid nudity, clear face'))
        self.assertFalse(builtin_director._COVER_UP.search('keep the face clear and the camera still'))

    def test_wardrobe_line_stays_off_an_undressed_shot(self):
        from freevideo_engine.agent import drama
        from freevideo_engine.lora_studio import cast_loras
        link = {'c1': dict(prompt_suffix='wearing a black leather trench coat')}
        media = dict(references=[dict(file='a.png', cast='c1')])
        folders = mock.Mock(get_input_directory=lambda: tempfile.gettempdir())
        with mock.patch.object(cast_loras, 'read_links', return_value=link):
            base = 'summary: x\n\nretention_analysis:\n<Subject 1>: fully_preserved - %s.\n\ndetailed_description:\n[Shot 1] nude.'
            kept = cast_loras.recipe(base % 'clothing kept', media, 832, 1472, folders=folders)[0]
            left = cast_loras.recipe(base % drama.UNDRESSED, media, 832, 1472, folders=folders)[0]
        self.assertIn('trench coat', kept)
        self.assertNotIn('trench coat', left)
