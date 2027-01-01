import json
import tempfile
import unittest
import os
from pathlib import Path
from unittest import mock

from freevideo_engine import face_detail as fd


# These marks were set on buffalo_l's scale; AuraFace (the default) reads them through report_card.AURAFACE_SCALE.
_PIN = mock.patch.dict(os.environ, {'FREEVIDEO_FACE_MODEL': 'buffalo_l'})


def setUpModule():
    _PIN.start()


def tearDownModule():
    _PIN.stop()


def sample(t, *faces):
    return dict(t=t, faces=[dict(name=n, score=s, box=list(b)) for n, s, b in faces])


class Following(unittest.TestCase):
    def test_a_face_is_followed_only_while_it_is_known(self):
        samples = [sample(0, ('Ann', .7, (100, 100, 200, 220)), ('Bob', .8, (600, 90, 700, 210))),
                   sample(.25, ('Ann', .2, (600, 90, 700, 210)), ('Bob', .8, (602, 90, 702, 210))),   # both read as Bob's face
                   sample(.5, ('Ann', .6, (104, 100, 204, 220)))]
        self.assertEqual([t for t, _ in fd.sightings(samples, 'Ann')], [0., .5])
        self.assertEqual(fd.median_score(samples, 'Ann'), .6)

    def test_a_lone_face_of_a_lone_cast_member_is_theirs_even_when_unlike(self):
        samples = [sample(0, ('Ann', .1, (10, 10, 40, 50)))]
        self.assertEqual(fd.sightings(samples, 'Ann'), [])
        self.assertEqual(len(fd.sightings(samples, 'Ann', alone=True)), 1)

    def test_the_box_moves_between_sightings_and_stops_where_the_face_is_lost(self):
        track = [(0., [0, 0, 10, 10]), (.5, [10, 0, 20, 10]), (3., [50, 0, 60, 10])]
        self.assertEqual(fd.box_at(track, .25), [5., 0., 15., 10.])
        self.assertIsNone(fd.box_at(track, 1.75))          # lost for longer than a second
        self.assertEqual(fd.box_at(track, 2.8), [50, 0, 60, 10])
        self.assertIsNone(fd.box_at(track, 4.))


class Window(unittest.TestCase):
    def test_a_small_face_fills_a_close_up_window_inside_the_frame(self):
        track = [(0., [1200, 300, 1250, 360]), (1., [1210, 300, 1260, 360])]
        x, y, w, h, size = fd.window(track, 1344, 768)
        self.assertEqual(size, (896, 512))
        self.assertAlmostEqual(w / h, 896 / 512, delta=.02)
        self.assertAlmostEqual(60 / h, fd.FACE_SHARE, delta=.03)
        self.assertTrue(0 <= x and x + w <= 1344 and 0 <= y and y + h <= 768)
        self.assertTrue(x <= 1200 and x + w >= 1260)

    def test_a_tall_take_gets_a_tall_window_and_a_big_face_the_whole_frame_at_most(self):
        x, y, w, h, size = fd.window([(0., [100, 200, 700, 1000])], 832, 1472)
        self.assertEqual(size, (512, 896))
        self.assertTrue(w <= 832 and h <= 1472 and x >= 0 and y >= 0)

    def test_the_oval_is_whole_on_the_face_and_gone_outside_it(self):
        mask = fd.oval(200, 200, [80, 80, 120, 120])
        self.assertEqual(mask.shape, (200, 200, 1))
        self.assertEqual(float(mask[100, 100, 0]), 1.)
        self.assertEqual(float(mask[100, 150, 0]), 0.)
        self.assertTrue(0 < float(mask[100, 126, 0]) < 1)


