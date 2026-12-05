import unittest

import numpy as np

from freevideo_engine.export_pack import SHAPES, shape


class ShapeTest(unittest.TestCase):
    def test_sizes_and_face_crop(self):
        frame = np.zeros((1472, 832, 3), np.uint8)
        frame[:, 700:] = 255                      # a bright strip on the right, where the "faces" are
        for name, size in SHAPES.items():
            self.assertEqual(shape(frame, size, 760).shape, (size[1], size[0], 3), name)
        wide = np.zeros((832, 1472, 3), np.uint8)
        wide[:, 1300:] = 255
        tall = shape(wide, SHAPES['9x16'], 1460)    # centre past the edge: the crop stays inside the frame
        self.assertGreater(tall[:, -1].mean(), 250)

    def test_square_from_portrait_crops_on_faces(self):
        frame = np.zeros((1472, 832, 3), np.uint8)
        frame[300:400] = 255                         # faces near the top
        square = shape(frame, SHAPES['1x1'], 416, 350)
        self.assertGreater(square[:, :20].mean(), 20)  # no blurred side bars: the picture fills the width
        rows = square.mean(axis=(1, 2))
        self.assertLess(abs(int(rows.argmax()) - 1080 / 3), 80)   # faces sit in the upper third

    def test_wide_keeps_whole_picture(self):
        frame = np.full((1472, 832, 3), 200, np.uint8)
        wide = shape(frame, SHAPES['16x9'], 416)
        self.assertGreater(wide[:, 960].mean(), 190)   # the picture itself in the middle
        self.assertLess(wide[:, 20].mean(), 120)       # darkened blur at the sides


class CaptionTest(unittest.TestCase):
    def test_cues_break_at_pauses_full_stops_and_length(self):
        from freevideo_engine.export_pack import cues, srt
        words = [dict(text=w, start=i * .3, end=i * .3 + .25) for i, w in enumerate('Hi there. I have been looking forward to this all week'.split())]
        words += [dict(text='Tonight', start=10., end=10.4)]
        rows = cues(words)
        self.assertEqual([r[2] for r in rows], ['Hi there.', 'I have been looking forward to this', 'all week', 'Tonight'])
        text = srt(rows)
        self.assertTrue(text.startswith('1\n00:00:00,000 --> 00:00:00,550\nHi there.\n\n2\n'))
        self.assertIn('00:00:10,000 --> 00:00:10,400', text)
        self.assertEqual(cues([]), [])

    def test_a_film_is_shaped_without_holding_every_frame(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from freevideo_engine import export_pack
        from freevideo_engine.report_card.tests.test_join_sound import clip
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / 'film.mp4'
            clip(video, .2, frames=24, size=(160, 90))
            with mock.patch.object(export_pack, 'face_centres', lambda v, fps, count, w, h: (np.full(count, w / 2), np.full(count, h / 3))):
                made = export_pack.export(video, Path(folder) / 'pack', shapes=('9x16', '16x9'))
            self.assertEqual([Path(p).name for p in made], ['film-9x16.mp4', 'film-16x9.mp4'])
            import av
            with av.open(made[0]) as c:
                s = c.streams.video[0]
                self.assertEqual((s.codec_context.width, s.codec_context.height, sum(1 for _ in c.decode(s))), (1080, 1920, 24))


if __name__ == '__main__':
    unittest.main()
