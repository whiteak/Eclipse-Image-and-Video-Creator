"""Screens and cutaways laid over a joined film, picture only: python -m unittest freevideo_engine.report_card.tests.test_screens"""
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

from freevideo_engine.agent import media


def clip(path, colour, frames=48, size=(256, 144), speech=()):
    """A clip of one flat colour with a tone where it 'speaks' (seconds) and quiet room tone elsewhere."""
    import av
    rate = 48000
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('libx264', rate=24)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], 'yuv444p'
        stream.options = {'crf': '4'}
        sound = out.add_stream('aac', rate=rate)
        sound.layout = 'stereo'
        for i in range(frames):
            frame = av.VideoFrame.from_ndarray(np.full((size[1], size[0], 3), colour, np.uint8), format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        seconds = frames / 24
        t = np.arange(int(seconds * rate)) / rate
        wave = np.random.default_rng(1).normal(0, .002, t.shape)
        for a, b in speech:
            on = (t >= a) & (t < b)
            wave[on] += .3 * np.sin(2 * np.pi * 220 * t[on])
        samples = np.stack([wave, wave]).astype(np.float32)
        for start in range(0, samples.shape[1], 1024):
            block = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples[:, start:start + 1024]), format='fltp', layout='stereo')
            block.sample_rate, block.pts = rate, start
            for packet in sound.encode(block):
                out.mux(packet)
        for packet in sound.encode():
            out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def frames(path):
    import av
    with av.open(str(path)) as container:
        return [f.to_ndarray(format='rgb24') for f in container.decode(container.streams.video[0])]


def sound(path):
    import av
    with av.open(str(path)) as container:
        return np.concatenate([f.to_ndarray().reshape(2, -1) if f.format.is_planar else f.to_ndarray().reshape(-1, 2).T
                               for f in container.decode(container.streams.audio[0])], axis=1)


RED, BLUE, GREEN = (200, 30, 30), (30, 30, 200), (30, 200, 30)


class Speech(unittest.TestCase):
    def test_lines_are_found_by_the_longest_pauses(self):
        spans = [(0.1, 1.0), (1.2, 1.9), (2.8, 3.6)]
        self.assertEqual(media.line_start(spans, 2, 2, 4), (2.8, 'heard'))      # the short pause joins the first two
        self.assertEqual(media.line_start(spans, 1, 3, 4), (0.1, 'heard'))
        self.assertEqual(media.line_start([(0., 4.)], 2, 2, 4), (2.0, 'estimated'))
        self.assertEqual(media.line_start([], 3, 3, 6), (4.0, 'estimated'))

    def test_speech_is_heard_over_room_tone(self):
        rate = 16000
        t = np.arange(rate * 3) / rate
        wave = np.random.default_rng(2).normal(0, .002, t.shape)
        wave[(t > .5) & (t < 1.2)] += .3
        wave[(t > 2) & (t < 2.6)] += .3 * np.sin(2 * np.pi * 200 * t[(t > 2) & (t < 2.6)])
        spans = media.speech_spans(np.stack([wave, wave], axis=1), rate)
        self.assertEqual(len(spans), 2)
        self.assertAlmostEqual(spans[1][0], 2.0, delta=.05)


