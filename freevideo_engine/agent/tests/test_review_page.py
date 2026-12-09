"""The phone review page's address: python -m unittest freevideo_engine.agent.tests.test_review_page"""
import tempfile
import unittest
from pathlib import Path

from freevideo_engine import review_page


class Folder(unittest.TestCase):
    def test_the_page_loads_its_script_from_the_name_comfyui_serves(self):
        with tempfile.TemporaryDirectory() as root:
            real = Path(root) / 'checkout'
            (real / 'web').mkdir(parents=True)
            link = Path(root) / 'FreeVideo'
            try:
                link.symlink_to(real, target_is_directory=True)
            except OSError:
                self.skipTest('links are not allowed here')
            self.assertEqual(review_page.folder({'other': '/nowhere', 'FreeVideo': str(link / 'web')}, real), 'FreeVideo')
            self.assertEqual(review_page.folder({}, real), 'checkout')
        self.assertIn('src="/extensions/Free%20Video/review_page.js"', review_page.page('Free Video'))


if __name__ == '__main__':
    unittest.main()
