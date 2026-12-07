import tempfile
import unittest
import os
from unittest import mock
from pathlib import Path

from freevideo_engine import report_card as rc


# These marks were set on buffalo_l's scale; AuraFace (the default) reads them through report_card.AURAFACE_SCALE.
_PIN = mock.patch.dict(os.environ, {'FREEVIDEO_FACE_MODEL': 'buffalo_l'})


def setUpModule():
    _PIN.start()


def tearDownModule():
    _PIN.stop()


def track(score, look, n=20):
    return [dict(t=i / 4, score=score, look=look) for i in range(n)]


class ConversationBar(unittest.TestCase):
    card = dict(name='Ann', bar=.72)

    def test_a_turned_face_in_a_conversation_is_judged_lower(self):
        face = rc.face_summary(self.card, track(.60, .45), talking=True)
        self.assertTrue(face['passed'])
        self.assertEqual(face['bar'], .59)
        self.assertIn('turned toward the other person', face['text'])

    def test_a_face_still_on_the_camera_or_outside_a_conversation_keeps_the_bar(self):
        self.assertFalse(rc.face_summary(self.card, track(.60, .05), talking=True)['passed'])
        self.assertFalse(rc.face_summary(self.card, track(.60, .45))['passed'])

    def test_a_conversation_is_read_from_the_prompt(self):
        with tempfile.TemporaryDirectory() as root:
            prompt = Path(root) / 'prompt.txt'
            self.assertFalse(rc.conversation(root))
            prompt.write_text('They sit, faces toward each other. <d>[English] look toward the others</d>', encoding='utf-8')
            self.assertTrue(rc.conversation(root))
            prompt.write_text('Ann and Bob talk to each other, not to the camera: whoever speaks...', encoding='utf-8')
            self.assertTrue(rc.conversation(root))
            prompt.write_text('She looks into the camera. <d>[English] turn toward each other</d>', encoding='utf-8')
            self.assertFalse(rc.conversation(root))


if __name__ == '__main__':
    unittest.main()


class FarTurn(unittest.TestCase):
    def test_a_head_turned_past_three_quarter_is_judged_at_the_far_bar(self):
        face = rc.face_summary(dict(name='Ann', bar=.72), track(.52, 1.8), talking=True)
        self.assertEqual(face['bar'], .50)
        self.assertTrue(face['passed'])
        self.assertIn('past three-quarter', face['text'])
        self.assertFalse(rc.face_summary(dict(name='Ann', bar=.72), track(.47, 1.8), talking=True)['passed'])


class TurnShown(unittest.TestCase):
    def test_the_face_row_carries_its_turn(self):
        self.assertEqual(rc.face_summary(dict(name='Ann', bar=.72), track(.8, -1.6))['turn'], 1.6)
