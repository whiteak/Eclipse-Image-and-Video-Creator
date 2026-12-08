"""Kandinsky Video SR 2.0 is the default upscaler, with Real-ESRGAN as the fallback (8 Dec 2026):
python -m unittest freevideo_engine.agent.tests.test_kandinsky_upscale"""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import kandinsky_upscale as ku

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

    def test_falls_back_when_unavailable_or_chosen_or_no_cuda(self):
        with mock.patch.object(ku, 'available', return_value='nodes missing'):
            self.assertEqual(self.run_it(environ={})['fallback_reason'], 'nodes missing')
        with mock.patch.object(ku, 'upscale') as upscale:
            self.assertEqual(self.run_it(environ={'FREEVIDEO_UPSCALER': 'realesrgan'})['model'], 'realesr')
            self.assertIn('NVIDIA', self.run_it(environ={}, cuda=False)['fallback_reason'])
            upscale.assert_not_called()

    def test_out_of_memory_falls_back(self):
        oom = type('OutOfMemoryError', (RuntimeError,), {})
        with mock.patch.object(ku, 'available', return_value=None), \
                mock.patch.object(ku, 'upscale', side_effect=oom('CUDA out of memory')), \
                mock.patch.object(ku, '_free_models'):
            self.assertIn('memory', self.run_it(environ={})['fallback_reason'])

    def test_cancel_and_other_errors_pass_through(self):
        cancel = type('InterruptProcessingException', (Exception,), {})
        for error in (cancel(), ValueError('bad video')):
            self.target.write_bytes(b'part')
            with mock.patch.object(ku, 'available', return_value=None), \
                    mock.patch.object(ku, 'upscale', side_effect=error):
                with self.assertRaises(type(error)):
                    self.run_it(environ={})
            self.assertFalse(self.target.exists())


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
