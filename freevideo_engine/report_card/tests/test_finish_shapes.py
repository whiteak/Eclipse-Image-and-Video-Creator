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
