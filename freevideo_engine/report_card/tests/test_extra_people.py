"""A shot that names its only people is flagged when more faces than that are in the frame; a lip-sync offset at the
end of the searched range is not reported as an offset."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from freevideo_engine import report_card
from freevideo_engine.report_card import speech


def face(name, score, top, bottom):
    return dict(name=name, score=score, box=[100, top, 200, bottom])


class ExtraPeople(unittest.TestCase):
    def flags(self, samples, prompt='[Shot 1] x. James is the only person in the frame; the space around them is empty.'):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'prompt.txt').write_text(prompt, encoding='utf-8')
            return report_card.extra_people(folder, ['James'], samples)

    def test_a_second_copy_of_the_same_person(self):
        samples = [dict(t=float(t), faces=[face('James', .82, 100, 400), face('James', .55, 300, 360)]) for t in range(5)]
        flags = self.flags(samples)
        self.assertEqual(flags[0]['check'], 'people')
        self.assertIn('James is in the picture twice', flags[0]['text'])
        self.assertIn('people', report_card.PROBLEMS)

    def test_a_stranger_in_the_background(self):
        samples = [dict(t=float(t), faces=[face('James', .82, 100, 400), face('James', .1, 300, 360)]) for t in range(5)]
        self.assertIn('More people than the shot has', self.flags(samples)[0]['text'])

    def test_one_stray_face_a_speck_or_no_only_line_is_not_flagged(self):
        one = [dict(t=float(t), faces=[face('James', .8, 100, 400)] + ([face('James', .5, 300, 360)] if t == 2 else []))
               for t in range(6)]
        self.assertEqual(self.flags(one), [])
        specks = [dict(t=float(t), faces=[face('James', .8, 100, 400), face(None, None, 300, 312)]) for t in range(5)]
        self.assertEqual(self.flags(specks), [])
        pair = [dict(t=float(t), faces=[face('James', .8, 100, 400), face('James', .5, 300, 360)]) for t in range(5)]
        self.assertEqual(self.flags(pair, '[Shot 1] James walks through a crowd.'), [])


class LipLag(unittest.TestCase):
    def test_a_slope_without_a_peak_is_not_an_offset(self):
        rng = np.random.default_rng(3)
        voice = np.convolve(rng.random(140), np.ones(5) / 5, 'same')
        self.assertEqual(speech.lip_lag(list(voice[:-3]), list(voice[3:]))[0], -3)   # a real 3-frame offset is found
        self.assertEqual(speech.lip_lag(list(voice[3:]), list(voice[:-3]))[0], 3)
        ramp = list(np.linspace(0, 1, 120))
        self.assertIsNone(speech.lip_lag(ramp, list(np.linspace(0, 1, 120) ** 2)))    # best at the range's end




class FilmLook(unittest.TestCase):
    def test_off_unless_asked_for(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('FREEVIDEO_FILM_LOOK', None)
            self.assertFalse(report_card.film_look_on())
            os.environ['FREEVIDEO_FILM_LOOK'] = '1'
            self.assertTrue(report_card.film_look_on())

    def test_pose_answer_becomes_a_problem(self):
        from freevideo_engine.report_card import look
        request = look.questions(['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'], [], {}, 'Ava stands beside a sofa.')
        self.assertIn('Ava stands beside a sofa', request['questions'][-1]['text'])
        answers = [dict(text='{"counts": [1, 1, 1, 1]}'), dict(text='{"problems": []}'), dict(text='{"changes": []}'),
                   dict(text='{"posture_matches": false, "posture": [{"frame": 1, "what": "seated on the sofa, script says standing"}]}')]
        flags, _ = look.read_answers(request, answers, [3, 40, 80, 118], 24., [])
        self.assertEqual([f['check'] for f in flags], ['posture'])
        self.assertIn('posture', report_card.PROBLEMS)
        # A described posture without a stated mismatch is not a fault (it marked every shot of a film).
        answers[-1] = dict(text='{"posture": [{"frame": 1, "what": "standing"}]}')
        self.assertEqual(look.read_answers(request, answers, [3, 40, 80, 118], 24., [])[0], [])
        answers[-1] = dict(text='{"posture_matches": true, "posture": [{"frame": 1, "what": "standing"}]}')
        self.assertEqual(look.read_answers(request, answers, [3, 40, 80, 118], 24., [])[0], [])


class ReaderCount(unittest.TestCase):
    def test_a_copy_there_from_the_first_frame_is_still_one_too_many(self):
        from freevideo_engine.report_card import look
        request = look.questions(['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'], [], {})
        self.assertIn('second copy of the same person', request['questions'][0]['text'])
        answers = [dict(text='{"counts": [2, 2, 2, 2]}'), dict(text='{"problems": []}'), dict(text='{"changes": []}')]
        cards = [dict(name='James')]
        self.assertEqual(look.read_answers(request, answers, [3, 40, 80, 118], 24., cards)[0], [])       # as before
        flags, _ = look.read_answers(request, answers, [3, 40, 80, 118], 24., cards, only=1)
        self.assertEqual([f['check'] for f in flags], ['people'])


if __name__ == '__main__':
    unittest.main()


class TwiceWithinTheCount(unittest.TestCase):
    def test_the_same_person_twice_is_flagged_when_the_head_count_fits(self):
        import tempfile
        from pathlib import Path
        from freevideo_engine.report_card import extra_people
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'prompt.txt').write_text('Scarlett, James and the waiter are the only people in the frame.', encoding='utf-8')
            def face(name, score, x):
                return dict(name=name, score=score, box=[x, 100, x + 150, 300])
            # Two Scarletts and James, no waiter: three faces for three people.
            samples = [dict(t=t, faces=[face('Scarlett', .6, 0), face('Scarlett', .5, 400), face('James', .7, 800)]) for t in range(6)]
            flags = extra_people(folder, ['Scarlett', 'James'], samples)
            self.assertEqual(len(flags), 1)
            self.assertIn('Scarlett is in the picture twice', flags[0]['text'])
            fine = [dict(t=t, faces=[face('Scarlett', .6, 0), face('Scarlett', .1, 400), face('James', .7, 800)]) for t in range(6)]
            self.assertEqual(extra_people(folder, ['Scarlett', 'James'], fine), [])
