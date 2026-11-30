"""Effects on a finished take, without ComfyUI or a GPU: python -m unittest freevideo_engine.report_card.tests.test_effects"""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

from freevideo_engine import effects

LISTS = {
    'diffusion_models': ['ltx-2.5-22b-dev-transformer-comfy-int8-convrot.safetensors',
                         'LTX\\2.5\\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors',
                         'LTX\\2.5\\ltx-2.5-22b-distilled-transformer-nvfp4.safetensors', 'h3/h3-base.safetensors'],
    'text_encoders': ['Gemma\\gemma4_e2b_it_int8_convrot.safetensors',
                      'Gemma\\gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors'],
    'vae': ['LTX\\2.5\\ltx-2.5-video-vae-bf16.safetensors', 'LTX\\2.5\\ltx-2.5-audio-vae-bf16.safetensors'],
    'loras': ['LTX\\2.5\\ltx-2.5-22b-ic-lora-refine-details-1.0.safetensors', 'people/james.safetensors'],
}


def listing(folder):
    if folder not in LISTS:
        raise KeyError(folder)
    return LISTS[folder]


def write_video(path, frames, width=128, height=64, sound=True, tag='graph'):
    import av
    import numpy as np
    with av.open(str(path), 'w', format='mp4', options={'movflags': 'use_metadata_tags'}) as out:
        out.metadata['prompt'] = tag
        stream = out.add_stream('libx264', rate=24)
        stream.width, stream.height, stream.pix_fmt = width, height, 'yuv420p'
        voice = out.add_stream('aac', rate=48000, layout='stereo') if sound else None
        for i in range(frames):
            image = np.full((height, width, 3), (i * 9) % 256, np.uint8)
            frame = av.VideoFrame.from_ndarray(image, format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
        if voice is not None:
            for begin in range(0, 48000 * frames // 24, 1024):
                block = av.AudioFrame.from_ndarray(np.zeros((2, 1024), np.float32), format='fltp', layout='stereo')
                block.sample_rate, block.pts, block.time_base = 48000, begin, Fraction(1, 48000)
                for packet in voice.encode(block):
                    out.mux(packet)
            for packet in voice.encode(None):
                out.mux(packet)


def brightness(path):
    import av
    with av.open(str(path)) as c:
        return [int(f.to_ndarray(format='rgb24').mean()) for f in c.decode(c.streams.video[0])]


class PiecesTest(unittest.TestCase):
    def test_lengths_are_8n_plus_1_inside_the_budget_overlap_and_cover_every_frame(self):
        for total, w, h in [(17, 1344, 768), (121, 960, 544), (130, 960, 544), (481, 1344, 768), (97, 1280, 704),
                            (20, 1344, 768), (200, 1344, 768), (124, 832, 1472), (193, 640, 352), (400, 640, 352),
                            (300, 1920, 1088)]:
            rows = effects.pieces(total, w, h)
            covered = set()
            for k, (start, length) in enumerate(rows):
                self.assertEqual((length - 1) % 8, 0)
                self.assertLessEqual(w * h * length, effects.AREA_BUDGET)
                if len(rows) == 1:
                    self.assertLess(start + length, total + 8)                 # one piece, padded by under 8 frames
                else:
                    self.assertLessEqual(start + length, total)
                covered.update(range(start, min(total, start + length)))
                if k:
                    before = rows[k - 1]
                    self.assertGreater(start, before[0])                        # each piece starts later
                    self.assertGreaterEqual(before[0] + before[1], start + (effects.OVERLAP if before[1] >= 24 else 0))
                    if k > 1:
                        self.assertLessEqual(rows[k - 2][0] + rows[k - 2][1], start)   # at most two pieces share a frame
            self.assertEqual(covered, set(range(total)), (total, w, h))

    def test_first_test_take_gets_cross_faded_seams(self):
        rows = effects.pieces(124, 832, 1472)
        self.assertEqual(rows[:2], [(0, 49), (41, 49)])
        plan = effects.blend_plan(rows, 124)
        self.assertEqual(plan[40], [(0, 40, 1.)])
        self.assertEqual([round(w, 3) for _, _, w in plan[41]], [round(1 - 1 / 9, 3), round(1 / 9, 3)])
        self.assertEqual(plan[49], [(1, 8, 1.)])
        self.assertTrue(all(abs(sum(w for *_, w in mix) - 1) < 1e-9 for mix in plan))

    def test_short_and_huge_takes_are_refused(self):
        with self.assertRaises(effects.EffectError):
            effects.pieces(16, 960, 544)
        with self.assertRaises(effects.EffectError):
            effects.pieces(200, 3840, 2176)

    def test_size_keeps_the_take_on_the_32_grid(self):
        self.assertEqual(effects.size(1344, 768), (1344, 768))
        self.assertEqual(effects.size(1280, 720), (1280, 704))


class ModelsTest(unittest.TestCase):
    def test_finds_the_int8_base_and_skips_the_small_gemma(self):
        base = effects.find_base(listing)
        self.assertEqual(base['unet'], LISTS['diffusion_models'][1])   # distilled, never dev
        self.assertEqual(base['clip'], LISTS['text_encoders'][1])
        self.assertEqual(base['vae_video'], LISTS['vae'][0])
        self.assertEqual(base['vae_audio'], LISTS['vae'][1])

    def test_missing_parts_are_named(self):
        page = effects.catalogue(lambda folder: [] if folder == 'vae' else listing(folder))
        self.assertFalse(page['base'])
        self.assertEqual(page['missing'], ['vae_video', 'vae_audio'])

    def test_add_on_found_by_file_name_in_any_subfolder(self):
        self.assertEqual(effects.find_lora(listing, 'refine'), LISTS['loras'][0])
        self.assertIsNone(effects.find_lora(listing, 'unblur'))
        rows = {row['id']: row for row in effects.catalogue(listing)['effects']}
        self.assertTrue(rows['refine']['installed'])
        self.assertFalse(rows['restore']['installed'])
        self.assertNotIn('relight', rows)                                       # hidden until tested outdoors
        self.assertTrue(rows['restore']['page'].startswith('https://huggingface.co/Lightricks/'))


class GraphTest(unittest.TestCase):
    def test_graph_links_resolve_and_carry_the_add_on_and_size(self):
        base = effects.find_base(listing)
        g = effects.graph(base, 'x.safetensors', 'sharp', 'eclipse-effects/a.mp4', 0, 57, 1344, 768, 'eclipse-effects/a-out')
        for key, node in g.items():
            for value in node['inputs'].values():
                if isinstance(value, list):
                    self.assertIn(value[0], g, (key, value))
        self.assertEqual(g['lora']['inputs']['lora_name'], 'x.safetensors')
        self.assertEqual((g['empty']['inputs']['width'], g['empty']['inputs']['height'], g['empty']['inputs']['length']),
                         (1344, 768, 57))
        self.assertEqual(g['sound']['inputs']['frames_number'], 57)
        self.assertEqual(g['save']['inputs']['filename_prefix'], 'eclipse-effects/a-out')
        self.assertEqual(g['pos']['inputs']['text'], 'sharp')

    def test_saved_video_read_from_history(self):
        history = {'outputs': {'save': {'images': [{'filename': 'a-out_00001_.mp4', 'subfolder': 'eclipse-effects',
                                                    'type': 'output'}], 'animated': [True]}}}
        self.assertEqual(effects._saved_video(history, '/out'), Path('/out/eclipse-effects/a-out_00001_.mp4'))
        self.assertIsNone(effects._saved_video({'outputs': {}}, '/out'))
        # LoadVideo lists its input clip first; it is never taken for the result.
        history['outputs'] = {'load': {'images': [{'filename': 'a.mp4', 'subfolder': 'eclipse-effects', 'type': 'input'}]},
                              **history['outputs']}
        self.assertEqual(effects._saved_video(history, '/out'), Path('/out/eclipse-effects/a-out_00001_.mp4'))


class VideoTest(unittest.TestCase):
    def test_cut_then_join_keeps_order_size_sound_and_tags_and_blends_the_overlap(self):
        import av
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            write_video(root / 'take.mp4', 40)
            effects.cut(root / 'take.mp4', root / 'a.mp4', 0, 25)
            effects.cut(root / 'take.mp4', root / 'b.mp4', 23, 17)
            self.assertEqual(effects.probe(root / 'a.mp4')[0], 25)
            effects.join([root / 'a.mp4', root / 'b.mp4'], [(0, 25), (23, 17)], root / 'take.mp4', root / 'out.mp4', 128, 64)
            frames, width, height, rate = effects.probe(root / 'out.mp4')
            self.assertEqual((frames, width, height, rate), (40, 128, 64, 24))
            ours, theirs = brightness(root / 'out.mp4'), brightness(root / 'take.mp4')
            self.assertTrue(all(abs(a - b) <= 3 for a, b in zip(ours, theirs)), (ours, theirs))
            with av.open(str(root / 'out.mp4')) as c:
                self.assertEqual(len(c.streams.audio), 1)
                self.assertEqual(c.metadata.get('prompt'), 'graph')


class SceneEffectsTest(unittest.TestCase):
    def test_pass_sizes(self):
        self.assertEqual(effects.pass_size('refine', 832, 1472), (832, 1472, 832, 1472))
        self.assertEqual(effects.pass_size('night', 832, 1472), (544, 960, 832, 1472))       # trained short side
        self.assertEqual(effects.pass_size('people', 1344, 768), (960, 544, 1344, 768))
        self.assertEqual(effects.pass_size('expand', 832, 1472, {'shape': '16:9'}), (896, 512, 896, 512))
        self.assertEqual(len(effects.pieces(124, 896, 512)), 1)        # a 5 s take: one piece, so no ghosted sides

    def test_fit_box_centres_the_whole_picture(self):
        self.assertEqual(effects.fit_box(832, 1472, 1280, 704), (441, 0, 398, 704))
        self.assertEqual(effects.fit_box(1280, 720, 960, 960), (0, 210, 960, 540))

    def test_options_are_checked_and_relight_prompt_follows_its_card(self):
        with self.assertRaises(effects.EffectError):
            effects.check_options('relight', {'light': 'disco'})
        with self.assertRaises(effects.EffectError):
            effects.check_options('expand', {})
        options = effects.check_options('relight', {'light': 'soft hazy backlight', 'direction': 'the left'})
        self.assertEqual(effects.prompt_text('relight', options),
                         'relight the video to match the light-direction ball. soft hazy backlight from the left')
        self.assertEqual(effects.prompt_text('night', {}, 'a harbour town'),
                         'a harbour town The same scene at night, streetlights and lit windows, dark sky')

    def test_relight_ball_sits_top_right_and_expand_pads_with_the_green_key(self):
        import numpy as np
        frame = np.full((544, 960, 3), 50, np.uint8)
        lit = effects.preparer('relight', 1344, 768, 960, 544, {'light': 'frontal sunlight', 'direction': 'the right'})(frame)
        side, margin = round(143 * 960 / 1280), round(22 * 960 / 1280)
        corner = lit[margin:margin + side, 960 - margin - side:960 - margin]
        self.assertEqual(tuple(corner[2, 2]), (173, 173, 173))                       # the grey square
        self.assertGreater(corner[:, side // 2:].mean(), corner[:, :side // 2].mean() - 40)
        self.assertEqual(tuple(lit[300, 100]), (50, 50, 50))                         # the rest untouched
        tall = np.full((1472, 832, 3), 90, np.uint8)
        padded = effects.preparer('expand', 832, 1472, 1280, 704, {'shape': '16:9'})(tall)
        self.assertEqual(padded.shape, (704, 1280, 3))
        self.assertEqual(tuple(padded[350, 10]), effects.GREEN)
        self.assertEqual(tuple(padded[350, 640]), (90, 90, 90))

    def test_a_padded_single_piece_round_trips_to_the_take_length(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            write_video(root / 'take.mp4', 20)
            self.assertEqual(effects.pieces(20, 128, 64), [(0, 25)])
            effects.cut(root / 'take.mp4', root / 'a.mp4', 0, 25)
            self.assertEqual(effects.probe(root / 'a.mp4')[0], 25)
            effects.join([root / 'a.mp4'], [(0, 25)], root / 'take.mp4', root / 'out.mp4', 128, 64)
            self.assertEqual(effects.probe(root / 'out.mp4')[0], 20)

    def test_cut_for_expand_stages_the_padded_shape(self):
        import av
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            write_video(root / 'take.mp4', 20, width=64, height=128)
            prepare = effects.preparer('expand', 64, 128, 256, 128, {'shape': '16:9'})
            effects.cut(root / 'take.mp4', root / 'a.mp4', 3, 17, (256, 128), prepare, scaled=False)
            self.assertEqual(effects.probe(root / 'a.mp4')[:3], (17, 256, 128))
            with av.open(str(root / 'a.mp4')) as c:
                first = next(c.decode(c.streams.video[0])).to_ndarray(format='rgb24')
            self.assertGreater(first[64, 5, 1], 200)          # green at the edge
            self.assertLess(first[64, 5, 0], 140)

    def test_expand_keeps_the_original_at_its_own_size(self):
        box = effects.fit_box(832, 1472, 1280, 704)
        out_w, out_h, big = effects.expanded_size(832, 1472, 1280, 704, box)
        self.assertEqual(out_h, 1472)
        self.assertEqual((big[2], big[3]), (832, 1472))                 # pasted 1:1
        wide = effects.expanded_size(1344, 768, 512, 896, effects.fit_box(1344, 768, 512, 896))
        self.assertEqual((wide[2][2], wide[2][3]), (1344, 768))
        self.assertAlmostEqual(out_w / out_h, 1280 / 704, places=2)
        self.assertLessEqual(big[0] + big[2], out_w)

    def test_cast_cards_carry_over_by_name(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            store = root / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            (store / 'a.json').write_text(json.dumps({'card': {'kind': 'character', 'name': 'Scarlett', 'id': 'c1'}}))
            (store / 'b.json').write_text(json.dumps({'card': {'kind': 'character', 'name': 'James', 'id': 'c2'}}))
            folder = root / 'take'
            folder.mkdir()
            (folder / 'video.report-card.json').write_text(json.dumps({'faces': [{'name': 'Scarlett'}]}))
            self.assertEqual(effects.previous_cards(root, folder), ['c1'])
            self.assertEqual(effects.previous_cards(root, root / 'none'), [])
            # kept beside the take, so a later effect or undo still scores her after the card lost its faces
            (folder / 'video.report-card.json').write_text(json.dumps({'faces': []}))
            self.assertEqual(effects.previous_cards(root, folder), ['c1'])

    def test_feather_mask_cuts_a_box_past_the_frame(self):
        mask = effects.feather_mask(1344, 768, (1120, 0, 242, 243), edge=20)
        self.assertEqual(mask.shape, (768, 1344, 1))
        self.assertEqual(mask[100, 1343, 0], 1)

    def test_feather_mask(self):
        mask = effects.feather_mask(100, 50, (30, 0, 40, 50), edge=4)[..., 0]
        self.assertEqual(mask[25, 50], 1)
        self.assertEqual(mask[0, 50], 1)            # the box touches the top edge: no fade there
        self.assertEqual(mask[25, 10], 0)
        self.assertLess(mask[25, 30], .5)

    def test_join_puts_the_original_back_in_the_middle(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            write_video(root / 'take.mp4', 17, width=64, height=128)
            write_video(root / 'gen.mp4', 17, width=256, height=128, sound=False, tag='')
            box = effects.fit_box(64, 128, 256, 128)
            effects.join([root / 'gen.mp4'], [(0, 17)], root / 'take.mp4', root / 'out.mp4', 256, 128,
                         under=(box, box), hold=3)
            effects.join([root / 'gen.mp4'], [(0, 17)], root / 'take.mp4', root / 'lit.mp4', 256, 128,
                         under=((0, 0, 256, 128), (200, 8, 40, 40), True))
            self.assertEqual(effects.probe(root / 'lit.mp4')[:3], (17, 256, 128))
            frames, width, height, _ = effects.probe(root / 'out.mp4')
            self.assertEqual((frames, width, height), (17, 256, 128))


class ApplyTest(unittest.TestCase):
    def test_runs_each_piece_replaces_the_take_keeps_the_original_and_undo_puts_it_back(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            output, inputs = root / 'output', root / 'input'
            folder = output / 'FreeVideo' / '2026-11-30' / 'abc'
            folder.mkdir(parents=True)
            inputs.mkdir()
            write_video(folder / 'video.mp4', 30)
            queued = []

            def call(url, method, path, body=None, timeout=60):
                if path == '/object_info':
                    return {n: {} for n in effects.NODES}
                if path == '/prompt':
                    g = body['prompt']
                    staged = inputs / g['load']['inputs']['file']
                    self.assertTrue(staged.is_file())
                    out = output / (g['save']['inputs']['filename_prefix'] + '_00001_.mp4')
                    out.parent.mkdir(parents=True, exist_ok=True)
                    write_video(out, g['empty']['inputs']['length'], sound=False, tag='')
                    queued.append((str(len(queued)), out))
                    return {'prompt_id': str(len(queued) - 1)}
                prompt = path.rsplit('/', 1)[-1]
                out = dict(queued)[prompt]
                return {prompt: {'status': {'status_str': 'success', 'completed': True}, 'outputs': {
                    'load': {'images': [{'filename': 'gone.mp4', 'subfolder': 'eclipse-effects', 'type': 'input'}]},
                    'save': {'images': [{'filename': out.name, 'subfolder': str(out.parent.relative_to(output)),
                                         'type': 'output'}]}}}}

            before = (folder / 'video.mp4').read_bytes()
            with mock.patch.object(effects, '_call', call), \
                    mock.patch('freevideo_engine.report_card.take_folder', lambda o, i: folder), \
                    mock.patch('freevideo_engine.report_card.build', lambda o, i, identity, cards=(): {'passed': True}), \
                    mock.patch.object(effects, 'AREA_BUDGET', 128 * 64 * 17):
                report = effects.apply('http://x', output, inputs, '2026-11-30/abc', 'refine', listing, poll=0)
                self.assertEqual(report['effect'], 'refine')
                self.assertEqual(len(queued), 2)
                self.assertEqual((folder / effects.ORIGINAL).read_bytes(), before)
                self.assertEqual(effects.probe(folder / 'video.mp4')[0], 30)
                self.assertEqual(json.loads((folder / effects.STATE).read_text())['effect'], 'refine')
                self.assertEqual(list((inputs / 'eclipse-effects').iterdir()), [])        # staged pieces cleaned up
                self.assertFalse(any(p.exists() for _, p in queued))                    # and the passes' outputs
                effects.undo(output, inputs, '2026-11-30/abc')
            self.assertEqual((folder / 'video.mp4').read_bytes(), before)
            self.assertFalse((folder / effects.ORIGINAL).exists())

    def test_missing_add_on_or_old_comfyui_is_refused_before_anything_runs(self):
        with self.assertRaisesRegex(effects.EffectError, 'Download the Unblur add-on'):
            effects.apply('http://x', '/o', '/i', 'a/b', 'unblur', listing)
        with mock.patch.object(effects, '_call', lambda *a, **k: {}):
            with self.assertRaisesRegex(effects.EffectError, 'Update ComfyUI'):
                effects.apply('http://x', '/o', '/i', 'a/b', 'refine', listing)


if __name__ == '__main__':
    unittest.main()
