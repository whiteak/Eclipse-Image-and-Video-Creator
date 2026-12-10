"""Report Card checks that run without ComfyUI, a GPU or insightface: python -m unittest freevideo_engine.report_card.tests.test_report_card"""
import json
import tempfile
import unittest
import os
from unittest import mock
from pathlib import Path

import numpy as np

from freevideo_engine import report_card as rc


# These marks were set on buffalo_l's scale; AuraFace (the default) reads them through report_card.AURAFACE_SCALE.
_PIN = mock.patch.dict(os.environ, {'FREEVIDEO_FACE_MODEL': 'buffalo_l'})


def setUpModule():
    _PIN.start()


def tearDownModule():
    _PIN.stop()


def picture(seed):
    return np.random.default_rng(seed).uniform(40, 200, (36, 64)).astype(np.float32)


def scene(seed, n, drift=0.):
    """n frames of one picture with a little grain, slowly dissolving into another one when drift is set."""
    rng = np.random.default_rng(seed + 100)
    start, end = picture(seed), picture(seed + 50)
    return np.stack([start + (end - start) * min(1., i * drift / 10) + rng.normal(0, 1.5, start.shape) for i in range(n)])


class FrameFlags(unittest.TestCase):
    def checks(self, frames):
        return [f['check'] for f in rc.frame_flags(frames, 24.)]

    def test_clean_take_has_no_flags(self):
        self.assertEqual(self.checks(scene(1, 48, drift=0.1)), [])

    def test_frame_zero_pop(self):
        frames = scene(1, 48, drift=0.1)
        frames[0] = scene(2, 1)[0]
        self.assertEqual(self.checks(frames), ['pop'])

    def test_cut_mid_take_and_last_frame_pop(self):
        frames = np.concatenate([scene(1, 30, 0.1), scene(3, 30, 0.1)])
        frames[-1] = scene(4, 1)[0]
        flags = rc.frame_flags(frames, 24.)
        self.assertEqual([f['check'] for f in flags], ['end_pop', 'cut'])
        self.assertEqual(flags[1]['frame'], 30)

    def test_flicker(self):
        frames = scene(1, 48, drift=0.1)
        frames[20] += 12
        self.assertEqual(self.checks(frames), ['flicker'])

    def test_back_to_start(self):
        frames = scene(1, 60, drift=.3)         # dissolves away from the opening picture...
        frames[45:] = frames[:15]               # ...and is suddenly back
        self.assertEqual(rc.return_to_start(frames), 45)


class Motion(unittest.TestCase):
    def test_reversal(self):
        self.assertIsNone(rc.reversal([0, .1, .2, .3, .35], .15))
        self.assertEqual(rc.reversal([0, .1, .2, .3, .2, .1], .15), 3)
        self.assertEqual(rc.reversal([0, -.2, -.05], .15), 1)

    def test_walk_back_split_at_cuts(self):
        track = [dict(t=float(t), x=500, size=s) for t, s in enumerate([100, 130, 170, 220, 100, 130, 170])]
        self.assertEqual([f['check'] for f in rc.motion_flags({'A': track}, 1000)], ['walk_back'])
        self.assertEqual(rc.motion_flags({'A': track}, 1000, cuts=[4.]), [])

    def test_assign_keeps_one_face_per_card_and_drops_strangers(self):
        samples = [dict(t=0., faces=[dict(name='A', score=.8, box=[0, 0, 100, 100]),
                                     dict(name='A', score=.5, box=[200, 0, 300, 100]),
                                     dict(name='A', score=.1, box=[400, 0, 500, 100]),
                                     dict(name='A', score=.9, box=[0, 0, 40, 40])])]
        tracks, small = rc.assign(samples, ['A'])
        self.assertEqual([p['score'] for p in tracks['A']], [.8])
        self.assertEqual(small, 1)

    def test_a_face_that_matches_nobody_counts_against_the_card(self):
        # The person on screen no longer looks like the card at all: scored low, not left out as "no face".
        samples = [dict(t=float(i), faces=[dict(name='A', score=.12, box=[100, 100, 400, 500])]) for i in range(6)]
        tracks, _ = rc.assign(samples, ['A'], strangers=True)
        summary = rc.face_summary(dict(name='A', bar=.72), tracks['A'])
        self.assertFalse(summary['passed'])
        self.assertEqual((summary['median'], summary['lost']), (.12, 6))
        self.assertEqual(rc.take_qa_part(dict(faces=[summary], flags=[]))[0], ["A's face 0.12, under 0.72"])
        # A second with a real match keeps it; the stranger beside them is not counted then.
        both = [dict(t=0., faces=[dict(name='A', score=.8, box=[0, 0, 100, 100]), dict(name='A', score=.1, box=[200, 0, 300, 100])])]
        self.assertEqual([p['score'] for p in rc.assign(both, ['A'], strangers=True)[0]['A']], [.8])

    def test_only_cast(self):
        import tempfile
        from pathlib import Path
        one = [dict(t=0., faces=[dict(name='A', score=.1, box=[0, 0, 100, 100])])]
        two = [dict(t=0., faces=[dict(name='A', score=.1, box=[0, 0, 100, 100]), dict(name='A', score=.1, box=[200, 0, 300, 100])])]
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(rc.only_cast(folder, ['A'], one))           # no prompt saved
            self.assertFalse(rc.only_cast(folder, ['A'], two))          # more faces than cards: someone else is there
            self.assertFalse(rc.only_cast(folder, [], one))
            Path(folder, 'prompt.txt').write_text('[Shot 1] x. <Subject 1> and Ben are the only people in the frame; the space', encoding='utf-8')
            self.assertFalse(rc.only_cast(folder, ['A'], one))          # Ben has no card
            Path(folder, 'prompt.txt').write_text('[Shot 1] x. <Subject 1> is the only person in the frame; the space', encoding='utf-8')
            self.assertTrue(rc.only_cast(folder, ['A'], one))
            Path(folder, 'prompt.txt').write_text('[Shot 1] x. A is the only person in the frame; the space', encoding='utf-8')
            self.assertTrue(rc.only_cast(folder, ['A'], one))

    def test_face_summary(self):
        card = dict(name='A', bar=.72)
        summary = rc.face_summary(card, [dict(score=s) for s in (.6, .75, .8)])
        self.assertTrue(summary['passed'])
        self.assertEqual(summary['median'], .75)
        self.assertIsNone(rc.face_summary(card, [])['passed'])


