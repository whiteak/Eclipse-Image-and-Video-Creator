"""The 18+ switch and its adults-only rule: python -m unittest freevideo_engine.agent.tests.test_adult"""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import adult, keeping

ADDON = adult.FOLDER + '/' + adult.ADDONS['pictures']['file']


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
            for words in ('a teen girl', 'schoolgirl uniform', 'she is 17 years old', 'a 16yo', 'young girl', 'a child', 'underage', 'teenagers'):
                self.assertEqual(adult.check(words, [ADDON]), adult.REFUSED, words)
            for words in ('a 25 year old woman', 'she is 18 years old', 'a woman in a kimono', 'a babysitter aged 30'):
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
                mock.patch.dict(adult.ADDONS['pictures'], {'bytes': 5}):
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
            sent[0] = b'12345'
            downloads.start('pictures', wait=True)
            row = downloads.state()['addons'][0]
            self.assertEqual((row['state'], row['installed'], row['lora']), ('idle', True, ADDON))
            self.assertEqual((loras / ADDON).read_bytes(), b'12345')


if __name__ == '__main__':
    unittest.main()
