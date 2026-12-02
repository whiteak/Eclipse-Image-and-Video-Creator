"""A brand's end card is chosen to fit the film's shape."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from freevideo_engine import finish


def brand(root, shapes=None):
    folder = Path(root) / 'eclipse-brands' / 'acme'
    folder.mkdir(parents=True)
    Image.new('RGBA', (1080, 1920)).save(folder / 'card.png')
    preset = dict(name='Acme', card='card.png', logo=dict(frames=['f.png'], x=300, y=1090, width=480), saturation=.9)
    if shapes:
        for name, size in shapes.items():
            Image.new('RGBA', size).save(folder / name)
        preset['shapes'] = [dict(card=name, logo=dict(frames=['w.png'], x=100, y=50, width=300, base=size[0])) for name, size in shapes.items()]
    (folder / 'brand.json').write_text(json.dumps(preset), encoding='utf-8')
    return folder, preset


class Shaped(unittest.TestCase):
    def test_a_wide_film_gets_the_wide_card_and_its_logo(self):
        with tempfile.TemporaryDirectory() as root:
            folder, preset = brand(root, {'wide.png': (1920, 1080), 'square.png': (1080, 1080)})
            chosen, miss = finish.card_for(preset, folder, 1280, 720)
            self.assertEqual(chosen['card'], 'wide.png')
            self.assertEqual(chosen['logo']['base'], 1920)
            self.assertEqual(chosen['saturation'], .9)
            self.assertAlmostEqual(miss, 0, places=2)
            self.assertEqual(finish.card_for(preset, folder, 1000, 1000)[0]['card'], 'square.png')

    def test_a_tall_film_keeps_the_brands_own_card(self):
        with tempfile.TemporaryDirectory() as root:
            folder, preset = brand(root, {'wide.png': (1920, 1080)})
            chosen, miss = finish.card_for(preset, folder, 720, 1280)
            self.assertIs(chosen, preset)
            self.assertAlmostEqual(miss, 0, places=2)

    def test_a_shape_with_no_logo_shows_none(self):
        with tempfile.TemporaryDirectory() as root:
            folder, preset = brand(root, {'wide.png': (1920, 1080)})
            del preset['shapes'][0]['logo']
            self.assertNotIn('logo', finish.card_for(preset, folder, 1920, 1080)[0])

    def test_a_missing_shape_picture_is_passed_over(self):
        with tempfile.TemporaryDirectory() as root:
            folder, preset = brand(root)
            preset['shapes'] = [dict(card='gone.png')]
            self.assertIs(finish.card_for(preset, folder, 1920, 1080)[0], preset)

    def test_the_plan_is_told_when_no_card_fits(self):
        with tempfile.TemporaryDirectory() as root:
            brand(root)
            self.assertFalse(finish.card_fits(root, 'acme', '16:9'))
            self.assertTrue(finish.card_fits(root, 'acme', '9:16'))
            self.assertTrue(finish.card_fits(root, 'nobody', '16:9'))
        with tempfile.TemporaryDirectory() as root:
            brand(root, {'wide.png': (1920, 1080)})
            self.assertTrue(finish.card_fits(root, 'acme', '16:9'))


if __name__ == '__main__':
    unittest.main()


class Layers(unittest.TestCase):
    def test_layers_come_in_one_after_another(self):
        import numpy as np
        frame = np.zeros((40, 40, 3), np.uint8)
        card = np.zeros((40, 40, 4), np.uint8)
        first, second = card.copy(), card.copy()
        first[..., 0], first[..., 3] = 255, 255
        second[..., 1], second[..., 3] = 255, 255
        layers = [(first, 0.), (second, 1.)]
        early = finish.compose(frame, 10.15 + .8, 10., card, None, None, layers)
        late = finish.compose(frame, 10.15 + 2., 10., card, None, None, layers)
        self.assertEqual(tuple(early[0, 0]), (255, 0, 0))          # only the first layer is in
        self.assertEqual(tuple(late[0, 0]), (0, 255, 0))           # the second has covered it
        plain = finish.compose(frame, 12., 10., card, None, None)
        self.assertEqual(int(plain.max()), 0)                      # no layers: as before

    def test_a_shape_brings_its_own_layers(self):
        with tempfile.TemporaryDirectory() as root:
            folder, preset = brand(root, {'wide.png': (1920, 1080)})
            preset['layers'] = [dict(file='tall-1.png')]
            preset['shapes'][0]['layers'] = [dict(file='wide-1.png', delay=.3)]
            self.assertEqual(finish.card_for(preset, folder, 1920, 1080)[0]['layers'], [dict(file='wide-1.png', delay=.3)])
            del preset['shapes'][0]['layers']
            self.assertNotIn('layers', finish.card_for(preset, folder, 1920, 1080)[0])

    def test_a_card_a_few_pixels_short_is_drawn_out_to_the_edges(self):
        card = Image.new('RGBA', (100, 60))
        card.paste(Image.new('RGBA', (100, 56), (10, 5, 9, 200)), (0, 2))
        filled = finish._to_edges(card, 0, 2, 100, 56)
        self.assertEqual(filled.getpixel((50, 0)), (10, 5, 9, 200))
        self.assertEqual(filled.getpixel((50, 59)), (10, 5, 9, 200))
        far = Image.new('RGBA', (100, 60))
        self.assertIs(finish._to_edges(far, 30, 0, 40, 60), far)