class Cards(unittest.TestCase):
    def test_cards_found_from_reference_path_prompt_and_lora(self):
        with tempfile.TemporaryDirectory() as root:
            out, inp = Path(root, 'out'), Path(root, 'in')
            store = out / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            (inp / 'refs').mkdir(parents=True)
            (inp / 'refs' / 'face.png').write_bytes(b'x')
            (inp / 'lora-studio').mkdir()
            for identity, name in (('c1', 'Ada'), ('c2', 'Ben'), ('c3', 'Cal'), ('c4', 'Dee')):
                card = dict(id=identity, kind='character', name=name, images=[
                    dict(media=dict(file='refs/face.png'), label='face'), dict(media=dict(file='refs/face.png'), label='back')])
                (store / (identity + '.json')).write_text(json.dumps(dict(card=card)))
            (inp / 'lora-studio' / 'links.json').write_text(json.dumps({'c3': dict(lora='lora-studio\\cal.safetensors')}))
            take = out / 'FreeVideo' / '2026-01-01' / ('0' * 32)
            take.mkdir(parents=True)
            (take / 'media.json').write_text(json.dumps(dict(references=[dict(path='C:\\in\\freevideo\\agent\\c1\\s.png')],
                                                             loras=[dict(path='C:\\models\\loras\\lora-studio\\cal.safetensors')])))
            (take / 'prompt.txt').write_text('<Subject 1> is Ben: a man.')
            cards = rc.cast_cards(out, inp, take)
            self.assertEqual(sorted(c['name'] for c in cards), ['Ada', 'Ben', 'Cal'])
            self.assertEqual(len(cards[0]['pictures']), 1)   # the back view is left out
            self.assertEqual(cards[0]['bar'], rc.DEFAULT_BAR)
            self.assertEqual([c['name'] for c in rc.cast_cards(out, inp, take, ['c4'])][0], 'Dee')


class Look(unittest.TestCase):
    def test_frames_skip_the_pops(self):
        from freevideo_engine.report_card.look import frame_times
        self.assertEqual(frame_times(362, 24.), [3, 122, 241, 360])

    def test_questions_and_answers(self):
        from freevideo_engine.prompt_vlm.rules import ask_request
        from freevideo_engine.report_card.look import questions, read_answers
        cards = [dict(id='c1', name='Ada', description='a red dress', _asked=True), dict(id='c2', name='Ben', description='')]
        request = questions(['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'], cards, {'c2': dict(prompt_suffix='a black suit')})
        ask_request(request)   # the picture reader accepts it as is
        self.assertEqual(len(request['questions']), 5)
        cards[1]['_asked'] = True
        answers = [dict(text='{"counts": [2, 2, 3, 2]}'), dict(text='```json\n{"problems": []}\n```'),
                   dict(text='{"changes": [{"frame": 2, "what": "floor turns white"}]}'),
                   dict(text='{"differences": []}'), dict(text='not json')]
        flags, notes = read_answers(request, answers, [3, 122, 241, 360], 24., cards)
        self.assertEqual([f['check'] for f in flags], ['people', 'changes'])
        self.assertIn('5.1 s', flags[1]['text'])
        self.assertEqual(len(notes), 1)


