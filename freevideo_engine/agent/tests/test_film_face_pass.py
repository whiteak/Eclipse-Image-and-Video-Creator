import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from freevideo_engine.agent.productions import Productions


def owner(face):
    port = SimpleNamespace(output_root='o', input_root='i', face_pass=face)
    return SimpleNamespace(jobs=SimpleNamespace(port=port, cpu=threading.Lock()))


class FilmFacePass(unittest.TestCase):
    def test_a_take_failed_only_on_a_face_is_redrawn_and_checked_again(self):
        face = mock.Mock(return_value='Faces redrawn from the card photos: Ann 0.69 to 0.77')
        result = dict(problems=["Ann's face 0.69, under 0.75"], notes=["Bob's face 0.80", 'sound fine'], ok=False)
        with mock.patch('freevideo_engine.report_card.for_take', return_value=([], ["Ann's face 0.77", "Bob's face 0.80"])), \
                mock.patch.dict('os.environ', {}, clear=True):
            out = Productions._face_pass(owner(face), 'lib', result, [])
        face.assert_called_once_with('lib')
        self.assertTrue(out['ok'])
        self.assertEqual(out['problems'], [])
        self.assertEqual(out['notes'], ['sound fine', "Ann's face 0.77", "Bob's face 0.80",
                                        'Faces redrawn from the card photos: Ann 0.69 to 0.77'])

    def test_other_problems_or_the_switch_leave_the_take_to_the_judge(self):
        face = mock.Mock(return_value='note')
        mixed = dict(problems=["Ann's face 0.69, under 0.75", 'the take is too short'], notes=[], ok=False)
        self.assertIs(Productions._face_pass(owner(face), 'lib', mixed, []), mixed)
        only = dict(problems=["Ann's face 0.69, under 0.75"], notes=[], ok=False)
        with mock.patch.dict('os.environ', {'FREEVIDEO_FILM_FACE_PASS': '0'}):
            self.assertIs(Productions._face_pass(owner(face), 'lib', only, []), only)
        face.assert_not_called()

    def test_a_failed_pass_is_said_and_the_take_judged_as_filmed(self):
        face = mock.Mock(side_effect=RuntimeError('queue down'))
        only = dict(problems=["Ann's face 0.69, under 0.75"], notes=[], ok=False)
        with mock.patch.dict('os.environ', {}, clear=True):
            out = Productions._face_pass(owner(face), 'lib', only, [])
        self.assertFalse(out['ok'])
        self.assertEqual(out['notes'], ['Face pass could not run (RuntimeError)'])


if __name__ == '__main__':
    unittest.main()