class Words(unittest.TestCase):
    PROMPT = 'A table.\nScarlett with a warm voice (S1) says: <d>[English] Then you can buy me dinner.</d>\nJames watches her.'

    def test_who_speaks_is_read_from_the_lines(self):
        self.assertIs(fd.speaks(self.PROMPT, 'Scarlett'), True)
        self.assertIs(fd.speaks(self.PROMPT, 'James'), False)
        self.assertIsNone(fd.speaks('A quiet room.', 'James'))

    def test_the_pass_is_told_no_words_to_say(self):
        text = fd.prompt_for('James', False, 'jms man')
        self.assertTrue(text.startswith('jms man, '))
        self.assertIn('does not speak', text)
        self.assertNotIn('"', text)
        self.assertNotIn('<d>', fd.prompt_for('Scarlett', True))

    def test_the_graph_asks_the_video_node_for_a_detail_pass_with_one_lora(self):
        g = fd.graph('words', 'eclipse-face-detail/a.mp4', 5, 'ann.safetensors', .9, 'detail')
        self.assertEqual(g['video']['inputs']['upscale_from'], 'eclipse-face-detail/a.mp4')
        self.assertEqual(g['video']['inputs']['upscale_to'], 'detail')
        self.assertEqual(json.loads(g['lora']['inputs']['adapters']), [dict(name='ann.safetensors', strength=.9, enabled=True)])


class Photos(unittest.TestCase):
    def test_the_photo_guide_sends_card_photos_on_the_ensemble_model_without_a_lora(self):
        g = fd.graph('words', 'c.mp4', 5, None, 1., 'detail', ['freevideo/agent/a1/face.png', 'freevideo/agent/a1/other.png'])
        self.assertNotIn('lora', g)
        self.assertEqual(g['video']['inputs']['model'], 'ensemble')
        self.assertEqual([r['file'] for r in json.loads(g['media']['inputs']['assets'])],
                         ['freevideo/agent/a1/face.png', 'freevideo/agent/a1/other.png'])
        text = fd.photo_prompt('A close-up of Ann.', 2, 'Ann')
        self.assertTrue(text.startswith('subject_definitions: <Subject 1> is Ann: face <Picture 1> and <Picture 2>.'))

    def test_a_detail_pass_keeps_pictures_first_and_the_ensemble_model(self):
        from freevideo_engine import work_upscale
        sound = dict(kind='audio')
        picture = dict(kind='image', path='face.png')
        with mock.patch.object(work_upscale, 'audio_row', return_value=sound):
            made = work_upscale.media(dict(references=[picture, sound], model='ensemble'), {}, detail=True)
            self.assertEqual(made['references'], [picture, sound])
            self.assertEqual(made['model'], 'ensemble')
            with self.assertRaises(ValueError):
                work_upscale.media(dict(references=[picture, sound]), {})


class EngineRoute(unittest.TestCase):
    def test_the_detail_schedules_are_planned_like_an_upscale_of_a_finished_video(self):
        from freevideo_engine import two_pass
        from freevideo_engine.refine_schedule import DETAILS, UPSCALE, sigmas
        canvas = dict(width=1344, height=768, frames=141)
        light = two_pass.plan(canvas, True, 't2va', staged=True, scale=1.5, schedule=UPSCALE)
        self.assertEqual(light['mode'], 'vdn8-lbh-upscale3-x1.5')       # unchanged for an ordinary upscale
        for name in DETAILS.values():
            plan = two_pass.plan(canvas, True, 't2va', staged=True, scale=1.5, schedule=name)
            self.assertEqual(plan['refine_schedule'], name)
            self.assertEqual(plan['video_sigmas'], list(sigmas(name)))
            self.assertEqual(plan['first'], dict(width=896, height=512, frames=141))
            self.assertEqual(two_pass.steps(plan), 3)
            self.assertGreater(plan['video_sigmas'][0], light['video_sigmas'][0])
        with self.assertRaises(ValueError):
            two_pass.plan(canvas, True, 't2va', staged=True, scale=1.5, schedule='made-up')

    def test_only_a_detail_pass_keeps_loras(self):
        from freevideo_engine import work_upscale
        row = dict(kind='audio')
        with mock.patch.object(work_upscale, 'audio_row', return_value=row):
            asked = dict(version=1, references=[row], loras=[dict(path='a', strength=1.)])
            self.assertEqual(work_upscale.media(asked, {}, detail=True)['loras'], asked['loras'])
            with self.assertRaises(ValueError):
                work_upscale.media(asked, {})
            self.assertEqual(work_upscale.media(None, {})['loras'], [])


