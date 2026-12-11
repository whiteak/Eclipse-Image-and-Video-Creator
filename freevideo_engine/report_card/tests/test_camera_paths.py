import unittest

import numpy as np
from PIL import Image

import hashlib
import tempfile
from pathlib import Path
from unittest import mock

from freevideo_engine import camera_paths
from freevideo_engine.camera_paths import PRESETS, frames

W, H = 120, 160


def scene():
    """Vertical stripes (far, depth 0) with a bright square in the middle (near, depth 1)."""
    rgb = np.zeros((H, W, 3), np.uint8)
    rgb[:, ::8] = 200
    depth = np.zeros((H, W), np.float32)
    rgb[60:100, 40:80] = 255
    depth[60:100, 40:80] = 1
    return Image.fromarray(rgb), depth


def square(frame):
    """Left edge x and width of the bright square (rows 70-90 only, where the square fills the middle)."""
    row = np.asarray(frame, np.float32)[80, :, 1]
    cols = np.where(row > 240)[0]
    runs = np.split(cols, np.where(np.diff(cols) > 1)[0] + 1)
    run = max(runs, key=len)
    return run[0], len(run)


def stripe_x(frame, near_x):
    """x of the stripe nearest near_x on row 20 (background only)."""
    row = np.asarray(frame, np.float32)[20, :, 1]
    peaks = [x for x in range(1, W - 1) if row[x] > 100 and row[x] >= row[x - 1] and row[x] >= row[x + 1]]
    return min(peaks, key=lambda x: abs(x - near_x))


class CameraPathsTest(unittest.TestCase):
    def test_every_preset_moves(self):
        rng = np.random.default_rng(1)
        image = Image.fromarray(rng.integers(0, 255, (300, 170, 3), dtype=np.uint8))
        for preset in PRESETS:
            clip = [np.asarray(f, np.float32) for f in frames(image, preset, (85, 150), 12)]
            self.assertEqual(clip[0].shape, (150, 85, 3), preset)
            self.assertGreater(np.abs(clip[0] - clip[-1]).mean(), 5, preset)   # the first and last views differ

    def test_unknown(self):
        with self.assertRaises(ValueError):
            list(frames(Image.new('RGB', (10, 10)), 'barrel_roll', (10, 10), 2))


class DepthTest(unittest.TestCase):
    def test_push_in_grows_near_more(self):
        image, depth = scene()
        clip = list(frames(image, 'push_in', (W, H), 8, depth))
        grow_square = square(clip[-1])[1] / square(clip[0])[1]
        start = np.asarray(clip[0], np.float32)[20, :, 1]
        end = np.asarray(clip[-1], np.float32)[20, :, 1]
        count = lambda row: int(((row[1:] > 100) & (row[:-1] <= 100)).sum())
        grow_stripes = count(start) / max(1, count(end))   # fewer stripes across the frame = bigger spacing
        self.assertGreater(grow_square, grow_stripes)

    def test_pan_moves_near_more(self):
        image, depth = scene()
        clip = list(frames(image, 'pan_right', (W, H), 8, depth))
        moved_square = abs(square(clip[-1])[0] - square(clip[0])[0])
        x0 = stripe_x(clip[0], W // 2)
        moved_stripe = min(abs(stripe_x(clip[-1], x0) - x0), 8 - abs(stripe_x(clip[-1], x0) - x0))
        self.assertGreater(moved_square, moved_stripe + 2)

    def test_orbit_moves_square_against_stripes(self):
        image, depth = scene()
        real = list(frames(image, 'orbit_left', (W, H), 8, depth))
        self.assertGreater(abs(square(real[-1])[0] - square(real[0])[0]), 2)

    def test_flat_unchanged(self):
        rng = np.random.default_rng(2)
        image = Image.fromarray(rng.integers(0, 255, (300, 170, 3), dtype=np.uint8))
        # Checksums of the flat frames as main (93b2169) makes them.
        for preset in PRESETS:
            digest = hashlib.sha256(b''.join(np.asarray(f).tobytes() for f in frames(image, preset, (85, 150), 6))).hexdigest()
            self.assertEqual(digest, FLAT[preset], preset)

    def test_depth_of_missing_model(self):
        with mock.patch('freevideo_engine.depth_reference.convert', side_effect=FileNotFoundError('Depth model not downloaded')):
            self.assertIsNone(camera_paths.depth_of('x.png', (W, H)))

    def test_still_never_downloads(self):
        from freevideo_engine import depth_reference
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(depth_reference, 'ensure_weights') as download:
            with self.assertRaisesRegex(FileNotFoundError, 'Depth model not downloaded'):
                depth_reference.convert(Path(folder) / 'open.png', root=folder, mode='still')
            download.assert_not_called()

    def test_guide_key_and_info(self):
        try:
            import av  # noqa: F401
        except ImportError:
            self.skipTest('av not installed')
        image, depth = scene()
        with tempfile.TemporaryDirectory() as folder:
            image.save(Path(folder) / 'open.png')
            with mock.patch.object(camera_paths, 'depth_of', return_value=None):
                flat = camera_paths.guide(folder, 'open.png', 'push_in', .25, W, H)
            with mock.patch.object(camera_paths, 'depth_of', return_value=depth):
                deep = camera_paths.guide(folder, 'open.png', 'push_in', .25, W, H)
            self.assertNotEqual(flat, deep)
            self.assertEqual(camera_paths.guide_info(folder, flat), dict(depth_source='guess'))
            self.assertEqual(camera_paths.guide_info(folder, deep), dict(depth_source='model'))


FLAT = {
    'push_in': '350856944664981c2823e6075edc0f516bc08bac723a5b722c4d0760ac4ab204',
    'pull_out': '26c568ae40f32917acf1d5b0ef0845d46c206c7a2a6165bf6c5268eed400a874',
    'pan_left': '82fb40f226f468d4cbfae23f4a86c27448b0cbbdb415ba5efe7d275cc70e1c46',
    'pan_right': 'cc9dc068b22353b29c1551f0fa516670067f3b2ab9e22c75ab27ca2142f0a7c5',
    'crane_up': '841415f145b7e18189df75fb37ab3bfc322431351a0b13d10cf01afe9f7e1269',
    'crane_down': '9e8fe8ec81198e37ac118a1b7e935e577b7556550b5359cf9b5b4be040a434a6',
    'orbit_left': 'acdb7ff56b2366debd7609ed65964a0db9c70b120b9f74fa1a3bc86859914ffd',
    'orbit_right': '88a95e54089b3823f838a6987b882bc07e3b1ec4f2a495c249e12049482ca051',
}


if __name__ == '__main__':
    unittest.main()