class Speech(unittest.TestCase):
    def test_lines_heard_and_digits(self):
        from freevideo_engine.report_card.speech import line_flags
        words = [dict(text=w, start=i * .4, end=i * .4 + .3) for i, w in enumerate('Welcome to CiviSins Entertainment.'.split())]
        flags = line_flags(['Welcome to 7 Sins Entertainment.'], words)
        self.assertEqual([f['check'] for f in flags], ['digits', 'line'])
        good = [dict(text=w, start=i * .4, end=i * .4 + .3) for i, w in enumerate('Welcome to Seven Sins Entertainment.'.split())]
        self.assertEqual(line_flags(['Welcome to Seven Sins Entertainment.'], good), [])
        self.assertEqual([f['check'] for f in line_flags(['Hello there.'], [])], ['line'])

    def test_lip_lag(self):
        from freevideo_engine.report_card.speech import lip_lag, sync_flags, voice_span
        rng = np.random.default_rng(0)
        mouth = np.convolve(rng.random(120), np.ones(3) / 3, 'same')
        voice = np.roll(mouth, 3)                        # the voice three frames after the lips
        self.assertEqual(lip_lag(list(mouth), voice)[0], 3)
        flags, _ = sync_flags((3, .9), 24.)
        self.assertEqual(flags[0]['ms'], 125)
        self.assertIn('earlier', flags[0]['text'])
        self.assertEqual(sync_flags((1, .9), 24.)[0], [])
        self.assertIsNone(lip_lag([None] * 60, voice))
        self.assertEqual(voice_span([dict(start=1., end=4.)], 24., 200), [16, 103])
        self.assertIsNone(voice_span([], 24., 200))


class BestTake(unittest.TestCase):
    def test_take_qa_part_and_score(self):
        weak = dict(passed=False, faces=[dict(name='Ada', median=.6, bar=.72, passed=False)],
                    flags=[dict(check='pop', text='Frame-0 pop.'), dict(check='walk_back', text='Ada walks back.')])
        problems, notes = rc.take_qa_part(weak)
        self.assertEqual(problems, ["Ada's face 0.60, under 0.72", 'Ada walks back'])
        self.assertEqual(notes, ['Frame-0 pop'])
        good = dict(passed=True, faces=[dict(name='Ada', median=.8, bar=.72, passed=True)], flags=[])
        close = dict(passed=False, faces=[dict(name='Ada', median=.9, bar=.72, passed=True)], flags=[dict(check='pop', text='p')])
        ranked = sorted([weak, close, good], key=rc.score, reverse=True)
        self.assertEqual(ranked, [good, close, weak])


class FilmGate(unittest.TestCase):
    def test_unplanned_cut_is_a_problem_only_where_no_cut_was_asked(self):
        report = dict(flags=[dict(check='cut', t=4.0, text='Hard cut at 4.0 s.')])
        self.assertEqual(rc.unplanned_cuts(report, []), [4.0])
        self.assertEqual(rc.unplanned_cuts(report, [4.3]), [])            # the prompt asks for a cut there
        self.assertEqual(rc.unplanned_cuts(report, [], seen=[1.0]), [])   # the other check saw no cut there
        self.assertEqual(rc.unplanned_cuts(report, [], seen=[3.8]), [4.0])

    def test_a_check_that_could_not_run_is_said(self):
        report = dict(faces=[], flags=[], notes=['Faces not checked: No face checker.', 'Heard: "hello"'])
        problems, notes = rc.take_qa_part(report)
        self.assertEqual((problems, notes), ([], ['Faces not checked: No face checker']))
        self.assertEqual(rc.unchecked(notes), ['faces'])
        self.assertEqual(rc.unchecked(['Speech not checked: x', "Ada's face 0.80"]), ['speech'])


