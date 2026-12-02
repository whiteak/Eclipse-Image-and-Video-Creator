"""Sound of a joined film: python -m unittest freevideo_engine.report_card.tests.test_join_sound"""
import math
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

from freevideo_engine.agent import media


def clip(path, level, frames=48, size=(64, 36)):
    """A two-second clip whose sound is a steady tone at `level`."""
    import av
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('libx264', rate=24)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], 'yuv420p'
        sound = out.add_stream('aac', rate=48000, layout='stereo')
        for i in range(frames):
            frame = av.VideoFrame.from_ndarray(np.full((size[1], size[0], 3), 90, np.uint8), format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
        samples = int(frames / 24 * 48000)
        for start in range(0, samples, 1024):
            n = min(1024, samples - start)
            chunk = (np.sin(np.arange(start, start + n) / 8.)[None, :].repeat(2, 0) * level).astype(np.float32)
            piece = av.AudioFrame.from_ndarray(chunk, format='fltp', layout='stereo')
            piece.sample_rate, piece.pts, piece.time_base = 48000, start, Fraction(1, 48000)
            for packet in sound.encode(piece):
                out.mux(packet)
        for packet in sound.encode():
            out.mux(packet)


def sound_of(path):
    import av
    with av.open(str(path)) as container:
        return np.concatenate([f.to_ndarray() for f in container.decode(container.streams.audio[0])], axis=1)


def rms_db(samples):
    return 20 * math.log10(max(float(np.sqrt(np.mean(np.square(samples)))), 1e-9))


class Gains(unittest.TestCase):
    def test_loud_clips_meet_and_quiet_ones_are_left(self):
        self.assertEqual(media.sound_gains([-20., -16., -18.]), [2., -2., 0.])
        # A shot of room tone (far below the speaking shots) keeps its level.
        self.assertEqual(media.sound_gains([-18., -40., -14.]), [2., 0., -2.])
        self.assertEqual(media.sound_gains([-18., -math.inf, -18.]), [0., 0., 0.])
        self.assertEqual(media.sound_gains([-30., -14.]), [0., 0.])      # one loud clip: nothing to match it to
        self.assertEqual(media.sound_gains([-12.]), [0.])
        self.assertEqual(media.sound_gains([]), [])
        self.assertEqual(media.sound_gains([-10., -17.]), [-3.5, 3.5])
        self.assertEqual(media.sound_gains([-10., -17.9], limit=2.), [-2., 2.])


class Speaking(unittest.TestCase):
    def test_room_tone_goes_under_the_dialogue_and_a_near_silent_shot_comes_up(self):
        # A film's first run: an opening at -40, two loud street shots at -10, lines at -13 to -19.
        gains = media.sound_gains([-40., -10., -10., -13., -16., -19.], speaking=[False, False, False, True, True, True])
        self.assertEqual(gains[3:], [-3., 0., 3.])                 # lines meet at -16
        self.assertEqual(gains[1:3], [-12., -12.])                 # street sound ends 6 under the lines
        self.assertEqual(gains[0], 14.)                            # the opening is lifted to 10 under them
        self.assertEqual(media.sound_gains([-24., -16., -16.], speaking=[False, True, True]), [0., 0., 0.])   # already in place

    def test_limits_and_silence(self):
        gains = media.sound_gains([-70., -16., -math.inf, -30.], speaking=[False, True, False, True])
        self.assertEqual(gains[0], 15.)                            # never more than AMBIENT_LIMIT
        self.assertEqual(gains[2], 0.)
        self.assertEqual(gains[1], -6.)                            # lines to their middle (-23), 6 dB at most
        self.assertEqual(gains[3], 6.)

    def test_no_speaking_clip_falls_back_to_the_plain_rule(self):
        self.assertEqual(media.sound_gains([-20., -16., -18.], speaking=[False, False, False]), [2., -2., 0.])
        self.assertEqual(media.sound_gains([-20., -16., -18.], speaking=[True]), [2., -2., 0.])   # wrong length: ignored


class Join(unittest.TestCase):
    def test_a_loud_shot_without_lines_is_set_under_the_shot_with_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            clip(folder / 'street.mp4', .3)
            clip(folder / 'line.mp4', .1)
            made = media.assemble([folder / 'street.mp4', folder / 'line.mp4'], folder / 'film.mp4', speaking=[False, True])
            sound = sound_of(folder / 'film.mp4')
            self.assertAlmostEqual(rms_db(sound[:, 24000:72000]) - rms_db(sound[:, 120000:168000]), -6, delta=1.5)
            self.assertEqual(made['sound_gains_db'][1], 0.)
            with self.assertRaises(ValueError):
                media.assemble([folder / 'street.mp4', folder / 'line.mp4'], folder / 'bad.mp4', speaking=[True])

    def test_two_shots_come_out_at_one_level_with_a_soft_cut(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            clip(folder / 'a.mp4', .2)
            clip(folder / 'b.mp4', .1)          # 6 dB quieter
            made = media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'film.mp4')
            self.assertAlmostEqual(made['sound_gains_db'][0], -3, delta=.6)
            self.assertAlmostEqual(made['sound_gains_db'][1], 3, delta=.6)
            sound = sound_of(folder / 'film.mp4')
            first, second = sound[:, 24000:72000], sound[:, 120000:168000]
            self.assertLess(abs(rms_db(first) - rms_db(second)), 1.5)
            # At the cut (2 s) both sides have faded: far quieter than the shots themselves.
            at_cut = sound[:, 96000 - 200:96000 + 200]
            self.assertLess(rms_db(at_cut), rms_db(first) - 8)
            plain = media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'plain.mp4', smooth_sound=False)
            self.assertEqual(plain['sound_gains_db'], [0., 0.])
            raw = sound_of(folder / 'plain.mp4')
            self.assertGreater(rms_db(raw[:, 24000:72000]) - rms_db(raw[:, 120000:168000]), 4.5)

    def test_one_clip_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            clip(folder / 'a.mp4', .2)
            made = media.assemble([folder / 'a.mp4'], folder / 'one.mp4')
            self.assertEqual(made['sound_gains_db'], [0.])


if __name__ == '__main__':
    unittest.main()
