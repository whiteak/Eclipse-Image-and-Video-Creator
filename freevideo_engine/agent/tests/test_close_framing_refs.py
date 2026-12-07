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

    def test_close_definition_drops_what_the_frame_cannot_show(self):
        film = solo('medium close-up, chest up')
        ann = dict(card('ann', ('sheet', 'face')), description='Caucasian woman, 170 cm, long dark hair, ruby earrings, '
                   'black lace-up mini dress, over-knee boots. Long coat. Black heels and sheer stockings.')
        found = drama.cast_references(film, film['shots'][0], dict(ann=ann))
        self.assertTrue(found['close'])
        self.assertIn('long dark hair, ruby earrings, black lace-up dress', found['prefix'])
        for word in ('170', 'boots', 'heels', 'stockings', 'mini'):
            self.assertNotIn(word, found['prefix'])
        wide = drama.cast_references(film, dict(film['shots'][0], framing='wide shot'), dict(ann=ann))
        self.assertIn('over-knee boots', wide['prefix'])
        self.assertFalse(wide.get('close'))

    def test_above_chest(self):
        self.assertEqual(drama.above_chest('Tall man, 185 cm. Black boots.'), None)
        self.assertEqual(drama.above_chest('Short grey hair, black suit, polished shoes'), 'Short grey hair, black suit')
        self.assertIsNone(drama.above_chest(None))

    def test_close_shot_with_a_picture_keeps_the_lora_path(self):
        film = solo('medium close-up, chest up')
        shot = dict(film['shots'][0], first=dict(file='chest.png'))
        found = drama.cast_references(film, shot, dict(ann=card('ann')))
        self.assertTrue(found.get('first_lora'))
        self.assertFalse(found['ensemble'])
        self.assertEqual(found['references'], [dict(file='ann-face.png', cast=dict(id='ann'))])
        self.assertIn('starts exactly on its opening frame', found['prefix'])

    def test_wide_shot_with_a_picture_stays_on_the_ensemble_model(self):
        film = solo('wide shot')
        shot = dict(film['shots'][0], first=dict(file='wide.png'))
        found = drama.cast_references(film, shot, dict(ann=card('ann')))
        self.assertTrue(found['ensemble'])
        self.assertFalse(found.get('first_lora'))


if __name__ == '__main__':
    unittest.main()