class Continuity(unittest.TestCase):
    def test_skin_colour(self):
        from freevideo_engine.report_card.continuity import skin_colour
        frame = np.zeros((60, 60, 3), np.uint8)
        frame[:30] = (200, 140, 110)                     # warm skin tone on top, black below
        sat, luma = skin_colour([frame])
        self.assertAlmostEqual(sat, 0.45, places=2)
        self.assertLess(luma, 80)
        self.assertIsNone(skin_colour([np.zeros((60, 60, 3), np.uint8)])[0])

    def test_colour_flags(self):
        from freevideo_engine.report_card.continuity import colour_flags
        shots = [dict(sat=.5, luma=50.), dict(sat=.51, luma=52.), dict(sat=.4, luma=49.), dict(sat=None, luma=90.)]
        self.assertEqual([(f['check'], f['shot']) for f in colour_flags(shots)], [('colour', 3), ('brightness', 4)])

    def test_line_flags(self):
        from freevideo_engine.report_card.continuity import line_flags, sides
        track = {'Ada': [dict(t=0., x=.2), dict(t=9., x=.3)], 'Ben': [dict(t=0., x=.7), dict(t=9., x=.8)]}
        self.assertEqual(sides(track, 9., True), {'Ada': .3, 'Ben': .8})
        kept = [({'Ada': .2, 'Ben': .7}, {'Ada': .3, 'Ben': .8}), ({'Ada': .25, 'Ben': .75}, {})]
        swapped = [({}, {'Ada': .3, 'Ben': .8}), ({'Ada': .75, 'Ben': .25}, {})]
        self.assertEqual(line_flags(kept), [])
        self.assertEqual([f['check'] for f in line_flags(swapped)], ['crossed_line'])


class LongTake(unittest.TestCase):
    def test_long_take_notes(self):
        from freevideo_engine.chain_plan import long_take_notes
        self.assertEqual(long_take_notes(15.), [])
        self.assertEqual(len(long_take_notes(29.)), 1)
        self.assertEqual(len(long_take_notes(29., last_frame=True)), 2)
        self.assertEqual(long_take_notes(29., last_frame=True, parts=2), [])
        self.assertEqual(long_take_notes(25., text='She walks toward the camera the whole time.'), [])
        self.assertEqual(len(long_take_notes(29., text='0-6 s he waits. 19-24 s she turns. 24-29 s she leaves.')), 1)
        self.assertEqual(len(long_take_notes(25., last_frame=True, text='steady walk')), 1)


class SpokenNumbers(unittest.TestCase):
    def test_spell(self):
        from freevideo_engine.spoken_numbers import spell_line, spell_spoken, words
        self.assertEqual([words(n) for n in (7, 21, 115, 1999)], ['seven', 'twenty-one', 'one hundred and fifteen', 'nineteen ninety-nine'])
        self.assertEqual(spell_line('Welcome to 7 Sins Entertainment.'), 'Welcome to Seven Sins Entertainment.')
        self.assertEqual(spell_line('3 drinks at 9.'), 'Three drinks at nine.')
        self.assertEqual(spell_line('Call 0412, $5 each, 9:30, 3D, 2.5 m.'), 'Call 0412, $5 each, 9:30, 3D, 2.5 m.')
        prompt = 'A neon sign reads "Open 24 hours". She smiles and says "Welcome to 7 Sins Entertainment."'
        text, changed = spell_spoken(prompt)
        self.assertIn('"Open 24 hours"', text)
        self.assertIn('Welcome to Seven Sins Entertainment.', text)
        self.assertEqual(len(changed), 1)


class Drafts(unittest.TestCase):
    def test_retake_once_then_finish_best(self):
        from unittest import mock
        from freevideo_engine.report_card import drafts

        class Jobs:
            def __init__(self):
                self.rows, self.specs = {}, []

            def submit(self, spec, takes=1):
                self.specs.append((spec, takes))
                made = []
                for _ in range(takes):
                    identity = 'j%012x' % len(self.rows)
                    self.rows[identity] = dict(id=identity, status='succeeded',
                                               result=dict(library_id='2026-01-01/%032x' % len(self.rows)))
                    made.append(self.rows[identity])
                return made

            def get(self, identity):
                return self.rows[identity]

        def card(identity, passed=False, median=.6):
            return dict(id=identity, passed=passed, faces=[dict(name='A', median=median, bar=.72, passed=passed)], flags=[])
        jobs = Jobs()
        ranked = lambda root, inputs, ids: [card(i, median=.5 + int(i[-1], 16) / 100) for i in ids]
        with mock.patch.object(rc, 'rank', ranked), mock.patch.object(rc, 'build', lambda *a: card(a[2], True)):
            final = drafts.run(jobs, dict(prompt='p', seed=4, takes=2), 2, 'o', 'i')
        self.assertEqual([t for _, t in jobs.specs], [2, 2, 1])          # two rounds of drafts, then one finish
        self.assertTrue(jobs.specs[0][0]['preview'])
        self.assertNotIn('seed', jobs.specs[0][0])
        self.assertEqual(jobs.specs[2][0], dict(kind='generate', refine_from='2026-01-01/%032x' % 3))
        self.assertEqual(final, '2026-01-01/%032x' % 4)


    def test_draft_ok(self):
        from freevideo_engine.report_card.drafts import draft_ok
        face = lambda m: dict(name='A', median=m, bar=.72, passed=m >= .72)
        self.assertTrue(draft_ok(dict(faces=[face(.66)], flags=[dict(check='pop', text='p')])))
        self.assertFalse(draft_ok(dict(faces=[face(.55)], flags=[])))
        self.assertFalse(draft_ok(dict(faces=[face(.8)], flags=[dict(check='walk_back', text='w')])))


