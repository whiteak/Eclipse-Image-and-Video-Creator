"""Film look, transitions and the exposure check (freevideo_engine/film_look.py) and where films use them."""
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np

from freevideo_engine import film_look as fl


def picture(h=72, w=128, seed=0):
    """A colourful test frame: gradients and a bright patch."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    img = np.stack([x / w, y / h, 1 - x / w], axis=2) * 200 + rng.integers(0, 40, (h, w, 3))
    img[h // 3:h // 2, w // 3:w // 2] = 250
    return np.clip(img, 0, 255).astype(np.uint8)


def write_clip(path, frames, color, size=(128, 72), audio=True):
    import av
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('libx264', rate=24)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], 'yuv420p'
        sound = out.add_stream('aac', rate=48000, layout='stereo') if audio else None
        for i in range(frames):
            img = np.full((size[1], size[0], 3), color, np.uint8)
            img[:, (i * 3) % size[0]] = 255
            frame = av.VideoFrame.from_ndarray(img, format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
        if sound is not None:
            samples = int(frames / 24 * 48000)
            for start in range(0, samples, 1024):
                n = min(1024, samples - start)
                chunk = (np.sin(np.arange(start, start + n) / 20.)[None, :].repeat(2, 0) * .1).astype(np.float32)
                block = av.AudioFrame.from_ndarray(chunk, format='fltp', layout='stereo')
                block.sample_rate, block.pts, block.time_base = 48000, start, Fraction(1, 48000)
                for packet in sound.encode(block):
                    out.mux(packet)
            for packet in sound.encode():
                out.mux(packet)


def frame_count(path):
    import av
    with av.open(str(path)) as c:
        return sum(1 for _ in c.decode(video=0))


class Names(unittest.TestCase):
    def test_schema_lists_match(self):
        from freevideo_engine.agent import schema
        self.assertEqual(schema.TRANSITIONS, fl.TRANSITIONS)
        self.assertEqual(schema.LOOKS, fl.LOOKS)
        self.assertEqual(set(fl.PRESETS), set(fl.LOOKS))

    def test_unknown_names_refused(self):
        with self.assertRaises(ValueError):
            fl.check_look('sepia')
        with self.assertRaises(ValueError):
            fl.check_transition('wipe')
        self.assertEqual(fl.check_look(None), 'none')


class Looks(unittest.TestCase):
    def test_none_leaves_the_frame_alone(self):
        frame = picture()
        finisher = fl.Finisher('none')
        self.assertFalse(finisher.active)
        self.assertIs(finisher(frame, 3), frame)

    def test_every_look_changes_the_picture_and_keeps_its_shape(self):
        frame = picture()
        for look in fl.LOOKS[1:]:
            out = fl.Finisher(look)(frame, 1)
            self.assertEqual((out.shape, out.dtype), (frame.shape, np.uint8), look)
            self.assertGreater(np.abs(out.astype(int) - frame).mean(), 1, look)

    def test_modern_is_clean(self):
        finisher, frame = fl.Finisher('modern'), picture()
        self.assertTrue(np.array_equal(finisher(frame, 0), finisher(frame, 1)))   # no grain
        g = fl.PRESETS['modern']
        self.assertEqual((g['glow'], g['vignette'], g['grain'], g['sh'], g['hi']), (0, 0, 0, (0, 0, 0), (0, 0, 0)))

    def test_black_and_white_has_no_colour(self):
        out = fl.Finisher('noir')(picture(), 0).astype(int)
        self.assertLessEqual(np.abs(out[..., 0] - out[..., 2]).max(), 1)

    def test_grain_moves_from_frame_to_frame(self):
        finisher, frame = fl.Finisher('vintage'), picture()
        self.assertFalse(np.array_equal(finisher(frame, 0), finisher(frame, 1)))
        self.assertTrue(np.array_equal(finisher(frame, 5), fl.Finisher('vintage')(frame, 5)))  # same frame, same grain

    def test_lookup_table_grade_matches_the_full_grade(self):
        frame = picture()
        for look in ('cinema', 'noir', 'vintage'):
            g = fl.PRESETS[look]
            direct = fl.grade(fl.to_float(frame), g)
            table = fl._tone(fl.apply_lut(frame, fl.grade_lut(g)), g)
            self.assertLess(np.abs(direct - table).max(), 1e-5, look)

    def test_letterbox_only_on_a_wide_picture(self):
        wide = fl.Finisher('none', True)(picture(72, 128), 0)
        self.assertEqual(int(wide[:5].max()), 0)
        self.assertEqual(int(wide[-5:].max()), 0)
        self.assertGreater(int(wide[36].max()), 0)
        tall = picture(128, 72)
        self.assertTrue(np.array_equal(fl.Finisher('none', True)(tall, 0), tall))


class Transitions(unittest.TestCase):
    def test_every_kind_runs_from_one_shot_to_the_next(self):
        a, b = picture(seed=1), np.full((72, 128, 3), 30, np.uint8)
        for kind in fl.TRANSITIONS[1:]:
            for weight in (.05, .3, .5, .7, .95):
                out = fl.mix(a, b, weight, kind)
                self.assertEqual((out.shape, out.dtype), (a.shape, np.uint8), kind)
            # Near its end every transition shows mostly the next shot.
            late = fl.mix(a, b, .97, kind).astype(int)
            self.assertLess(np.abs(late - b).mean(), np.abs(late - a).mean(), kind)

    def test_fade_through_black_is_dark_in_the_middle(self):
        a = b = np.full((72, 128, 3), 200, np.uint8)
        self.assertLess(fl.mix(a, b, .5, 'fade_black').mean(), 10)

    def test_whip_does_not_wrap_the_far_edge_in(self):
        a = np.zeros((20, 100, 3), np.uint8)
        a[:, :10] = 255                       # bright only on the left edge
        out = fl.mix(a, a, .3, 'whip')
        self.assertLess(out[:, -10:].mean(), 30)   # moving left never brings the left edge in on the right


class Exposure(unittest.TestCase):
    def scores(self, frames):
        return [(i, fl.exposure_scores(fl.to_float(f))) for i, f in enumerate(frames)]

    def test_a_normal_picture_passes(self):
        self.assertEqual(fl.exposure_flags(self.scores([picture(seed=s) for s in range(4)])), [])

    def test_blown_out_and_murky(self):
        white = [np.full((40, 60, 3), 255, np.uint8)] * 4
        self.assertIn('blown_out', [f['check'] for f in fl.exposure_flags(self.scores(white))])
        dark = [np.full((40, 60, 3), 3, np.uint8)] * 4
        self.assertIn('murky', [f['check'] for f in fl.exposure_flags(self.scores(dark))])

    def test_one_bad_frame_is_not_enough(self):
        frames = [picture(seed=s) for s in range(5)] + [np.full((72, 128, 3), 255, np.uint8)]
        self.assertEqual(fl.exposure_flags(self.scores(frames)), [])

    def test_reads_a_video(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'grey.mp4'
            write_clip(path, 30, (128, 128, 128), audio=False)
            result = fl.exposure(path)
        self.assertEqual(len(result['frames']), fl.EXPOSURE_FRAMES)
        self.assertIn('dull', [f['check'] for f in result['flags']])

    def test_exposure_is_advice_in_the_take_checks(self):
        from freevideo_engine import report_card
        report = dict(faces=[], flags=[], exposure=dict(flags=[dict(check='murky', text='Too dark: most of it.')]))
        problems, notes = report_card.take_qa_part(report)
        self.assertEqual(problems, [])
        self.assertEqual(notes, ['Too dark: most of it'])


class Assemble(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.clips = []
        for n, color in enumerate(((200, 60, 40), (40, 160, 60), (40, 60, 200))):
            path = self.root / ('clip%d.mp4' % n)
            write_clip(path, 36, color)
            self.clips.append(dict(path=str(path)))

    def tearDown(self):
        self.folder.cleanup()

    def test_styled_transition_with_a_cut_where_the_shot_carries_on(self):
        from freevideo_engine.agent import media
        out = self.root / 'film.mp4'
        made = media.assemble(self.clips, out, transition='whip', transitions=['cut', 'whip'], transition_seconds=.5,
                              look='cinema', letterbox=True)
        self.assertEqual(made['transitions'], ['cut', 'whip'])
        self.assertEqual(made['frames'], 36 * 3 - 12)
        self.assertEqual(frame_count(out), made['frames'])
        self.assertEqual([round(c['output_start'] * 24) for c in made['clips']], [0, 36, 60])
        self.assertEqual((made['look'], made['letterbox']), ('cinema', True))
        self.assertTrue(made['has_audio'])

    def test_crossfade_everywhere_as_before(self):
        from freevideo_engine.agent import media
        made = media.assemble(self.clips, self.root / 'x.mp4', transition='crossfade', transition_seconds=.25)
        self.assertEqual(made['frames'], 36 * 3 - 2 * 6)
        self.assertEqual(made['transitions'], ['crossfade', 'crossfade'])
        self.assertEqual(made['look'], 'none')

    def test_bad_requests(self):
        from freevideo_engine.agent import media
        with self.assertRaises(ValueError):
            media.assemble(self.clips, self.root / 'y.mp4', transitions=['whip'])
        with self.assertRaises(ValueError):
            media.assemble(self.clips, self.root / 'y.mp4', look='sepia')
        with self.assertRaises(ValueError):
            media.assemble(self.clips[:2], self.root / 'y.mp4', transition='zoom', transition_seconds=2)


class Films(unittest.TestCase):
    def test_styled_moves_only_where_the_story_cuts(self):
        from freevideo_engine.agent.productions import join_finish
        state = dict(shots=[dict(continues=False), dict(continues=True), dict(continues=False)])
        join = dict(takes=['a', 'b', 'c'], transition='flash', look='warm', letterbox=True)
        self.assertEqual(join_finish(state, join), dict(look='warm', letterbox=True, transitions=['cut', 'flash']))
        self.assertEqual(join_finish(state, dict(takes=['a', 'b', 'c'], transition='crossfade')), {})

    def test_inserts_dissolve_in_and_out_of_a_film_joined_with_cuts(self):
        from freevideo_engine.agent.productions import join_finish, INSERT_DISSOLVE
        play = dict(characters=dict(s=dict(name='Scarlett')), shots=[
            dict(id='a', action='Scarlett sits on the bed.'), dict(id='b', action='The app screen scrolls through matches.'),
            dict(id='c', action='Scarlett smiles.', lines=[dict(who='s', line='Hi.')]), dict(id='d', action='Scarlett waves.')])
        state = dict(screenplay=play, shots=[dict(id=k) for k in 'abcd'])
        made = join_finish(state, dict(takes=list('abcd'), transition='cut'))
        self.assertEqual(made, dict(transitions=['crossfade', 'crossfade', 'cut'], transition_seconds=INSERT_DISSOLVE))
        play['shots'][1]['action'] = 'Scarlett scrolls on her phone.'
        self.assertEqual(join_finish(state, dict(takes=list('abcd'), transition='cut')), {})

    def test_a_film_joins_with_its_screenplay_finish(self):
        from copy import deepcopy
        from freevideo_engine.agent import drama, production
        from freevideo_engine.agent.productions import join_finish
        play = dict(deepcopy(drama.EXAMPLE), look='cinema', transition='whip')
        state = production.new('d1', dict(screenplay=play), now='2026-11-30T00:00:00Z')
        kids = lambda: {t['job']: dict(status='succeeded', id='j%012x' % i, result={})
                        for i, t in enumerate(t for shot in state['shots'] for t in shot['takes'])}
        for step in range(6):
            production.advance(state, kids(), now='2026-11-30T00:00:0%dZ' % step)
            for shot in state['shots']:
                if shot['takes'] and not shot.get('chosen'):
                    production.choose(state, shot['id'], shot['takes'][0]['take'], by='agent', now='2026-11-30T00:00:0%dZ' % step)
        production.finish(state, by='agent', now='2026-11-30T00:01:00Z')
        join = next(a['join'] for a in production.advance(state, kids(), now='2026-11-30T00:01:01Z') if 'join' in a)
        self.assertEqual((join['transition'], join['look']), ('whip', 'cinema'))
        self.assertEqual(join_finish(state, join), dict(look='cinema', transitions=['cut', 'whip']))  # shot 2 continues
        production.finish(state, by='user', look='noir', transition='crossfade', now='2026-11-30T00:01:02Z')
        self.assertEqual(state['joins'][-1]['look'], 'noir')
        with self.assertRaises(production.ProductionError):
            production.finish(state, by='user', look='sepia', now='2026-11-30T00:01:03Z')

    def test_screenplay_checks_the_finish(self):
        from freevideo_engine.agent import drama
        play = dict(drama.EXAMPLE, look='sepia', transition='wipe', letterbox='yes')
        with self.assertRaises(drama.Screenplay) as caught:
            drama.check(play)
        paths = {p['path'] for p in caught.exception.problems}
        self.assertTrue({'/look', '/transition', '/letterbox'} <= paths)
        drama.check(dict(drama.EXAMPLE, look='noir', transition='whip', letterbox=True))

    def test_assemble_request_accepts_the_finish(self):
        from freevideo_engine.agent import spec
        value = dict(kind='assemble', clips=['j0123456789ab', 'j0123456789ac'], transition='luma', look='dream', letterbox=True,
                     transitions=['luma'])
        spec.check(value, local=True)
        normal = spec.normalize(value)
        self.assertEqual((normal['look'], normal['letterbox'], normal['transitions']), ('dream', True, ['luma']))
        with self.assertRaises(spec.SpecError):
            spec.check(dict(value, look='sepia'), local=True)


if __name__ == '__main__':
    unittest.main()
