"""A close shot of one person carries only the face close-up, not the full-length sheet (7 Dec 2026: nine chest-up
look tests came out knees-up with the sheet as a reference)."""
import unittest

from freevideo_engine.agent import drama
from freevideo_engine.agent.tests.test_cast_photos import card


def solo(framing):
    return dict(characters=dict(ann=dict(name='Ann', card='ann')),
                shots=[dict(id='s1', framing=framing, action='Ann waits.')])


class CloseFraming(unittest.TestCase):
    def files(self, framing, labels=('sheet', 'face', 'other', 'front', 'three_quarter')):
        film = solo(framing)
        found = drama.cast_references(film, film['shots'][0], dict(ann=card('ann', labels)))
        return [row.get('file') for row in found['references']]

    def test_close_and_chest_up_carry_only_the_face(self):
        for framing in ('close-up, head and shoulders', 'medium close-up, chest up', 'extreme close-up'):
            self.assertEqual(self.files(framing), ['ann-face.png'], framing)

    def test_wider_shots_keep_the_sheet(self):
        for framing in ('medium shot, waist up', 'wide shot', 'medium full shot, knees up', ''):
            self.assertEqual(self.files(framing), ['ann-sheet.png', 'ann-face.png'], framing)

    def test_a_card_without_a_face_keeps_the_sheet(self):
        self.assertEqual(self.files('close-up', ('sheet', 'front')), ['ann-sheet.png', 'ann-front.png'])


if __name__ == '__main__':
    unittest.main()