class LoRAStartStep(unittest.TestCase):
    def test_gate_skips_branches_for_the_first_steps(self):
        try:
            import torch
        except ImportError:
            self.skipTest('needs torch')
        from freevideo_engine import lora_online
        module = torch.nn.Module()
        branch = torch.nn.Module()
        branch.register_buffer('a', torch.ones(1, 2))
        branch.register_buffer('b', torch.ones(2, 1))
        branch.scale = 1.
        module._freevideo_lora = torch.nn.ModuleList([branch])
        raw = torch.ones(1, 2)
        lora_online.gate(2)
        outputs = []
        for _ in range(3):
            outputs.append(lora_online.apply(module, raw, torch.zeros(1, 2)).sum().item())
            lora_online.step_done()
        self.assertEqual(outputs, [0., 0., 4.])
        lora_online.gate(0)
        self.assertEqual(lora_online.apply(module, raw, torch.zeros(1, 2)).sum().item(), 4.)

    def test_start_step_from_stack_to_media(self):
        from freevideo_engine.comfy_assets import resolve_loras
        rows = resolve_loras(json.dumps([dict(name='a.safetensors', strength=1., start_step=3),
                                         dict(name='b.safetensors', strength=.5)]), ['a.safetensors', 'b.safetensors'],
                             lambda name: Path(tempfile.gettempdir(), name))
        self.assertEqual([r.get('start_step') for r in rows], [3, None])
        with self.assertRaises(ValueError):
            resolve_loras(json.dumps([dict(name='a.safetensors', start_step=40)]), ['a.safetensors'], lambda n: n)

    def test_media_request_keeps_start_step(self):
        from freevideo_engine.media_request import read as read_media
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'media.json')
            path.write_text(json.dumps(dict(version=1, lora_start_step=3)))
            self.assertEqual(read_media(path).get('lora_start_step'), 3)