class Pass(unittest.TestCase):
    """The whole pass with the GPU, the face checker and the files stood in for."""

    def run_pass(self, after, **options):
        cards = [dict(id='a1', name='Ann', pictures=['a.png'], bar=.72), dict(id='b1', name='Bob', pictures=['b.png'], bar=.72)]
        before = dict(width=1344, height=768, samples=[
            sample(t / 4, ('Ann', .60, (300, 200, 400, 320)), ('Bob', .70, (800, 200, 900, 320))) for t in range(8)])
        later = dict(width=1344, height=768, samples=[
            sample(t / 4, ('Ann', after['Ann'], (300, 200, 400, 320)), ('Bob', after['Bob'], (800, 200, 900, 320))) for t in range(8)])
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            folder = root / 'FreeVideo' / '2026-12-03' / 'abc'
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'take')
            (folder / 'prompt.txt').write_text('Ann (S1) says: <d>[English] Hello.</d>', encoding='utf-8')
            pasted = []

            def paste(source, out, people):
                pasted.append([p['box'] for p in people])
                Path(out).write_bytes(b'pasted %d' % len(people))
            said = []

            def redraw(url, output_root, clip, text, lora, strength, level, seed=0):
                said.append((text, lora, level))
                (root / 'redrawn.mp4').write_bytes(b'r')
                return root / 'redrawn.mp4'
            with mock.patch('freevideo_engine.report_card.take_folder', return_value=folder), \
                    mock.patch('freevideo_engine.report_card.cast_cards', return_value=cards), \
                    mock.patch('freevideo_engine.report_card.run_faces', side_effect=[before, later]), \
                    mock.patch('freevideo_engine.report_card.build', return_value=dict(passed=True)), \
                    mock.patch('freevideo_engine.effects.previous_cards', return_value=['a1', 'b1']), \
                    mock.patch.object(fd, 'linked', side_effect=lambda r, i, n: ('%s.safetensors' % i, 1., None)), \
                    mock.patch.object(fd, 'cut', side_effect=lambda s, o, b, z: Path(o).write_bytes(b'c')), \
                    mock.patch.object(fd, 'redraw', side_effect=redraw), mock.patch.object(fd, 'paste', side_effect=paste), \
                    mock.patch.object(fd, '_forget'):
                report = fd.apply('http://x', root, root, '2026-12-03/abc', set(), **dict(dict(guide='lora', level='detail'), **options))
            return report, pasted, said, {p.name: p.read_bytes() for p in folder.iterdir()}

    def test_only_the_faces_that_scored_higher_are_kept(self):
        report, pasted, said, files = self.run_pass(dict(Ann=.78, Bob=.69))
        people = {p['name']: p for p in report['face_detail']['people']}
        self.assertTrue(people['Ann']['kept'])
        self.assertFalse(people['Bob']['kept'])
        self.assertEqual(len(pasted), 2)                # both, then Ann alone
        self.assertEqual(len(pasted[1]), 1)
        self.assertEqual(files['video.mp4'], b'pasted 1')
        self.assertEqual(files[fd.ORIGINAL], b'take')
        self.assertEqual(sum(name.startswith('video.face-detail-') and name.endswith('.mp4') for name in files), 2)   # kept for a rerun
        self.assertIn('is the one speaking', said[0][0])
        self.assertIn('does not speak', said[1][0])
        self.assertEqual([lora for _, lora, _ in said], ['a1.safetensors', 'b1.safetensors'])

    def test_a_pass_that_helps_nobody_leaves_the_take_as_it_was(self):
        report, pasted, said, files = self.run_pass(dict(Ann=.60, Bob=.70))
        self.assertEqual(files['video.mp4'], b'take')
        self.assertNotIn(fd.ORIGINAL, files)
        self.assertNotIn('video.face.mp4', files)
        self.assertFalse(any(p['kept'] for p in report['face_detail']['people']))

    def test_one_person_can_be_asked_for(self):
        report, pasted, said, files = self.run_pass(dict(Ann=.80, Bob=.70), only=['Ann'], level='detail-strong')
        self.assertEqual([(lora, level) for _, lora, level in said], [('a1.safetensors', 'detail-strong')])
        self.assertEqual(files['video.mp4'], b'pasted 1')


