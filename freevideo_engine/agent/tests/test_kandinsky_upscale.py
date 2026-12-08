"""Kandinsky Video SR 2.0 is the default upscaler, then RelayVSR, then Real-ESRGAN (8 Dec 2026):
python -m unittest freevideo_engine.agent.tests.test_kandinsky_upscale"""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import kandinsky_upscale as ku
from freevideo_engine import relay_upscale as ru

FILES = {
    'diffusion_models': ['kandinsky-sr/kandinsky6_vsr_2.0_distilled2steps_bf16.safetensors',
                         'kandinsky-sr/kandinsky6_vsr_2.0_distilled2steps_int8_convrot.safetensors', 'other.safetensors'],
    'vae': ['kandinsky-sr/kandinsky_kvae_3d_2.0_t4s16_bf16.safetensors'],
    'latent_upscale_models': ['kandinsky-sr/kandinsky6_sr_latent_upscaler_x2_bf16.safetensors',
                              'kandinsky-sr/kandinsky6_sr_latent_upscaler_x4_bf16.safetensors'],
}


def comfy_modules(files=FILES, with_nodes=True):
    folder_paths = types.SimpleNamespace(get_filename_list=lambda folder: list(files.get(folder, [])))
    mapping = {ku.LOADER: object(), ku.UPSCALER: object()} if with_nodes else {}
    return {'folder_paths': folder_paths, 'nodes': types.SimpleNamespace(NODE_CLASS_MAPPINGS=mapping)}


class Choice(unittest.TestCase):
    def test_default_is_kandinsky(self):
        self.assertEqual(ku.chosen({}), 'kandinsky')
        self.assertEqual(ku.chosen({'FREEVIDEO_UPSCALER': 'RealESRGAN'}), 'realesrgan')
        self.assertEqual(ku.chosen({'FREEVIDEO_UPSCALER': 'relayvsr'}), 'relayvsr')

    def test_scale(self):
        self.assertEqual(ku.scale_for(1344, 768, 3840, 2192), '2x')   # the tested route
        self.assertEqual(ku.scale_for(832, 1472, 2176, 3840), '2x')
        self.assertEqual(ku.scale_for(1344, 768, 1920, 1096), '2x')   # 1080p master
        self.assertEqual(ku.scale_for(960, 540, 3840, 2160), '4x')

    def test_estimate_matches_measurement(self):
        self.assertAlmostEqual(ku.estimate_seconds(192, 3840, 2192, '2x', 1344, 768), 292, delta=1)

    def test_files_prefer_int8(self):
        with mock.patch.dict(sys.modules, comfy_modules()):
            files = ku.model_files()
            self.assertTrue(files['dit'].endswith('_int8_convrot.safetensors'))
            self.assertIn('upscaler_x4', files)
            self.assertIsNone(ku.available())

    def test_missing_file_or_nodes(self):
        with mock.patch.dict(sys.modules, comfy_modules(files=dict(FILES, vae=[]))):
            self.assertIn('kandinsky_kvae', ku.available())
        with mock.patch.dict(sys.modules, comfy_modules(with_nodes=False)):
            self.assertIn('0.44', ku.available())


