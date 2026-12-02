import unittest

from freevideo_engine.report_card import picture_findings


def face(name, score, top=100, tall=200, x=100):
    return dict(name=name, score=score, box=[x, top, x + 150, top + tall])


CARDS = [dict(name='James', pictures=['j.png'], bar=.72), dict(name='Ava', pictures=['a.png'], bar=.72)]


def found(*faces, people=2, cards=CARDS):
    return picture_findings(dict(height=1472, samples=[dict(t=0, faces=list(faces))]), cards, people)


class PictureCheck(unittest.TestCase):
    def test_good_picture_has_scores_and_no_warning(self):
        result = found(face('James', .78), face('Ava', .8, x=600))
        self.assertEqual(result['warnings'], [])
        self.assertEqual([(r['name'], r['score']) for r in result['faces']], [('James', .78), ('Ava', .8)])

    def test_low_face_warns_with_the_score(self):
        result = found(face('James', .55), face('Ava', .8, x=600))
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('James', result['warnings'][0])
        self.assertIn('0.55', result['warnings'][0])

    def test_small_face_is_not_judged(self):
        result = found(face('James', .5, tall=50), face('Ava', .8, x=600))
        self.assertEqual(result['warnings'], [])
        self.assertTrue(result['faces'][0]['small'])

    def test_same_person_twice(self):
        result = found(face('James', .78), face('James', .6, x=900), face('Ava', .8, x=600))
        self.assertEqual(result['warnings'], ['James is in the picture twice.'])

    def test_extra_face(self):
        result = found(face('James', .78), face('Ava', .8, x=600), face('Ava', .1, x=1000))
        self.assertEqual(result['warnings'], ['3 faces in the picture, but the shot has 2 people.'])

    def test_face_that_is_nobody(self):
        result = found(face('James', .78), face('Ava', .1, x=600))
        self.assertEqual(result['warnings'], ['No face in the picture looks like Ava.'])

    def test_person_facing_away_is_not_a_warning(self):
        result = found(face('James', .78))
        self.assertEqual(result['warnings'], [])

    def test_no_faces(self):
        self.assertEqual(found()['warnings'], [])
        self.assertEqual(picture_findings(dict(samples=[]), CARDS, 2)['warnings'], [])


if __name__ == '__main__':
    unittest.main()


class Routes(unittest.TestCase):
    def test_storyboard_still_registers_its_routes(self):
        # The picture check was first merged with `def register():` lost from the module (2 Dec 2026).
        from freevideo_engine import storyboard
        self.assertTrue(callable(storyboard.register))
        self.assertTrue(callable(storyboard.check_kept))
