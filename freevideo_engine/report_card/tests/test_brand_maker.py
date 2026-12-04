"""A brand preset made from the page: python -m unittest freevideo_engine.report_card.tests.test_brand_maker"""
import io
import json
import tempfile
import unittest
from pathlib import Path

from freevideo_engine import finish as fin


def png(size=(1080, 1920)):
    from PIL import Image
    data = io.BytesIO()
    Image.new('RGB', size, (20, 20, 30)).save(data, 'PNG')
    return data.getvalue()


class BrandMaker(unittest.TestCase):
    def test_makes_a_preset_the_finisher_lists_and_reads(self):
        with tempfile.TemporaryDirectory() as root:
            made = fin.make_brand(root, 'My Shop!', png(), png((1920, 1080)), b'ID3fake', '.MP3', '  Made with AI. ')
            self.assertEqual(made, dict(id='my-shop', name='My Shop!'))
            folder, preset = fin.brand(root, 'my-shop')
            self.assertEqual(preset['card'], 'card.png')
            self.assertEqual(preset['shapes'], [dict(card='card-2.png')])
            self.assertEqual(preset['music'], 'music.mp3')
            self.assertEqual(preset['compliance'], 'Made with AI.')
            self.assertEqual((preset['saturation'], preset['grain'], preset['outro']), (.82, 5, True))
            self.assertTrue((folder / 'card-2.png').is_file() and (folder / 'music.mp3').is_file())
            self.assertEqual(fin.brands(root), [dict(id='my-shop', name='My Shop!', logo='eclipse-brands/my-shop/card.png')])
            # card_for picks the wide card for a wide film
            chosen, _ = fin.card_for(preset, folder, 1920, 1080)
            self.assertEqual(chosen['card'], 'card-2.png')
            again = fin.make_brand(root, 'My Shop', png(), look=False)
            self.assertEqual(again['id'], 'my-shop-2')
            self.assertNotIn('saturation', json.loads((Path(root) / 'eclipse-brands' / 'my-shop-2' / 'brand.json').read_text()))

    def test_remove_keeps_the_folder_aside(self):
        with tempfile.TemporaryDirectory() as root:
            fin.make_brand(root, 'Gone', png())
            result = fin.remove_brand(root, 'gone')
            self.assertEqual(fin.brands(root), [])
            self.assertTrue((Path(result['kept']) / 'brand.json').is_file())
            for bad in ('gone', '../x', ''):
                with self.assertRaises(ValueError):
                    fin.remove_brand(root, bad)

    def test_refuses_bad_input(self):
        with tempfile.TemporaryDirectory() as root:
            for args in (('', png()), ('A', None), ('A', b'not a picture'), ('A', png((32, 32)))):
                with self.assertRaises(ValueError):
                    fin.make_brand(root, *args)
            with self.assertRaises(ValueError):
                fin.make_brand(root, 'A', png(), music=b'x', music_ext='.exe')
            self.assertFalse((Path(root) / 'eclipse-brands' / 'a').exists())


if __name__ == '__main__':
    unittest.main()
