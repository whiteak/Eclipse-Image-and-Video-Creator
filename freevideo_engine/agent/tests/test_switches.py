"""Film switches in Settings: python -m unittest freevideo_engine.agent.tests.test_switches"""
import os
import tempfile
import unittest
from unittest import mock

from freevideo_engine import keeping, switches
from freevideo_engine import face_detail
from freevideo_engine.agent import productions_support
from freevideo_engine import kandinsky_upscale, report_card

NAMES = [row['env'] for row in switches.SWITCHES.values()]


class Switches(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        clean = {name: value for name, value in os.environ.items() if name not in NAMES}
        self.patch = mock.patch.dict(os.environ, dict(clean, ECLIPSE_HOME=self.home.name), clear=True)
        self.patch.start()
        self.fixed = mock.patch.object(switches, '_FIXED', set())
        self.fixed.start()

    def tearDown(self):
        self.fixed.stop()
        self.patch.stop()
        self.home.cleanup()

    def test_nothing_saved_changes_nothing(self):
        switches.apply()
        self.assertFalse(any(name in os.environ for name in NAMES))
        values = {row['id']: row['value'] for row in switches.state()['switches']}
        self.assertEqual((values['face_pass'], values['angle_faces'], values['spare_days']), (True, False, ''))

    def test_saved_switches_reach_the_code_that_reads_them(self):
        keeping.save_settings({'notify_url': 'https://ntfy.sh/topic'})
        switches.save({'angle_faces': True, 'face_pass': False, 'spare_days': 'off', 'upscaler': 'relayvsr', 'face_bar': '0.7'})
        self.assertTrue(report_card.angle_faces())
        self.assertFalse(face_detail.film_face_pass() if hasattr(face_detail, 'film_face_pass') else os.environ['FREEVIDEO_FILM_FACE_PASS'] != '0')
        self.assertIsNone(productions_support.spare_days())
        self.assertEqual(kandinsky_upscale.choice() if hasattr(kandinsky_upscale, 'choice') else os.environ['FREEVIDEO_UPSCALER'], 'relayvsr')
        self.assertEqual(os.environ['FREEVIDEO_FACE_BAR'], '0.7')
        self.assertEqual(keeping.settings()['notify_url'], 'https://ntfy.sh/topic')
        switches.save({'angle_faces': False, 'face_pass': True, 'spare_days': '', 'upscaler': '', 'face_bar': ''})
        self.assertFalse(any(name in os.environ for name in NAMES))
        self.assertEqual(productions_support.spare_days(), productions_support.SPARE_DAYS)

    def test_bad_values_are_refused_and_nothing_is_kept(self):
        for bad in ({'face_bar': '2'}, {'face_bar': 'high'}, {'spare_days': '0'}, {'upscaler': 'other'}, {'angle_faces': 'yes'}, {'unknown': True}, []):
            with self.assertRaises(ValueError):
                switches.save(bad)
        self.assertEqual(switches.saved(), {})

    def test_a_variable_set_before_the_start_wins(self):
        os.environ['FREEVIDEO_SPARE_DAYS'] = '30'
        with mock.patch.object(switches, '_FIXED', {'FREEVIDEO_SPARE_DAYS'}):
            switches.save({'spare_days': '3'})
            self.assertEqual(os.environ['FREEVIDEO_SPARE_DAYS'], '30')
            row = next(row for row in switches.state()['switches'] if row['id'] == 'spare_days')
            self.assertEqual((row['fixed'], row['value']), (True, '30'))


if __name__ == '__main__':
    unittest.main()
