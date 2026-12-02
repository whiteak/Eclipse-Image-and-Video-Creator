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
        # Its score is not held against it, but a face this small is warned about: video does not hold it.
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn("James's face is small here (3%", result['warnings'][0])
        self.assertTrue(result['faces'][0]['small'])

    def test_a_face_that_scores_well_but_is_small_warns(self):
        # The doorway picture: Scarlett 0.73 in a face 7% of the height, then 0.19-0.23 in every take.
        result = found(face('James', .78, tall=100), face('Ava', .8, x=600))
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn('small', result['warnings'][0])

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


class Reader(unittest.TestCase):
    def setUp(self):
        from freevideo_engine.report_card import look
        self.look = look
        self.cards = [dict(id='c1', name='James', description='black suit, white shirt')]

    def test_questions_cover_people_hands_placing_clothes_pose(self):
        request, kinds = self.look.picture_questions('freevideo/storyboard/a.png', self.cards, {}, 'James sits at the table.')
        self.assertEqual(kinds, ['people', 'hands', 'placing', 'wardrobe:James', 'posture', 'props'])
        self.assertEqual(len(request['questions']), 6)
        self.assertIn('black suit', request['questions'][3]['text'])
        self.assertTrue(all(q['images'][0]['file'].endswith('a.png') for q in request['questions']))

    def test_answers_become_warnings(self):
        kinds = ['people', 'hands', 'placing', 'wardrobe:James', 'posture']
        answers = [dict(text='{"count": 3}'), dict(text='{"problems": ["six fingers on the left hand"]}'),
                   dict(text='{"problems": []}'), dict(text='{"problems": [{"what": "shirt is blue"}]}'), dict(text='not json')]
        flags = self.look.read_picture_answers(kinds, answers, people=2)
        self.assertEqual([f['check'] for f in flags], ['people', 'hands', 'wardrobe'])
        self.assertEqual(flags[0]['text'], '3 people in the picture, but the shot has 2.')
        self.assertEqual(flags[2]['text'], 'Clothes (James): shirt is blue')

    def test_only_faults_are_listed_and_none_is_cut_mid_word(self):
        long = 'Scarlett is standing behind the table while the script says she sits at it, ' * 4
        answers = [dict(text='{"matches": false, "problems": ["James is seated as the script says", %r]}' % long).copy(),
                   dict(text='{"matches": false, "problems": ["James and Scarlett each hold a menu, but only the waiter carries menus"]}'),
                   dict(text='{"matches": true, "problems": ["everyone holds what the script says"]}')]
        answers[0]['text'] = answers[0]['text'].replace("'", '"')
        flags = self.look.read_picture_answers(['posture', 'props', 'props'], answers)
        self.assertEqual([f['check'] for f in flags], ['posture', 'props'])
        self.assertTrue(flags[0]['text'].startswith('Pose: Scarlett is standing'))
        self.assertTrue(flags[0]['text'].endswith('…'))
        self.assertLess(len(flags[0]['text']), 240)
        self.assertTrue(flags[1]['text'].startswith('Things held: James and Scarlett each hold a menu'))

    def test_right_picture_has_no_warnings(self):
        answers = [dict(text='{"count": 2}')] + [dict(text='{"problems": []}')] * 2
        self.assertEqual(self.look.read_picture_answers(['people', 'hands', 'placing'], answers, people=2), [])


class AnyPicture(unittest.TestCase):
    def test_only_cast_members_in_the_picture_are_listed(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from freevideo_engine import report_card
        result = dict(height=1472, samples=[dict(t=0, faces=[face('James', .6), face(None, 0., x=600)])])
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            (store / 'c1.json').write_text('{}')
            with mock.patch.object(report_card, 'cast_cards', return_value=CARDS), \
                    mock.patch.object(report_card, 'run_faces', return_value=result):
                found_ = report_card.check_any_picture(folder, folder, Path(folder) / 'a.png')
        self.assertEqual([r['name'] for r in found_['faces']], ['James'])
        self.assertEqual(found_['count'], 2)
        self.assertEqual(len(found_['warnings']), 1)
        self.assertIn('0.60', found_['warnings'][0])
        self.assertFalse(any('Ava' in w for w in found_['warnings']))
