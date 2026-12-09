"""Phone notices and backups: python -m unittest freevideo_engine.agent.tests.test_keeping"""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import keeping
from freevideo_engine.agent.tests import test_film_master


class Settings(unittest.TestCase):
    def test_only_https_addresses_and_full_backup_paths_are_kept(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'ECLIPSE_HOME': home}):
            self.assertEqual(keeping.settings(), {})
            with self.assertRaises(ValueError):
                keeping.save_settings({'notify_url': 'http://ntfy.sh/x'})
            with self.assertRaises(ValueError):
                keeping.save_settings({'backup_folder': 'relative/folder'})
            keeping.save_settings({'notify_url': 'https://ntfy.sh/topic'})
            keeping.save_settings({'backup_folder': home + '/backup'})
            self.assertEqual(keeping.settings(), {'notify_url': 'https://ntfy.sh/topic', 'backup_folder': home + '/backup'})
            self.assertFalse(keeping.notify('t', 'm', url=''))


class Backup(unittest.TestCase):
    def test_new_and_changed_files_are_copied_and_nothing_is_deleted(self):
        with tempfile.TemporaryDirectory() as root:
            out, inp, target = Path(root) / 'out', Path(root) / 'in', Path(root) / 'backup'
            cast = out / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            cast.mkdir(parents=True)
            (cast / 'c1.json').write_text('{}')
            (inp / 'eclipse-brands' / '7sins').mkdir(parents=True)
            (inp / 'eclipse-brands' / '7sins' / 'brand.json').write_text('{"card": "card.png"}')
            (inp / 'eclipse-brands' / '7sins' / 'x.part.mp4').write_text('half')
            first = keeping.backup(out, inp, target)
            self.assertEqual((first['copied'], first['kept']), (2, 0))
            self.assertIn('films', first['missing'])
            self.assertTrue((target / 'brands' / '7sins' / 'brand.json').is_file())
            self.assertFalse((target / 'brands' / '7sins' / 'x.part.mp4').exists())
            (cast / 'c1.json').unlink()
            again = keeping.backup(out, inp, target)
            self.assertEqual((again['copied'], again['kept']), (0, 1))
            self.assertTrue((target / 'cast-cards' / 'c1.json').is_file())    # the backup keeps what was deleted
            self.assertEqual(json.loads((target / 'last-backup.json').read_text())['kept'], 1)


    def test_edits_masters_and_sounds_are_in_the_backup(self):
        with tempfile.TemporaryDirectory() as root:
            out, inp, target = Path(root) / 'out', Path(root) / 'in', Path(root) / 'backup'
            for folder, name in (('FreeVideo/.editor/projects', 'p1.json'), ('FreeVideo/.editor/luts', 'a.cube'), ('finished', 'film-1080p.mp4'),
                                 ('freevideo-sound/sfx-0', 'sound.mp4'), ('freevideo-music', 'score.mp4')):
                (out / folder).mkdir(parents=True)
                (out / folder / name).write_text('x')
            self.assertEqual(keeping.backup(out, inp, target)['copied'], 5)
            for kept in ('editor/projects/p1.json', 'editor/luts/a.cube', 'finished/film-1080p.mp4', 'sound/sfx-0/sound.mp4', 'music/score.mp4'):
                self.assertTrue((target / kept).is_file(), kept)
            fresh = Path(root) / 'new-pc'
            self.assertEqual(keeping.restore(fresh, inp, target)['copied'], 5)
            self.assertTrue((fresh / 'FreeVideo' / '.editor' / 'projects' / 'p1.json').is_file())


class Restore(unittest.TestCase):
    def test_a_backup_comes_back_without_replacing_newer_files(self):
        with tempfile.TemporaryDirectory() as root:
            out, inp, target = Path(root) / 'out', Path(root) / 'in', Path(root) / 'backup'
            cast = out / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            cast.mkdir(parents=True)
            (cast / 'c1.json').write_text('{"rev": 1}')
            (cast / 'c2.json').write_text('{"rev": 1}')
            lora = Path(root) / 'loras'
            lora.mkdir()
            (lora / 'ann.safetensors').write_bytes(b'w')
            with self.assertRaises(ValueError):
                keeping.restore(out, inp, target)                       # no backup there yet
            keeping.backup(out, inp, target, loras=[lora])
            (cast / 'c1.json').unlink()                                 # lost here
            (cast / 'c2.json').write_text('{"rev": 2}')                 # changed here after the backup
            os.utime(cast / 'c2.json', (2e9, 2e9))
            new_out, new_lora = Path(root) / 'pc2-out', Path(root) / 'pc2-loras'
            done = keeping.restore(out, inp, target, loras=[lora])
            self.assertEqual((done['copied'], done['kept']), (1, 2))
            self.assertEqual((cast / 'c1.json').read_text(), '{"rev": 1}')
            self.assertEqual((cast / 'c2.json').read_text(), '{"rev": 2}')
            other = keeping.restore(new_out, Path(root) / 'pc2-in', target, loras=[new_lora])   # another computer
            self.assertEqual(other['copied'], 3)
            self.assertTrue((new_lora / 'ann.safetensors').is_file())
            self.assertTrue((new_out / 'FreeVideo' / '.agent' / 'jobs' / 'cast' / 'c2.json').is_file())


class Notices(unittest.TestCase):
    def setUp(self):
        self.helper = test_film_master.Master('test_a_joined_film_gets_one_1080p_master')
        self.helper.setUp()
        self.addCleanup(self.helper.folder.cleanup)

    def test_told_once_when_ready_and_not_about_old_films(self):
        films = self.helper.films(master='off')
        sent = []
        with mock.patch('freevideo_engine.keeping.notify', lambda title, message, **k: sent.append(message)):
            films._notify('d1')                              # first look: the film was already there
            self.assertEqual(sent, [])
            films.records['d1']['state']['outputs'].append(dict(job='join2', library_id='2026-01-02/' + '1' * 32))
            films._notify('d1')
            films._notify('d1')
            self.assertEqual(sent, ['T is ready.'])
            films.records['d1']['stalled'] = dict(code='take_failed', message='x')
            films._notify('d1')
            self.assertEqual(sent, ['T is ready.', 'T has stopped and needs a look.'])

    def test_a_film_with_an_end_card_and_master_is_ready_once_both_are_done(self):
        films = self.helper.films(brand='b')
        films.records['d1']['state']['outputs'] = []
        sent = []
        with mock.patch('freevideo_engine.keeping.notify', lambda title, message, **k: sent.append(message)):
            films._notify('d1')
            films.records['d1']['state']['outputs'].append(dict(job='join1', library_id='2026-01-01/' + '0' * 32))
            films._notify('d1')
            films.records['d1']['branded'] = {'join1': dict(done=True)}
            films._notify('d1')
            self.assertEqual(sent, [])
            films.records['d1']['mastered'] = {'join1': dict(done=True)}
            films._notify('d1')
        self.assertEqual(sent, ['T is ready.'])


if __name__ == '__main__':
    unittest.main()