class Ensemble(unittest.TestCase):
    def test_plan_and_graph(self):
        from freevideo_engine import ensemble
        ada = dict(id='a', name='Ada', images=[dict(media=dict(file='a/face.png'), label='face'), dict(media=dict(file='a/id.png'), label='other')])
        ben = dict(id='b', name='Ben', images=[dict(media=dict(file='b/front.png'), label='front')])
        pictures, head = ensemble.plan([ada, ben], {'a': dict(first_frames=dict(waist='a/waist.png'))}, 'open.png')
        # Faces first, then second photos, then outfits (11 Dec 2026), so a third or fourth person keeps a face.
        self.assertEqual(pictures, ['open.png', 'a/face.png', 'b/front.png', 'a/id.png', 'a/waist.png'])
        self.assertIn('<Subject 1> is Ada: face <Picture 2> and <Picture 4>, outfit exactly as in <Picture 5>.', head)
        self.assertIn('<Subject 2> is Ben: face <Picture 3>, outfit exactly as in <Picture 3>.', head)
        self.assertEqual(ensemble.frames_for(10), 243)
        g = ensemble.graph('p', pictures, 832, 1472, 10, 1, turbo=True)
        self.assertEqual(g['sched']['inputs']['steps'], 4)
        self.assertEqual(g['ref']['inputs']['ref_images.ref_image_4'], ['img4', 0])
        self.assertEqual(g['anchor']['inputs']['image'], ['img0', 0])
        g = ensemble.graph('p', pictures, 832, 1472, 10, 1, turbo=True, fusion=True)
        self.assertEqual((g['sched']['inputs']['steps'], g['sampler']['inputs']['sampler_name']), (8, 'euler'))
        self.assertEqual(g['turbo']['inputs']['lora_name'], ensemble.FUSION)
        self.assertEqual(g['shift']['inputs'], dict(model=['turbo', 0], shift_video=12., shift_audio=3.))
        self.assertEqual(g['guider']['inputs']['model'], ['shift', 0])
        self.assertNotIn('shift', ensemble.graph('p', pictures, 832, 1472, 10, 1, fusion=True))

    def test_voices(self):
        from freevideo_engine import ensemble
        ada = dict(id='a', name='Ada', images=[dict(media=dict(file='a/face.png'), label='face')], voice=dict(clip=dict(file='a/voice.wav')))
        ben = dict(id='b', name='Ben', images=[dict(media=dict(file='b/face.png'), label='face')])
        _, head = ensemble.plan([ada, ben], {}, 'open.png', voices=True)
        self.assertIn('<Subject 1> is Ada: face <Picture 2>, voice <Audio 1>.', head)
        self.assertNotIn('Audio', head.split('<Subject 2>')[1])
        self.assertNotIn('Audio', ensemble.plan([ada, ben], {}, 'open.png')[1])
        rows = __import__('json').loads(ensemble.engine_graph('p', ['open.png'], 832, 1472, 10, 1, voices=['a/voice.wav'])['media']['inputs']['assets'])
        self.assertEqual(rows[-1], dict(file='a/voice.wav', role='reference', enabled=True))

    def test_neutral_blacks(self):
        from PIL import Image
        from freevideo_engine.ensemble import neutral_blacks
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder, 'a.png'), Path(folder, 'b.png')
            image = Image.new('RGB', (2, 1)); image.putpixel((0, 0), (40, 20, 45)); image.putpixel((1, 0), (220, 160, 130))
            image.save(src)
            out = Image.open(neutral_blacks(src, dst)).convert('HSV')
            self.assertLess(out.getpixel((0, 0))[1], Image.open(src).convert('HSV').getpixel((0, 0))[1] / 2)
            self.assertEqual(out.getpixel((1, 0))[1], Image.open(src).convert('HSV').getpixel((1, 0))[1])

    def test_takes_keep_the_best_first(self):
        from unittest import mock
        from freevideo_engine import ensemble
        def fake_run(url, o, i, body, identity, update):
            median = {111: .6, 1111: .8, 2111: .7}[body['seed']]
            return dict(phase='complete', video='v%d' % body['seed'], take='t%d' % body['seed'],
                        report=dict(passed=median > .72, faces=[dict(name='A', median=median, bar=.72, passed=median > .72)], flags=[]))
        with mock.patch.object(ensemble, 'run', fake_run):
            out = ensemble.takes('u', 'o', 'i', dict(seed=111, takes=3), 'id')
        self.assertEqual(out['take'], 't1111')
        self.assertEqual([r['take'] for r in out['results']], ['t1111', 't2111', 't111'])

    def test_build_hybrid(self):
        try:
            import torch
        except ImportError:
            self.skipTest('needs torch')
        from safetensors.torch import save_file, load_file
        from freevideo_engine import ensemble
        with tempfile.TemporaryDirectory() as folder:
            def model(value):
                tensors = {'blocks.%d.adaln_proj.linear.%s' % (i, k): torch.full((2,), value + i) for i in range(50) for k in ('weight', 'bias')}
                tensors['blocks.30.mlp.fc1.weight'] = torch.full((2,), value)
                return tensors
            save_file(model(0.), Path(folder, ensemble.FL2VA)); save_file(model(1000.), Path(folder, ensemble.REF2VA))
            out = load_file(ensemble.build_hybrid(folder))
            self.assertEqual(out['blocks.24.adaln_proj.linear.weight'][0].item(), 24.)
            self.assertEqual(out['blocks.25.adaln_proj.linear.bias'][0].item(), 1025.)
            self.assertEqual(out['blocks.30.mlp.fc1.weight'][0].item(), 0.)


class TrimOpening(unittest.TestCase):
    def test_a_film_take_is_trimmed_only_when_it_opens_with_a_jump(self):
        from unittest import mock
        clean = dict(fps=24, faces=[], flags=[dict(check='cut', t=3., text='c')])
        with mock.patch.object(rc, 'saved', lambda o, i: clean), mock.patch.object(rc, 'trim_opening') as trim:
            self.assertFalse(rc.trim_film_take('o', 'i', 'x'))
            trim.assert_not_called()
        popped = dict(fps=24, faces=[], flags=[dict(check='pop', frame=2, text='p')])
        with mock.patch.object(rc, 'saved', lambda o, i: popped), \
                mock.patch.object(rc, 'trim_opening', lambda o, i, t: dict(popped, flags=[], trimmed_frames=3)):
            self.assertTrue(rc.trim_film_take('o', 'i', 'x'))
        with mock.patch.object(rc, 'saved', lambda o, i: dict(popped, flags=[dict(check='pop', frame=9, text='late')])), \
                mock.patch.object(rc, 'trim_opening', lambda o, i, t: popped):   # too late to be a pop: nothing cut
            self.assertFalse(rc.trim_film_take('o', 'i', 'x'))

    def test_cuts_only_an_early_pop_and_keeps_the_original(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, 'FreeVideo', '2026-01-01', '0' * 32)
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'old')
            cut = []
            report = dict(fps=24, faces=[], flags=[dict(check='pop', frame=2, text='p')])
            with mock.patch.object(rc, 'saved', lambda o, i: report),                  mock.patch.object(rc, 'build', lambda o, i, t, c=(): dict(fps=24, faces=[], flags=[dict(check='pop', frame=1, text='p')] if len(cut) == 1 else [])),                  mock.patch('freevideo_engine.agent.media.assemble', lambda clips, out, master=False: (cut.append(clips[0]['start']), Path(out).write_bytes(b'new'))):
                out = rc.trim_opening(root, root, '2026-01-01/' + '0' * 32)
            self.assertEqual(out['trimmed_frames'], 5)            # 3, then 2 more for the rest of the blend
            self.assertEqual([float(c) for c in cut], [3 / 24, 5 / 24])
            self.assertEqual((folder / 'video.mp4').read_bytes(), b'new')
            self.assertEqual((folder / 'video.untrimmed.mp4').read_bytes(), b'old')
            late = dict(fps=24, faces=[], flags=[dict(check='pop', frame=9, text='p')])
            with mock.patch.object(rc, 'saved', lambda o, i: late):
                self.assertIs(rc.trim_opening(root, root, '2026-01-01/' + '0' * 32), late)


