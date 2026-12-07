"""The face model can be swapped for one that allows commercial use, with its own pass mark."""
import os
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import report_card
from freevideo_engine.report_card import checkers, face_scale


def env(**values):
    clean = {k: v for k, v in os.environ.items() if not k.startswith('FREEVIDEO_FACE_')}
    return mock.patch.dict(os.environ, dict(clean, **values), clear=True)


class Model(unittest.TestCase):
    def test_the_default_allows_selling_the_videos(self):
        # A new install scores with AuraFace (Apache 2.0) on the scale measured on 6 Dec 2026, so the 0.72 mark reads 0.647.
        with env(), mock.patch.object(report_card, 'saved_scale', return_value={}):
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertEqual(report_card.default_bar(), .647)
            self.assertFalse(report_card.bar_unset())
            self.assertIn('auraface', checkers.face_test())

    def test_buffalo_l_is_still_chosen_by_the_setting(self):
        with env(FREEVIDEO_FACE_MODEL='buffalo_l'):
            self.assertEqual(report_card.face_model(), 'buffalo_l')
            self.assertIsNone(report_card.face_root('buffalo_l'))
            self.assertEqual(report_card.default_bar(), .72)
            self.assertFalse(report_card.bar_unset())
            self.assertIn("'buffalo_l'", checkers.face_test())

    def test_auraface_is_chosen_by_the_setting(self):
        with env(FREEVIDEO_FACE_MODEL='AuraFace'):
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertTrue(report_card.face_root('auraface').endswith('face-models'))
            self.assertFalse(report_card.bar_unset())
            self.assertIn('auraface', checkers.face_test())
        with env(FREEVIDEO_FACE_MODEL='auraface', FREEVIDEO_FACE_BAR='0.55'):
            self.assertEqual(report_card.default_bar(), .55)
            self.assertFalse(report_card.bar_unset())

    def test_an_unknown_model_or_mark_falls_back(self):
        with env(FREEVIDEO_FACE_MODEL='other', FREEVIDEO_FACE_BAR='7'), mock.patch.object(report_card, 'saved_scale', return_value={}):
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertEqual(report_card.default_bar(), .647)

    def test_the_checker_is_told_which_model_and_where(self):
        seen = {}

        def run(command, input=None, **options):
            seen.update(__import__('json').loads(input))
            return mock.Mock(returncode=0, stdout='{"samples": []}', stderr='')
        with env(FREEVIDEO_FACE_MODEL='auraface'), mock.patch.object(report_card, 'face_python', lambda: 'python'), \
                mock.patch.object(report_card.subprocess, 'run', run):
            report_card.run_faces(Path('video.mp4'), [])
        self.assertEqual(seen['model'], 'auraface')
        self.assertTrue(seen['root'].endswith('face-models'))

    def test_the_face_script_still_parses(self):
        import ast
        ast.parse(Path(report_card.__file__).with_name('faces.py').read_text(encoding='utf-8'))


class Scale(unittest.TestCase):
    def test_the_new_mark_sits_where_the_old_one_does(self):
        pairs = [(old, .8 * old - .05) for old in (.4, .5, .6, .7, .72, .8, .85, .9, .65, .75)]
        result = face_scale.mark(pairs)
        self.assertAlmostEqual(result['mark'], .8 * .72 - .05, places=3)
        self.assertEqual((result['agree'], result['enough'], result['pairs']), (1., True, 10))

    def test_too_little_to_go_on(self):
        self.assertIsNone(face_scale.mark([(.7, .5), (.8, .6)]))
        self.assertIsNone(face_scale.mark([(.7, .5), (.7, .6), (.7, .4)]))
        self.assertFalse(face_scale.mark([(.6, .4), (.7, .5), (.8, .6)])['enough'])

    def test_takes_are_scored_with_both_models(self):
        def run(video, cards, model=None):
            score = .8 if model == 'buffalo_l' else .6
            return dict(refs={'Ann': ['a.png']}, samples=[dict(t=t, faces=[dict(name='Ann', score=score, box=[0, 0, 200, 200])]) for t in range(3)])
        with mock.patch.object(report_card, 'take_folder', lambda root, identity: Path('/takes') / identity), \
                mock.patch.object(report_card, 'cast_cards', lambda *a: [dict(name='Ann', pictures=['a.png'])] if a[2].name != 'bare' else []):
            found = face_scale.compare('/out', '/in', ['t1', 'bare'], run=run)
        self.assertEqual(found['rows'], [dict(take='t1', name='Ann', old=.8, new=.6)])
        self.assertEqual(found['skipped'][0]['take'], 'bare')
        self.assertIsNone(found['result'])


if __name__ == '__main__':
    unittest.main()


class SavedScale(unittest.TestCase):
    """face_scale.py saves how AuraFace scores sit against buffalo_l; every mark of the checks is then read through it."""

    def setUp(self):
        import tempfile
        self.folder = Path(tempfile.mkdtemp())
        self.file = self.folder / 'face-scale.json'
        self.patch = mock.patch.object(report_card, 'scale_file', return_value=self.file)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_without_a_saved_scale_auraface_uses_the_measured_one(self):
        with env():
            self.assertEqual(report_card.score_scale(), report_card.AURAFACE_SCALE)
            self.assertEqual(report_card.level(.3), .136)
        with env(FREEVIDEO_FACE_MODEL='buffalo_l'):
            self.assertEqual(report_card.score_scale(), (1.0, 0.0))
            self.assertEqual(report_card.gap(.13), .13)

    def test_a_saved_scale_picks_the_model_and_moves_every_mark(self):
        face_scale.save(dict(mark=.55, slope=.8, offset=-.026, pairs=20, agree=.9, enough=True))
        with env():
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertFalse(report_card.bar_unset())
            self.assertEqual(report_card.default_bar(), .55)                 # 0.8 * 0.72 - 0.026
            self.assertEqual(report_card.level(report_card.SAME_PERSON), .214)
            self.assertEqual(report_card.gap(report_card.CONVERSATION_DROP), .104)
        with env(FREEVIDEO_FACE_MODEL='buffalo_l'):                      # the setting still wins, and buffalo_l is unscaled
            self.assertEqual(report_card.default_bar(), .72)
            self.assertEqual(report_card.level(.5), .5)
        with env(FREEVIDEO_FACE_BAR='0.6'):
            self.assertEqual(report_card.default_bar(), .6)

    def test_a_broken_file_is_ignored(self):
        self.file.write_text('{"model": "auraface", "slope": "x"}', encoding='utf-8')
        with env():
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertEqual(report_card.default_bar(), .647)

    def test_recent_takes_are_those_with_scored_faces(self):
        import json
        import time
        for name, faces in (('a', [{'median': .7}]), ('b', [{'median': None}]), ('c', [{'median': .6}])):
            folder = self.folder / 'out' / 'FreeVideo' / '2026-12-03' / name
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'x')
            (folder / report_card.FILE).write_text(json.dumps({'faces': faces}), encoding='utf-8')
            time.sleep(.01)
        found = face_scale.recent(self.folder / 'out', 5)
        self.assertEqual([f.name for f in found], ['c', 'a'])
        self.assertEqual([f.name for f in face_scale.recent(self.folder / 'out', 1)], ['c'])
