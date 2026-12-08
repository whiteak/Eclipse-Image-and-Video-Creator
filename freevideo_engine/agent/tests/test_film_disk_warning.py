"""Check says when the output folder's drive has less room than the film can need."""
import unittest

from freevideo_engine.agent import film_warnings


class DiskWarningTest(unittest.TestCase):
    def play(self, shots, master=None):
        return dict(shots=[dict(id='s%d' % i) for i in range(shots)], **({'master': master} if master else {}))

    def test_room_enough_says_nothing(self):
        self.assertIsNone(film_warnings.disk_warning(self.play(10), 50e9))

    def test_short_of_room_says_how_much(self):
        text = film_warnings.disk_warning(self.play(10), 5e9)
        self.assertIn('Only 5.0 GB is free', text)
        self.assertIn('about 8 GB', text)

    def test_4k_master_needs_more(self):
        self.assertIsNone(film_warnings.disk_warning(self.play(10), 9e9))
        self.assertIn('about 14 GB', film_warnings.disk_warning(self.play(10, '4k'), 9e9))

    def test_unknown_room_says_nothing(self):
        self.assertIsNone(film_warnings.disk_warning(self.play(10), None))


if __name__ == '__main__':
    unittest.main()