class LineUpVoice(unittest.TestCase):
    ID = '2026-01-01/' + '0' * 32

    def test_shifts_from_the_original_by_the_running_total(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, 'FreeVideo', '2026-01-01', '0' * 32)
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'old')
            moves = []
            def shift(source, out, seconds):
                moves.append((Path(source).name, seconds)); Path(out).write_bytes(b'new')
            first = dict(fps=24, faces=[], flags=[dict(check='lip_sync', frames=2, ms=83, text='late')])
            second = dict(fps=24, faces=[], flags=[dict(check='lip_sync', frames=-1, ms=-42, text='early')])
            with mock.patch.object(rc, 'saved', lambda o, i: first), mock.patch.object(rc, 'build', lambda o, i, t, c=(): dict(second)), \
                    mock.patch('freevideo_engine.agent.media.shift_audio', shift):
                out = rc.line_up_voice(root, root, self.ID)
            self.assertEqual(out['voice_shift_ms'], -83)
            self.assertEqual((folder / 'video.unsynced.mp4').read_bytes(), b'old')
            self.assertEqual((folder / 'video.mp4').read_bytes(), b'new')
            out['voice_shift_ms'] = -83
            with mock.patch.object(rc, 'saved', lambda o, i: out), mock.patch.object(rc, 'build', lambda o, i, t, c=(): dict(fps=24, faces=[], flags=[])), \
                    mock.patch('freevideo_engine.agent.media.shift_audio', shift):
                again = rc.line_up_voice(root, root, self.ID)
            self.assertEqual(moves, [('video.unsynced.mp4', -0.083), ('video.unsynced.mp4', -0.041)])
            self.assertEqual(again['voice_shift_ms'], -41)
            self.assertEqual((folder / 'video.unsynced.mp4').read_bytes(), b'old')

    def test_nothing_to_do_without_a_sync_flag(self):
        from unittest import mock
        report = dict(fps=24, faces=[], flags=[dict(check='pop', frame=1, text='p')])
        with tempfile.TemporaryDirectory() as root, mock.patch.object(rc, 'saved', lambda o, i: report):
            self.assertIs(rc.line_up_voice(root, root, self.ID), report)

    def test_shift_audio_moves_the_sound_and_keeps_picture_and_graph(self):
        try:
            import av
        except ImportError:
            self.skipTest('PyAV is not installed')
        from fractions import Fraction
        from freevideo_engine.agent.media import shift_audio
        rate = 48000
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder, 'in.mp4'), Path(folder, 'out.mp4')
            with av.open(str(source), 'w', format='mp4', options={'movflags': 'use_metadata_tags'}) as writer:
                writer.metadata['prompt'] = '{"1": {}}'
                video = writer.add_stream('libx264', rate=24); video.width, video.height, video.pix_fmt = 64, 48, 'yuv420p'
                sound = writer.add_stream('aac', rate=rate, layout='stereo')
                for i in range(48):
                    frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 5, np.uint8), format='rgb24')
                    writer.mux(video.encode(frame))
                writer.mux(video.encode(None))
                samples = np.zeros((2, 2 * rate), np.float32); samples[:, rate:rate + 2400] = .8   # a burst at 1.0 s
                for begin in range(0, samples.shape[1], 1024):
                    chunk = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples[:, begin:begin + 1024]), format='fltp', layout='stereo')
                    chunk.sample_rate, chunk.pts, chunk.time_base = rate, begin, Fraction(1, rate)
                    writer.mux(sound.encode(chunk))
                writer.mux(sound.encode(None))
            def burst(path):
                with av.open(str(path)) as container:
                    resampler = av.AudioResampler(format='fltp', layout='mono', rate=rate)
                    data = np.concatenate([c.to_ndarray()[0] for f in container.decode(audio=0) for c in resampler.resample(f)])
                    return np.argmax(np.abs(data) > .3) / rate, container.metadata.get('prompt'), container.streams.video[0].frames
            start, _, frames = burst(source)
            self.assertEqual(shift_audio(source, out, -.25), -12000)
            moved, graph, out_frames = burst(out)
            self.assertAlmostEqual(moved, start - .25, delta=.01)
            self.assertEqual((graph, out_frames), ('{"1": {}}', frames))