class Pasting(unittest.TestCase):
    def test_two_people_with_windows_of_different_sizes_are_pasted_each_at_their_own(self):
        import av
        import numpy as np
        from fractions import Fraction

        def clip(path, width, height, colour, sound=False):
            with av.open(str(path), 'w', format='mp4') as writer:
                picture = writer.add_stream('libx264', rate=24)
                picture.width, picture.height, picture.pix_fmt = width, height, 'yuv420p'
                audio = writer.add_stream('aac', rate=32000) if sound else None
                for index in range(6):
                    image = av.VideoFrame.from_ndarray(np.full((height, width, 3), colour, np.uint8), format='rgb24').reformat(format='yuv420p')
                    image.pts, image.time_base = index, Fraction(1, 24)
                    for packet in picture.encode(image):
                        writer.mux(packet)
                for packet in picture.encode(None):
                    writer.mux(packet)
                if audio is not None:
                    frame = av.AudioFrame.from_ndarray(np.zeros((2, 8000), np.float32), format='fltp', layout='stereo')
                    frame.sample_rate, frame.pts = 32000, 0
                    for packet in audio.encode(frame):
                        writer.mux(packet)
                    for packet in audio.encode(None):
                        writer.mux(packet)
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            clip(root / 'take.mp4', 640, 384, 60, sound=True)
            clip(root / 'a.mp4', 192, 128, 200)
            clip(root / 'b.mp4', 192, 128, 200)
            people = [dict(video=root / 'a.mp4', box=(20, 40, 168, 96), track=[(0., [80, 60, 130, 120])]),
                      dict(video=root / 'b.mp4', box=(300, 30, 252, 144), track=[(0., [400, 60, 470, 140])])]
            with mock.patch.dict(os.environ, {'FREEVIDEO_FACE_TONE_MATCH': '0'}):   # flat colours: the gain route
                fd.paste(root / 'take.mp4', root / 'out.mp4', people)
            with av.open(str(root / 'out.mp4')) as made:
                self.assertEqual(len(made.streams.audio), 1)
                frame = next(made.decode(video=0)).to_ndarray(format='rgb24')
            self.assertEqual(frame.shape, (384, 640, 3))
            # both faces were pasted (brighter than the take), and the picture outside the ovals is the take's
            self.assertGreater(int(frame[90, 105, 0]), 75)
            self.assertGreater(int(frame[100, 435, 0]), 75)
            self.assertLess(abs(int(frame[300, 600, 0]) - 60), 6)


class Blending(unittest.TestCase):
    """Flow Lock and Tone Match (after FaceRefine Plus)."""

    @staticmethod
    def face(shift=0, light=0.):
        import numpy as np
        ys, xs = np.mgrid[0:128, 0:192].astype(np.float32)
        xs = xs - shift
        picture = 128 + 60 * np.sin(xs / 5) * np.cos(ys / 7) + light * (xs - 96) / 96
        return np.repeat(np.clip(picture, 0, 255)[..., None], 3, -1).astype(np.float32)

    def test_flow_lock_moves_a_drifted_face_back_onto_the_take(self):
        import numpy as np
        old, new = self.face(), self.face(shift=3)
        fixed = fd.flow_lock(old, new, 80)
        inner = (slice(20, -20), slice(20, -20))
        self.assertLess(np.abs(fixed - old)[inner].mean(), np.abs(new - old)[inner].mean() * .5)

    def test_flow_lock_never_moves_a_face_further_than_its_reach(self):
        import numpy as np
        old = np.zeros((128, 192, 3), np.float32)
        old[40:80, 40:80] = 255
        new = np.zeros_like(old)
        new[40:80, 120:160] = 255                     # a different face, far away: not pulled across the window
        fixed = fd.flow_lock(old, new, 40)
        self.assertGreater(fixed[60, 140].mean(), 100)

    def test_tone_match_takes_the_takes_light_and_keeps_the_new_detail(self):
        import numpy as np
        old = self.face(light=50) * .2 + 40           # dim, lit from one side, little detail
        new = self.face() + 30                         # bright, flat light, full detail
        matched = fd.tone_match(old, new, 80)
        inner = (slice(30, -30), slice(30, -30))
        self.assertLess(abs(matched[inner].mean() - old[inner].mean()), 6)
        self.assertGreater(matched[inner].std(), old[inner].std() * 1.5)
        self.assertGreater(matched[64, 150].mean() - matched[64, 40].mean(), 10)   # brighter on the lit side

    def test_both_can_be_switched_off_for_the_old_gain(self):
        import numpy as np
        old, new = self.face() * .5, self.face(shift=3)
        mask = np.ones((128, 192, 1), np.float32)
        with mock.patch.dict(os.environ, {'FREEVIDEO_FACE_FLOW_LOCK': '0', 'FREEVIDEO_FACE_TONE_MATCH': '0'}):
            out = fd.blend_ready(old, new, mask, 80)
        np.testing.assert_allclose(out, np.clip(new * .8, 0, 255), atol=.01)


