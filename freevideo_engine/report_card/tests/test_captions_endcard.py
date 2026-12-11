"""Word-by-word captions and the animated end card: python -m unittest freevideo_engine.report_card.tests.test_captions_endcard"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from freevideo_engine import card_motion, film_captions as fc, finish as fin
from freevideo_engine.report_card.tests.test_film_look import write_clip

WORDS = [dict(text='Planning', start=.45, end=.8), dict(text='a', start=.8, end=.9), dict(text='night', start=.9, end=1.12),
         dict(text='to', start=1.2, end=1.38), dict(text='remember?', start=1.38, end=1.95), dict(text='Booked.', start=3.1, end=3.37)]


def card_picture(size=(360, 640)):
    """A card like a real one: a dark gradient backdrop over the lower half, a pink headline and a white line."""
    w, h = size
    image = Image.new('RGBA', size)
    pixels = np.zeros((h, w, 4), np.uint8)
    pixels[h // 2:, :, 3] = np.linspace(0, 255, h - h // 2, dtype=np.uint8)[:, None]
    pixels[h // 2:, :, :3] = 12
    image = Image.fromarray(pixels, 'RGBA')
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 420, 300, 440), fill=(255, 40, 160, 255))
    draw.rectangle((90, 500, 270, 510), fill=(255, 255, 255, 255))
    return image


class Captions(unittest.TestCase):
    def test_style_is_off_unless_the_film_or_brand_asks(self):
        self.assertIsNone(fc.style_of({}))
        self.assertIsNone(fc.style_of({'captions': {'style': 'box'}}, 'off'))
        self.assertEqual(fc.style_of({'captions': {'style': 'box'}}), 'box')
        self.assertEqual(fc.style_of({}, 'single'), 'single')
        self.assertEqual(fc.style_of({}, True), 'highlight')
        self.assertIsNone(fc.style_of({}, 'karaoke'))

    def test_chunks_group_three_words_break_on_punctuation_and_stop_at_the_card(self):
        rows = fc.chunks(WORDS, 'highlight')
        self.assertEqual([[w[0] for w in r[2]] for r in rows], [['Planning', 'a', 'night'], ['to', 'remember?'], ['Booked']])
        self.assertLessEqual(rows[0][1], rows[1][0])     # one chunk at a time
        self.assertEqual(len(fc.chunks(WORDS, 'single')), 6)
        self.assertEqual(len(fc.chunks(WORDS, 'highlight', until=3.)), 2)
        self.assertLessEqual(fc.chunks(WORDS, 'highlight', until=1.5)[-1][1], 1.5)

    def test_the_scripts_wording_on_the_heard_times(self):
        heard = [dict(text='Find', start=0, end=.2), dict(text='me', start=.2, end=.3), dict(text='on', start=.3, end=.4),
                 dict(text='7', start=.4, end=.6), dict(text='sins', start=.6, end=.9), dict(text='entertainment.', start=.9, end=1.5)]
        got = fc.with_script(heard, ['Find me on Seven Sins Entertainment.'])
        self.assertEqual([w['text'] for w in got], ['Find', 'me', 'on', 'Seven', 'Sins', 'Entertainment.'])
        self.assertEqual(got[3]['start'], .4)
        self.assertEqual(fc.with_script(heard, ['Something else entirely was written here']), heard)
        self.assertEqual(fc.with_script(heard, None), heard)

    def test_accent_from_the_brand_card_or_its_own_setting(self):
        with tempfile.TemporaryDirectory() as folder:
            card_picture().save(Path(folder) / 'card.png')
            r, g, b = fc.accent_of(folder, {'card': 'card.png'})
            self.assertGreater(r, 200)
            self.assertLess(g, 120)
            self.assertEqual(fc.accent_of(folder, {'card': 'card.png', 'captions': {'accent': '#00ff88'}}), (0, 255, 136))
            Image.new('RGBA', (64, 64), (200, 200, 200, 255)).save(Path(folder) / 'grey.png')
            self.assertEqual(fc.accent_of(folder, {'card': 'grey.png'}), fc.FALLBACK_ACCENT)

    def test_brand_gradient_letters_the_said_word(self):
        self.assertEqual(fc.gradient_of({'captions': {'gradient': ['#fb3d96', '9713a2']}}), [(251, 61, 150), (151, 19, 162)])
        self.assertEqual(fc.gradient_of({'captions': {'gradient': ['#fb3d96']}}), [])
        self.assertEqual(fc.gradient_of({'captions': {'gradient': ['red', 'blue']}}), [])
        self.assertEqual(fc.gradient_of({}), [])
        captions = fc.Captions(WORDS, 360, 640, 'highlight', (255, 0, 160), gradient=[(255, 0, 0), (0, 0, 255)])
        sprite = captions._sprite('remember', True, 1.)[0]
        lettered = sprite[..., 3] > .9
        cols = np.where(lettered.any(0))[0]
        left = sprite[:, cols[0]:cols[0] + 6][lettered[:, cols[0]:cols[0] + 6]]
        right = sprite[:, cols[-1] - 5:cols[-1] + 1][lettered[:, cols[-1] - 5:cols[-1] + 1]]
        self.assertGreater(left[:, 0].mean(), left[:, 2].mean())     # red at the start of the word
        self.assertGreater(right[:, 2].mean(), right[:, 0].mean())   # blue at its end

    def test_words_are_drawn_only_while_shown(self):
        frame = np.full((640, 360, 3), 60, np.uint8)
        for style in fc.STYLES:
            captions = fc.Captions(WORDS, 360, 640, style, (255, 0, 160), until=3.)
            self.assertFalse(np.array_equal(captions.over(frame, 1.), frame), style)
            self.assertTrue(np.array_equal(captions.over(frame, 3.2), frame), style)   # the card's time: none
            self.assertTrue(np.array_equal(captions.over(frame, .1), frame), style)
        drawn = fc.Captions(WORDS, 360, 640, 'highlight', (255, 0, 160)).over(frame, 1.)
        rows = np.where((np.abs(drawn.astype(int) - 60).sum(2) > 30).any(1))[0]
        self.assertGreater(rows.min(), 640 * .6)   # low in the frame

    def test_captions_keep_clear_of_an_app_screens_phone(self):
        for w, h in ((640, 360), (360, 640)):
            frame = np.full((h, w, 3), 60, np.uint8)
            drawn = fc.Captions(WORDS, w, h, 'highlight', (255, 0, 160), screens=[(.5, 1.5)]).over(frame, 1.)
            ys, xs = np.where(np.abs(drawn.astype(int) - 60).sum(2) > 30)
            self.assertTrue(len(xs))
            if w > h:   # left of the centred phone
                self.assertLess(xs.max(), w * .37)
            else:       # under it
                self.assertGreater(ys.min(), h * .9)
            after = fc.Captions(WORDS, w, h, 'highlight', (255, 0, 160), screens=[(.5, .9)]).over(frame, 1.)
            self.assertGreater(np.where(np.abs(after.astype(int) - 60).sum(2) > 30)[1].max(), w * .5)   # back to the middle

    def test_screen_spans_come_from_the_manifest_beside_the_film(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / 'video.mp4'
            self.assertEqual(fin.screen_spans(video), [])
            video.with_suffix('.json').write_text(json.dumps({'overlays': [
                {'kind': 'screen', 'start': 1.5, 'seconds': 2.5}, {'kind': 'screen', 'start': 9, 'seconds': 0, 'skipped': 'no room'},
                {'kind': 'shot', 'start': 5, 'seconds': 2}]}), encoding='utf-8')
            self.assertEqual(fin.screen_spans(video), [(1.5, 4.0)])


class EndCard(unittest.TestCase):
    def test_bands_find_each_line_and_the_backdrop_keeps_none(self):
        card = np.asarray(card_picture())
        rows, backdrop, ink = card_motion.bands(card)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0][0] <= 420 < rows[0][1] and rows[1][0] <= 500 < rows[1][1])
        self.assertLess(backdrop[430, 100, 0], 60)      # the headline is not in the backdrop
        self.assertGreater(ink[430, 62], .3)

    def test_choices(self):
        self.assertEqual(card_motion.reveal_of({}), 'fade')
        self.assertEqual(card_motion.reveal_of({'reveal': 'wipe'}), 'wipe')
        self.assertEqual(card_motion.reveal_of({'reveal': 'wipe'}, 'sweep'), 'sweep')
        self.assertIsNone(card_motion.app_line_of({}))
        self.assertEqual(card_motion.app_line_of({'app_line': 'Get  the app'}), 'Get the app')
        self.assertIsNone(card_motion.app_line_of({'app_line': 'Get the app'}, ''))

    def test_lines_arrive_one_after_another_and_the_button_last(self):
        card = np.asarray(card_picture())
        image = np.zeros((640, 360, 3), np.float32)
        for style in ('sweep', 'wipe'):
            motion = card_motion.Motion(card, style, app_line='Download the app', accent=(255, 40, 160))
            early = motion.draw(image.copy(), motion.lines_from + .05)
            later = motion.draw(image.copy(), 6.)
            self.assertLess(early[430, 100].max(), later[430, 100].max(), style)
            self.assertLess(early[505, 180].max(), 100, style)        # the second line is not in yet
            self.assertGreater(later[505, 180].min(), 200, style)
            _, _, y, delay = motion.button
            self.assertGreater(y, 510)                                 # under the lowest line
            self.assertTrue(np.array_equal(motion.extras(image.copy(), delay - .01), image))

    def test_finish_end_to_end_with_captions_sweep_and_app_line(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            video = folder / 'take.mp4'
            write_clip(video, 48, (40, 90, 160), size=(180, 320))
            card_picture().save(folder / 'card.png')
            words = [dict(text='hello', start=.2, end=.6), dict(text='there', start=.6, end=1.)]
            plain, _ = fin.finish(video, folder / 'plain.mp4', folder, dict(card='card.png'), words)
            start, _ = fin.finish(video, folder / 'out.mp4', folder, dict(card='card.png'), words,
                                  captions='box', reveal='sweep', app_line='Download the app', lines=['Hello there.'])
            self.assertEqual(start, plain)
            import av
            with av.open(str(folder / 'out.mp4')) as a, av.open(str(folder / 'plain.mp4')) as b:
                made = [f.to_ndarray(format='rgb24') for f in a.decode(a.streams.video[0])]
                was = [f.to_ndarray(format='rgb24') for f in b.decode(b.streams.video[0])]
            self.assertEqual(len(made), len(was))
            self.assertGreater(np.abs(made[12].astype(int) - was[12].astype(int)).max(), 100)   # a caption at 0.5 s
            self.assertLess(np.abs(made[2].astype(int) - was[2].astype(int)).max(), 30)         # nothing before the words


    def test_a_card_lettered_in_layers_keeps_its_lines_under_a_reveal(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            video = folder / 'take.mp4'
            write_clip(video, 24, (40, 90, 160), size=(320, 180))
            Image.new('RGBA', (320, 180), (10, 10, 10, 255)).save(folder / 'card.png')
            line = Image.new('RGBA', (320, 180))
            ImageDraw.Draw(line).rectangle((60, 120, 260, 132), fill=(255, 255, 255, 255))
            line.save(folder / 'line.png')
            preset = dict(card='card.png', layers=[dict(file='line.png', delay=.3)], reveal='wipe')
            fin.finish(video, folder / 'out.mp4', folder, preset, [])
            import av
            with av.open(str(folder / 'out.mp4')) as a:
                last = [f.to_ndarray(format='rgb24') for f in a.decode(a.streams.video[0])][-1]
            self.assertGreater(last[126, 160].min(), 180)


class Wiring(unittest.TestCase):
    def test_the_film_passes_its_choices_and_lines(self):
        from freevideo_engine.agent.productions_finish import card_choices
        play = {'caption_style': 'box', 'end_card_motion': 'sweep', 'app_line': 'Get it',
                'shots': [{'lines': [{'who': 'a', 'line': 'Hi.'}]}, {'line': 1}, {'lines': [{'who': 'a', 'line': 'Bye.'}]}]}
        self.assertEqual(card_choices(play), dict(captions='box', reveal='sweep', app_line='Get it', lines=['Hi.', 'Bye.']))
        self.assertEqual(card_choices({}), {})
        self.assertEqual(card_choices({'caption_style': 'off'}), dict(captions='off'))

    def test_the_pack_request_is_checked(self):
        from freevideo_engine.export_pack import pack_choices
        self.assertEqual(pack_choices(dict(captions='box', reveal='nope', app_line='x' * 99, lines=['a', 5])),
                         dict(captions='box', app_line='x' * 60, lines=['a']))
        self.assertEqual(pack_choices({}), {})

    def test_the_screenplay_refuses_unknown_choices(self):
        from freevideo_engine.agent import drama
        play = {'title': 'T', 'characters': {'ava': {'name': 'Ava', 'look': 'x'}},
                'shots': [{'id': 'a', 'seconds': 6, 'action': 'Ava walks in.'}]}
        drama.check(dict(play, caption_style='highlight', end_card_motion='wipe', app_line='Download the app'))
        for bad in (dict(caption_style='karaoke'), dict(end_card_motion='spin'), dict(app_line='x' * 61)):
            with self.assertRaises(drama.Screenplay):
                drama.check(dict(play, **bad))


if __name__ == '__main__':
    unittest.main()