class Lay(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        clip(self.root / 'a.mp4', RED, speech=[(.1, .8), (1.3, 1.9)])
        clip(self.root / 'b.mp4', BLUE)
        clip(self.root / 'screen.mp4', GREEN, frames=72, size=(144, 256))   # a tall phone recording in a wide film

    def tearDown(self):
        self.folder.cleanup()

    def test_a_screen_ends_with_its_shot_by_default_and_keeps_the_shots_sound(self):
        clips = [self.root / 'a.mp4', self.root / 'b.mp4']
        plain = media.assemble(clips, self.root / 'plain.mp4')
        made = media.assemble(clips, self.root / 'film.mp4',
                              overlays=[dict(path=str(self.root / 'screen.mp4'), clip=0, seconds=1)])
        self.assertEqual(made['frames'], plain['frames'])                 # laid over: the film is no longer
        self.assertEqual(made['overlays'], [dict(clip=0, kind='screen', start=1.0, seconds=1.0)])
        shown = frames(self.root / 'film.mp4')
        self.assertGreater(shown[10][72, 128, 0], 150)                    # the shot itself before
        middle = shown[38]
        self.assertGreater(middle[72, 128, 1], 150)                       # the screen, whole, in the middle
        self.assertLess(middle[72, 10, 1], 150)                            # beside it a dark blurred fill, no green bars
        self.assertGreater(int(middle[72, 10].sum()), 20)                  # and not black
        self.assertLess(abs(int(shown[25][72, 128, 1]) - (int(RED[1]) + int(GREEN[1])) // 2), 90)   # dissolving in
        self.assertGreater(shown[50][72, 128, 2], 150)                    # the next shot after
        # The sound under the screen is the shot's own (its second line), not silence.
        a, b = sound(self.root / 'plain.mp4'), sound(self.root / 'film.mp4')
        n = min(a.shape[1], b.shape[1])
        self.assertLess(float(np.abs(a[:, :n] - b[:, :n]).mean()), .01)

    def test_a_screen_starts_with_a_spoken_line(self):
        made = media.assemble([self.root / 'a.mp4', self.root / 'b.mp4'], self.root / 'film.mp4',
                              overlays=[dict(path=str(self.root / 'screen.mp4'), clip=0, line=2, lines=2, seconds=.5)])
        row = made['overlays'][0]
        self.assertEqual(row['line'], 'heard')
        self.assertAlmostEqual(row['start'], 1.3, delta=.1)

    def test_a_picture_and_a_cutaway_never_run_past_their_shot_or_over_each_other(self):
        from PIL import Image
        Image.new('RGB', (256, 144), GREEN).save(self.root / 'card.png')
        made = media.assemble([self.root / 'a.mp4', self.root / 'b.mp4'], self.root / 'film.mp4',
                              overlays=[dict(path=str(self.root / 'card.png'), clip=1, at=1.5),
                                        dict(path=str(self.root / 'b.mp4'), clip=0, at=.5, seconds=1, kind='shot'),
                                        dict(path=str(self.root / 'screen.mp4'), clip=0, at=1, seconds=1)])
        rows = sorted(made['overlays'], key=lambda r: r['start'])
        self.assertEqual(rows[0], dict(clip=0, kind='shot', start=.5, seconds=1.))
        self.assertEqual(rows[1], dict(clip=0, kind='screen', start=1.5, seconds=.5))   # after the cutaway, inside its shot
        self.assertEqual(rows[2], dict(clip=1, kind='screen', start=2.0, seconds=2.))   # moved earlier, not cut short
        shown = frames(self.root / 'film.mp4')
        self.assertGreater(shown[20][72, 128, 2], 150)                    # the cutaway fills the frame
        self.assertGreater(shown[20][72, 5, 2], 150)


class Phone(unittest.TestCase):
    """A phone screenshot is shown in a drawn phone (9 Dec 2026: flat screens looked bland), sharp and whole."""
    def setUp(self):
        rng = np.random.default_rng(3)
        self.screen = rng.integers(0, 255, (780, 360, 3), dtype=np.uint8)   # busy detail, phone shaped
        self.screen[:40] = (20, 20, 24)
        self.host = np.full((640, 360, 3), RED, np.uint8)

    def test_every_style_draws_a_phone_with_the_screen_sharp_inside(self):
        from freevideo_engine.agent import phone_frame
        for style in phone_frame.STYLES:
            for t in (0, .5, 1):
                frame = media.lay_picture(self.screen, 360, 640, 'screen', phone=style, t=t, host=self.host)
                self.assertEqual(frame.shape, (640, 360, 3))
                middle = frame[260:380, 140:220].astype(np.float32)
                # The screenshot's pixel noise survives (not blurred): neighbours still differ a lot.
                self.assertGreater(float(np.abs(np.diff(middle, axis=1)).mean()), 25, (style, t))
        scene = media.lay_picture(self.screen, 360, 640, 'screen', phone='scene', t=1, host=self.host)
        self.assertGreater(int(scene[5, 5, 0]), int(scene[5, 5, 2]) + 20)   # the shot shows, softened, behind it
        studio = media.lay_picture(self.screen, 360, 640, 'screen', phone='studio', t=1)
        self.assertLess(int(studio[5, 5].sum()), 120)                       # a dark studio

    def test_none_and_other_shapes_stay_flat(self):
        flat = media.lay_picture(self.screen, 360, 640, 'screen', phone='none')
        wide = np.random.default_rng(4).integers(0, 255, (200, 360, 3), dtype=np.uint8)
        shown = media.lay_picture(wide, 360, 640, 'screen', phone='scene', host=self.host)
        self.assertEqual(flat.shape, shown.shape)
        self.assertTrue(np.array_equal(shown, media.lay_picture(wide, 360, 640, 'screen')))   # not phone shaped

    def test_a_still_phone_is_drawn_once_and_moves(self):
        from PIL import Image
        from freevideo_engine.agent import phone_frame
        picture = Image.fromarray(self.screen)
        a = phone_frame.render(picture, 360, 640, 0, 'studio', key='k')
        b = phone_frame.render(picture, 360, 640, 1, 'studio', key='k')
        self.assertIn(('phone', 'k'), [k[:2] for k in phone_frame._flat_cache])
        self.assertGreater(float(np.abs(a.astype(np.float32) - b).mean()), 2)   # slow turn and push

    def test_a_film_uses_the_phone_and_a_bad_style_is_refused(self):
        folder = tempfile.TemporaryDirectory()
        root = Path(folder.name)
        try:
            clip(root / 'a.mp4', RED, frames=24, size=(144, 256))
            from PIL import Image
            Image.fromarray(self.screen).save(root / 'app.png')
            made = media.assemble([root / 'a.mp4'], root / 'film.mp4',
                                  overlays=[dict(path=str(root / 'app.png'), clip=0, at=0, seconds=1, phone='hero')])
            self.assertEqual(made['overlays'][0]['seconds'], 1.)
            with self.assertRaises(ValueError):
                media.assemble([root / 'a.mp4'], root / 'bad.mp4',
                               overlays=[dict(path=str(root / 'app.png'), clip=0, phone='tilted')])
        finally:
            folder.cleanup()


class Moving(unittest.TestCase):
    """The screen looks in use: a finger taps its main button, and a full-length screenshot scrolls."""
    def app(self, height=780):
        screen = np.full((height, 360, 3), (14, 12, 16), np.uint8)
        screen[60:90, 40:320] = (200, 200, 205)        # a heading, not the app's colour
        screen[400:450, 30:330] = (210, 50, 140)       # the main button, in the app's own colour
        screen[415:435, 120:240] = (250, 250, 250)     # its lettering
        return screen

    def test_the_main_button_is_found_and_a_photo_is_not(self):
        from PIL import Image
        from freevideo_engine.agent import phone_frame
        x, y = phone_frame.find_tap(Image.fromarray(self.app()))
        self.assertAlmostEqual(y, 425 / 780, delta=.02)
        self.assertGreater(x, 30 / 360)
        self.assertLess(x, 330 / 360)
        photo = np.random.default_rng(5).integers(0, 255, (780, 360, 3), dtype=np.uint8)
        self.assertIsNone(phone_frame.find_tap(Image.fromarray(photo)))

    def test_a_tap_ripples_on_the_button_only_while_it_happens(self):
        from PIL import Image
        from freevideo_engine.agent import phone_frame
        picture = Image.fromarray(self.app())
        _, (x, y, since) = phone_frame.motion(picture.size, .5, 3, (.5, .55))
        self.assertAlmostEqual(since, 1.5 - 1.26, places=2)
        def frame(t, tap):
            return phone_frame.render(picture, 360, 640, t, 'hero', key='tap-test', seconds=3, tap=tap).astype(np.float32)
        when = .42 + .1 / 3      # a tenth of a second after the tap
        tapped, untapped = frame(when, 'auto'), frame(when, None)
        self.assertGreater(float(np.abs(tapped - untapped).max()), 25)          # the ripple shows
        self.assertLess(float(np.abs(frame(.1, 'auto') - frame(.1, None)).max()), 1)   # not before the press
        self.assertLess(float(np.abs(frame(1, 'auto') - frame(1, None)).max()), 1)     # and gone after

    def test_a_long_screenshot_scrolls_and_a_screen_sized_one_does_not(self):
        from freevideo_engine.agent import phone_frame
        self.assertEqual(phone_frame.motion((360, 780), .9, 3, None)[0], 0)
        self.assertEqual(phone_frame.motion((360, 1800), 0, 3, None)[0], 0)
        self.assertEqual(phone_frame.motion((360, 1800), .9, 3, None)[0], 1)
        long = np.full((1800, 360, 3), 20, np.uint8)
        long[1500:1700] = (40, 200, 60)                  # only far down the page
        from PIL import Image
        picture = Image.fromarray(long)
        first = phone_frame.render(picture, 360, 640, 0, 'hero', key='long', tap=None)
        last = phone_frame.render(picture, 360, 640, 1, 'hero', key='long', tap=None)
        green = lambda a: int(((a[..., 1] > 150) & (a[..., 0] < 100)).sum())
        self.assertEqual(green(first), 0)
        self.assertGreater(green(last), 1000)

    def test_a_bad_tap_is_refused(self):
        folder = tempfile.TemporaryDirectory()
        root = Path(folder.name)
        try:
            clip(root / 'a.mp4', RED, frames=24, size=(144, 256))
            from PIL import Image
            Image.fromarray(self.app()).save(root / 'app.png')
            for tap in ([.5], [1.5, .2], 'middle'):
                with self.assertRaises(ValueError):
                    media.assemble([root / 'a.mp4'], root / 'bad.mp4',
                                   overlays=[dict(path=str(root / 'app.png'), clip=0, tap=tap)])
            made = media.assemble([root / 'a.mp4'], root / 'ok.mp4',
                                  overlays=[dict(path=str(root / 'app.png'), clip=0, tap=[.2, .3])])
            self.assertTrue(made['overlays'])
        finally:
            folder.cleanup()


class SpeechEnd(unittest.TestCase):
    def test_a_take_ends_shortly_after_its_line_and_a_stray_sound_later_does_not_count(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'take.mp4'
            clip(path, RED, frames=144, speech=[(.2, 1.4), (4.5, 4.8)])      # a 6 s take, a 1.2 s line, a stray sound
            self.assertAlmostEqual(media.speech_end(path, 3), 2.1, delta=.15)
            self.assertIsNone(media.speech_end(path, 0))
            long = Path(folder) / 'long.mp4'
            clip(long, RED, frames=96, speech=[(.2, 3.6)])                    # the line fills the take: kept whole
            self.assertIsNone(media.speech_end(long, 8))


class MadeUpTalk(unittest.TestCase):
    def test_words_heard_beyond_the_script_are_told_to_the_judge(self):
        from freevideo_engine.agent import take_qa
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'take.mp4'
            clip(path, RED, frames=72, speech=[(.2, 1.4)])
            line = ['Your night, handled.']
            clean = take_qa.check(path, lines=line, transcribe=lambda p: 'your night handled')
            self.assertFalse(any('made-up' in n for n in clean['notes']))
            chatty = take_qa.check(path, lines=line, transcribe=lambda p: 'your night handled oh yes come on then')
            self.assertTrue(any('made-up talking: about 5 words' in n for n in chatty['notes']))
            self.assertFalse(any('made-up' in p for p in chatty['problems']))


if __name__ == '__main__':
    unittest.main()
