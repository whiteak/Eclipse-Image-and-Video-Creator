"""Continuity on films (spec 11, 11 Dec 2026): film order kept, cut-to-cut colour inside a scene, scene medians,
colour matched within scenes, and the film report's Continuity section."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine.agent import film_report, media
from freevideo_engine.report_card import continuity


def edge(warm=0., luma=100., sat=None):
    return dict(warm=warm, luma=luma, sat=sat)


class Order(unittest.TestCase):
    def test_given_order_kept(self):
        seen = []

        def fake_order(root, ids):
            return sorted(ids)
        with mock.patch.object(continuity, 'order', side_effect=fake_order) as order, \
                mock.patch.object(continuity, 'sample_frames', side_effect=lambda video, count: (_ for _ in ()).throw(StopIteration)):
            try:
                with tempfile.TemporaryDirectory() as folder, mock.patch('av.open') as opened:
                    opened.return_value.__enter__.return_value.streams.video = [mock.Mock(frames=2)]
                    with mock.patch('freevideo_engine.report_card.take_folder', side_effect=lambda r, i: seen.append(i) or Path(folder)):
                        continuity.check(folder, folder, ['b', 'a'])
            except ValueError:
                pass   # too short: only the order matters here
            order.assert_not_called()
        self.assertEqual(seen[0], 'b')


class CutFlags(unittest.TestCase):
    def test_same_scene_flags(self):
        shots = [dict(scene='kitchen', start=edge(), end=edge(warm=0)), dict(scene='kitchen', start=edge(warm=30), end=edge())]
        flags = continuity.cut_flags(shots)
        self.assertEqual([(f['check'], f['shot']) for f in flags], [('cut_colour', 2)])
        self.assertIn('warmer', flags[0]['text'])

    def test_scene_change_no_flag(self):
        shots = [dict(scene='kitchen', start=edge(), end=edge()), dict(scene='street', start=edge(warm=30, luma=20), end=edge())]
        self.assertEqual(continuity.cut_flags(shots), [])


class SceneMedian(unittest.TestCase):
    def test_dark_and_bright_scenes(self):
        shots = [dict(sat=None, luma=40., scene='night') for _ in range(3)] + [dict(sat=None, luma=150., scene='day') for _ in range(3)]
        self.assertEqual(continuity.colour_flags(shots), [])
        # Without scenes the same film is flagged, as before.
        self.assertTrue(continuity.colour_flags([dict(s, scene=None) for s in shots]))


class SceneGains(unittest.TestCase):
    def test_night_scene_keeps_its_colour(self):
        means = [(40, 40, 70), (150, 140, 120), (130, 120, 110)]
        gains = media.scene_gains(means, ['night', 'day', 'day'], media.colour_gains, (1., 1., 1.))
        self.assertEqual(gains[0], (1., 1., 1.))
        self.assertEqual(gains[1], (1., 1., 1.))      # the first day shot is the target
        self.assertNotEqual(gains[2], (1., 1., 1.))

    def test_no_groups_is_film_wide(self):
        means = [(40, 40, 70), (150, 140, 120), (130, 120, 110)]
        self.assertEqual(media.scene_gains(means, None, media.colour_gains, (1., 1., 1.)), media.colour_gains(means))


class Report(unittest.TestCase):
    def test_continuity_section(self):
        found = dict(flags=[dict(check='crossed_line', shot=3, text='Cut 2 to 3 crosses the line: Ada and Ben swap sides.')], notes=[])
        html = film_report.page('Film', [], found)
        self.assertIn('<h2>Continuity</h2>', html)
        self.assertIn('Cut 2 to 3 crosses the line', html)
        self.assertNotIn('Continuity', film_report.page('Film', []))


if __name__ == '__main__':
    unittest.main()