class Fallback(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / 'video.mp4'

    def run_it(self, **kwargs):
        return ku.upscale_or_fallback('in.mp4', self.target, 3840, 2192, fallback=lambda: {'model': 'realesr'}, **kwargs)

    def test_uses_kandinsky(self):
        with mock.patch.object(ku, 'available', return_value=None), \
                mock.patch.object(ku, 'upscale', return_value={'model': ku.MODEL}) as upscale:
            self.assertEqual(self.run_it(environ={})['model'], ku.MODEL)
            upscale.assert_called_once()

    def no_relay(self):
        return mock.patch.object(ru, 'available', return_value='RelayVSR nodes missing')

    def test_falls_back_when_unavailable_or_chosen_or_no_cuda(self):
        with mock.patch.object(ku, 'available', return_value='nodes missing'), self.no_relay():
            reason = self.run_it(environ={})['fallback_reason']
            self.assertIn('nodes missing', reason)
            self.assertIn('RelayVSR nodes missing', reason)
        with mock.patch.object(ku, 'upscale') as upscale, mock.patch.object(ru, 'upscale') as relay:
            self.assertEqual(self.run_it(environ={'FREEVIDEO_UPSCALER': 'realesrgan'})['model'], 'realesr')
            self.assertIn('NVIDIA', self.run_it(environ={}, cuda=False)['fallback_reason'])
            upscale.assert_not_called()
            relay.assert_not_called()

    def test_relay_when_kandinsky_unavailable(self):
        with mock.patch.object(ku, 'available', return_value='nodes missing'), \
                mock.patch.object(ru, 'available', return_value=None), \
                mock.patch.object(ru, 'upscale', return_value={'model': ru.MODEL}) as relay:
            result = self.run_it(environ={})
            self.assertEqual((result['model'], result['fallback_reason']), (ru.MODEL, 'nodes missing'))
            relay.assert_called_once()

    def test_relay_chosen_skips_kandinsky(self):
        with mock.patch.object(ku, 'upscale') as upscale, mock.patch.object(ru, 'available', return_value=None), \
                mock.patch.object(ru, 'upscale', return_value={'model': ru.MODEL}):
            self.assertEqual(self.run_it(environ={'FREEVIDEO_UPSCALER': 'relay'})['model'], ru.MODEL)
            upscale.assert_not_called()

    def test_quick_preview_prefers_relayvsr(self):
        from freevideo_engine import relay_upscale
        with mock.patch.object(ku, 'upscale') as kandinsky, \
                mock.patch.object(relay_upscale, 'available', return_value=None), \
                mock.patch.object(relay_upscale, 'upscale', return_value={'model': relay_upscale.MODEL}):
            result = self.run_it(environ={}, prefer='relayvsr')
        kandinsky.assert_not_called()
        self.assertEqual(result['model'], relay_upscale.MODEL)
        self.assertIn('quick preview', result['fallback_reason'])

    def test_out_of_memory_falls_back(self):
        oom = type('OutOfMemoryError', (RuntimeError,), {})
        with mock.patch.object(ku, 'available', return_value=None), \
                mock.patch.object(ku, 'upscale', side_effect=oom('CUDA out of memory')), \
                mock.patch.object(ku, '_free_models'):
            with mock.patch.object(ru, 'available', return_value=None), \
                    mock.patch.object(ru, 'upscale', return_value={'model': ru.MODEL}):
                result = self.run_it(environ={})
                self.assertEqual(result['model'], ru.MODEL)
                self.assertIn('Kandinsky ran out', result['fallback_reason'])
            with mock.patch.object(ru, 'available', return_value=None), \
                    mock.patch.object(ru, 'upscale', side_effect=oom('CUDA out of memory')):
                result = self.run_it(environ={})
                self.assertEqual(result['model'], 'realesr')
                self.assertIn('RelayVSR ran out', result['fallback_reason'])

    def test_cancel_and_other_errors_pass_through(self):
        cancel = type('InterruptProcessingException', (Exception,), {})
        for error in (cancel(), ValueError('bad video')):
            self.target.write_bytes(b'part')
            with mock.patch.object(ku, 'available', return_value=None), \
                    mock.patch.object(ku, 'upscale', side_effect=error):
                with self.assertRaises(type(error)):
                    self.run_it(environ={})
            self.assertFalse(self.target.exists())


class Relay(unittest.TestCase):
    def test_chunks_share_one_frame_and_cover_all(self):
        self.assertEqual(ru.chunks(124), [(0, 121), (120, 124)])
        self.assertEqual(ru.chunks(121), [(0, 121)])
        for frames in (1, 2, 120, 122, 241, 1440):
            ranges = ru.chunks(frames)
            self.assertEqual(ranges[0][0], 0)
            self.assertEqual(ranges[-1][1], frames)
            for (a, b), (c, d) in zip(ranges, ranges[1:]):
                self.assertEqual(c, b - 1)
            written = sum(b - a for a, b in ranges) - (len(ranges) - 1)
            self.assertEqual(written, frames)

    def test_files_and_availability(self):
        files = {'diffusion_models': ['relayvsr_x2_bf16.safetensors', 'relayvsr_x2_lightx2v_int8_convrot.safetensors'],
                 'vae': ['relayvsr_flash_vae_x2_fp32.safetensors']}
        mapping = {name: object() for name in (ru.CONDITIONING, ru.DECODE, 'UNETLoader', 'VAELoader', 'KSampler')}
        modules = {'folder_paths': types.SimpleNamespace(get_filename_list=lambda folder: list(files.get(folder, []))),
                   'nodes': types.SimpleNamespace(NODE_CLASS_MAPPINGS=mapping)}
        with mock.patch.dict(sys.modules, modules):
            self.assertIsNone(ru.available())
            self.assertTrue(ru.model_files()['unet'].endswith('_int8_convrot.safetensors'))
            files['vae'] = []
            self.assertIn('relayvsr_flash_vae', ru.available())
            del mapping[ru.DECODE]
            self.assertIn('0.47', ru.available())

    def test_estimate_matches_measurement(self):
        self.assertAlmostEqual(ru.estimate_seconds(192, 1344, 768), 34, delta=1)


class Headroom(unittest.TestCase):
    def test_small_card_gets_more_headroom_then_undone(self):
        kvae = types.SimpleNamespace(CANVAS_HEADROOM=3 * 2**30)
        upscaler = type('KandinskyVideoSRUpscale', (), {'__module__': 'pack.kandinsky_sr.video.nodes'})
        mm = types.SimpleNamespace(get_torch_device=lambda: 'cuda', get_total_memory=lambda device: 16 * 2**30)
        comfy = types.ModuleType('comfy')
        comfy.model_management = mm
        with mock.patch.dict(sys.modules, {'pack.kandinsky_sr.video.kvae': kvae, 'comfy': comfy,
                                           'comfy.model_management': mm}):
            undo = ku._headroom(upscaler)
            self.assertEqual(kvae.CANVAS_HEADROOM, ku.SMALL_CARD_HEADROOM)
            undo()
            self.assertEqual(kvae.CANVAS_HEADROOM, 3 * 2**30)


if __name__ == '__main__':
    unittest.main()