class SizeFade(unittest.TestCase):
    def test_off_unless_switched_on(self):
        self.assertEqual(fd.size_fade(500, 1080), 1.)

    def test_small_faces_get_all_big_faces_none_and_a_ramp_between(self):
        with mock.patch.dict(os.environ, {'FREEVIDEO_FACE_SIZE_FADE': '1'}):
            self.assertEqual(fd.size_fade(100, 1080), 1.)
            self.assertEqual(fd.size_fade(200, 1080), 0.)
            self.assertTrue(0 < fd.size_fade(145, 1080) < 1)
            self.assertEqual(fd.size_fade(100 * 768 / 1080, 768), 1.)      # measured against a 1080-line picture
            self.assertEqual(fd.size_fade(130, 768), 0.)


if __name__ == '__main__':
    unittest.main()


class FilmPass(unittest.TestCase):
    def report(self, folder, faces):
        from freevideo_engine.report_card import FILE
        (folder / FILE).write_text(json.dumps(dict(faces=faces)), encoding='utf-8')

    def test_only_the_short_faces_are_redrawn_and_the_gain_is_said(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            self.report(folder, [dict(name='Ann', median=.69, passed=False), dict(name='Bob', median=.8, passed=True),
                                 dict(name='Cy', median=None, passed=False)])
            made = dict(face_detail=dict(people=[dict(name='Ann', before=.691, after=.769, kept=True)]))
            with mock.patch('freevideo_engine.report_card.take_folder', return_value=folder), \
                    mock.patch.object(fd, 'apply', return_value=made) as apply:
                note = fd.film_pass('http://x', root, root, 'take', set())
            self.assertEqual(apply.call_args.kwargs['only'], ['Ann'])
            self.assertEqual(note, 'Faces redrawn from the card photos: Ann 0.69 to 0.77')

    def test_a_take_that_passed_or_was_already_redrawn_is_left_alone(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            self.report(folder, [dict(name='Ann', median=.8, passed=True)])
            with mock.patch('freevideo_engine.report_card.take_folder', return_value=folder), \
                    mock.patch.object(fd, 'apply') as apply:
                self.assertIsNone(fd.film_pass('http://x', root, root, 'take', set()))
                self.report(folder, [dict(name='Ann', median=.6, passed=False)])
                (folder / fd.STATE).write_text('{}', encoding='utf-8')
                self.assertIsNone(fd.film_pass('http://x', root, root, 'take', set()))
            apply.assert_not_called()

    def test_the_switch(self):
        with mock.patch.dict('os.environ', {'FREEVIDEO_FILM_FACE_PASS': '0'}):
            self.assertFalse(fd.film_switch())
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertTrue(fd.film_switch())


class FilmReach(unittest.TestCase):
    def test_a_face_far_under_its_bar_is_left_to_the_judge(self):
        faces = dict(faces=[dict(name='Ann', median=.67, bar=.72, passed=False),
                            dict(name='Bob', median=.55, bar=.72, passed=False)])
        self.assertEqual(fd.short_faces(faces, fd.FILM_REACH), ['Ann'])
        self.assertEqual(fd.short_faces(faces), ['Ann', 'Bob'])