class ExtensionGuard(unittest.TestCase):
    def test_redo_only_for_cuts_and_drift_back(self):
        from unittest import mock
        moving = scene(1, 48, drift=.3)
        def frames(path):
            return 24., {'open': moving[:20], 'cut': np.concatenate([moving[20:44], scene(9, 24)]),
                         'back': np.concatenate([moving[30:], moving[:20]]), 'ok': moving[20:]}[str(path)]
        with mock.patch.object(rc, 'small_frames', frames), mock.patch.object(rc, 'run_faces', side_effect=rc.Unavailable('x')):
            self.assertTrue(rc.drifted('cut', 'open')[1])
            self.assertTrue(rc.drifted('back', 'open')[1])
            self.assertIsNone(rc.drifted('ok', 'open'))


class BrandFinisher(unittest.TestCase):
    def test_card_never_covers_speech(self):
        from freevideo_engine.finish import card_timing
        np.testing.assert_allclose(card_timing([dict(start=8., end=9.05)], 10.), (9.35, 11.85))   # last frame held
        np.testing.assert_allclose(card_timing([dict(start=2., end=3.)], 10.), (3.3, 10.))
        self.assertEqual(card_timing([], 10.), (7.5, 10.))

    def test_mix_ducks_music_and_hits_loudness(self):
        from freevideo_engine.finish import mix
        from freevideo_engine.audio_loudness import integrated
        rate = 8000
        t = np.arange(rate * 6) / rate
        voice = np.zeros((2, t.size), np.float32); voice[:, rate:2 * rate] = .3 * np.sin(2 * np.pi * 220 * t[rate:2 * rate])
        music = np.tile((.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), (2, 1))
        out = mix(voice, music, rate, [dict(start=1., end=2.)], 6., -14.)
        self.assertAlmostEqual(integrated(out, rate), -14., delta=.6)
        self.assertGreater(np.abs(out[0, int(3 * rate):int(3.5 * rate)]).max(), 0)




class EyeLines(unittest.TestCase):
    def test_singles_must_look_opposite_ways(self):
        from freevideo_engine.report_card.continuity import eye_line_flags
        self.assertEqual(len(eye_line_flags([{'Ada': 1.2}, {'Ben': .9}])), 1)        # both look screen right
        self.assertEqual(eye_line_flags([{'Ada': 1.2}, {'Ben': -.9}]), [])            # facing each other
        self.assertEqual(eye_line_flags([{'Ada': .1}, {'Ben': .9}]), [])              # Ada faces the camera
        self.assertEqual(eye_line_flags([{'Ada': 1, 'Ben': -1}, {'Ben': .9}]), [])    # a two-shot, not singles



class Shimmer(unittest.TestCase):
    def test_boiling_detail_scores_higher(self):
        from scipy.ndimage import gaussian_filter
        from freevideo_engine.report_card.shimmer import pair_score
        rng = np.random.default_rng(2)
        base = gaussian_filter(rng.normal(128, 40, (200, 200)), 1).astype(np.float32)
        def boil(amount):
            n = rng.normal(0, 1, base.shape)
            n = gaussian_filter(n, 1.5) - gaussian_filter(n, 4)
            return (base + n / n.std() * amount).astype(np.float32)
        self.assertLess(pair_score(base, base), .01)
        self.assertGreater(pair_score(boil(4), boil(4)), pair_score(boil(1), boil(1)))

    def test_flags(self):
        from freevideo_engine.report_card.shimmer import flags
        self.assertEqual(flags({.5: .003, 1.0: .015}), [])
        found = flags({.5: .02, 1.0: .1, 1.5: .3})
        self.assertEqual(len(found), 1)
        self.assertIn('strongly', found[0]['text'])
        self.assertIn('from 1.0 s', found[0]['text'])

if __name__ == '__main__':
    unittest.main()
