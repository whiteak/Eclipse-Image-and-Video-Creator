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
    def test_the_default_is_unchanged(self):
        with env():
            self.assertEqual(report_card.face_model(), 'buffalo_l')
            self.assertIsNone(report_card.face_root('buffalo_l'))
            self.assertEqual(report_card.default_bar(), .72)
            self.assertFalse(report_card.bar_unset())
            self.assertIn("'buffalo_l'", checkers.face_test())

    def test_auraface_is_chosen_by_the_setting_and_says_when_its_mark_is_missing(self):
        with env(FREEVIDEO_FACE_MODEL='AuraFace'):
            self.assertEqual(report_card.face_model(), 'auraface')
            self.assertTrue(report_card.face_root('auraface').endswith('face-models'))
            self.assertTrue(report_card.bar_unset())
            self.assertIn('auraface', checkers.face_test())
        with env(FREEVIDEO_FACE_MODEL='auraface', FREEVIDEO_FACE_BAR='0.55'):
            self.assertEqual(report_card.default_bar(), .55)
            self.assertFalse(report_card.bar_unset())

    def test_an_unknown_model_or_mark_falls_back(self):
        with env(FREEVIDEO_FACE_MODEL='other', FREEVIDEO_FACE_BAR='7'):
            self.assertEqual(report_card.face_model(), 'buffalo_l')
            self.assertEqual(report_card.default_bar(), .72)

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
