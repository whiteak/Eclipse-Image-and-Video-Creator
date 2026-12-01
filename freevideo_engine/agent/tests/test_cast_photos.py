"""'photos' mode: shots with several carded people carry the face, a second photo and the front view, not the sheet."""
import tempfile
import unittest
from pathlib import Path

from freevideo_engine.agent import drama


def card(identity, labels=('sheet', 'face', 'other', 'front', 'three_quarter')):
    return dict(id=identity, revision=1, name=identity.title(), description='tall', kind='character',
                images=[dict(label=label, media=dict(file='%s-%s.png' % (identity, label))) for label in labels])


def play(**more):
    return dict(characters=dict(ann=dict(name='Ann', card='ann'), bo=dict(name='Bo', card='bo')),
                shots=[dict(id='s1', cast=['ann', 'bo'], first=dict(file='frame.png'))], **more)


class Photos(unittest.TestCase):
    def files(self, film, cards=None):
        cards = cards or dict(ann=card('ann'), bo=card('bo'))
        found = drama.cast_references(film, film['shots'][0], cards)
        return [row.get('file') for row in found['references']], found

    def test_the_default_still_carries_the_sheet(self):
        files, found = self.files(play())
        self.assertEqual(files, ['frame.png', 'ann-sheet.png', 'ann-face.png', 'bo-sheet.png', 'bo-face.png'])
        self.assertFalse(found['photos'])

    def test_photos_carries_face_second_photo_and_front(self):
        files, found = self.files(play(cast_pictures='photos'))
        self.assertEqual(files, ['frame.png', 'ann-face.png', 'ann-other.png', 'ann-front.png',
                                 'bo-face.png', 'bo-other.png', 'bo-front.png'])
        self.assertTrue(found['photos'])
        self.assertIn('<Picture 2> to <Picture 4>', found['prefix'])
        self.assertIn('<Picture 5> to <Picture 7>', found['prefix'])

    def test_a_card_with_few_pictures_uses_what_it_has(self):
        self.assertEqual([m['file'] for m in drama.person_photos(card('ann', ('sheet', 'front')))], ['ann-front.png'])
        self.assertEqual([m['file'] for m in drama.person_photos(card('ann', ('face', 'three_quarter')))],
                         ['ann-face.png', 'ann-three_quarter.png'])

    def test_the_value_is_checked(self):
        self.assertIn('photos', drama.CAST_PICTURES)


class Neutral(unittest.TestCase):
    def test_first_frame_and_front_views_are_swapped_for_neutral_copies(self):
        from PIL import Image
        from freevideo_engine.agent.productions import Productions
        with tempfile.TemporaryDirectory() as root:
            for name in ('frame.png', 'ann-front.png', 'ann-face.png'):
                Image.new('RGB', (8, 8), (40, 10, 40)).save(Path(root) / name)

            class Port:
                input_root = root

            class Jobs:
                port = Port()
            director = Productions.__new__(Productions)
            director.jobs = Jobs()
            item = dict(media=dict(first=dict(file='frame.png'),
                                   references=[dict(file='frame.png'), dict(file='ann-face.png'), dict(file='ann-front.png'),
                                               dict(file='gone-front.png')]))
            cards = dict(ann=card('ann'), bo=dict(card('bo'), images=[dict(label='front', media=dict(file='gone-front.png'))]))
            director._neutral(item, dict(people=[dict(card='ann'), dict(card='bo')]), cards)
            files = [row['file'] for row in item['media']['references']]
            self.assertTrue(files[0].startswith('freevideo/ensemble/neutral-'))
            self.assertEqual(item['media']['first']['file'], files[0])
            self.assertEqual(files[1], 'ann-face.png')
            self.assertTrue(files[2].startswith('freevideo/ensemble/neutral-'))
            self.assertEqual(files[3], 'gone-front.png')      # not on disk: left as it was
            red, green, blue = Image.open(Path(root) / files[0]).getpixel((0, 0))
            self.assertLess(abs(red - green), 20)             # the plum cast in the dark is gone


if __name__ == '__main__':
    unittest.main()
