"""MOSS-Image LoRA files: recognised by their keys, and their branch added to the right Linear by a hook."""
import json
import tempfile
import unittest
from pathlib import Path

import torch
from safetensors.torch import save_file

from freevideo_engine.image_gen import moss_lora


class Tiny(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.layers = torch.nn.ModuleList([torch.nn.Module()])
        self.layers[0].proj = torch.nn.ModuleDict({'q': torch.nn.Linear(4, 6, bias=False)})

    def forward(self, x):
        return self.layers[0].proj['q'](x)


class MossLoraTest(unittest.TestCase):
    def write(self, folder, tensors, alpha=2, rank=2):
        path = Path(folder) / 'l.safetensors'
        save_file(tensors, str(path), metadata={'lora_adapter_metadata': json.dumps({'r': rank, 'lora_alpha': alpha})})
        return path

    def test_branch_is_added_and_removed(self):
        torch.manual_seed(0)
        a, b = torch.randn(2, 4), torch.randn(6, 2)
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, {'diffusion_model.layers.0.proj.q.lora_A.weight': a,
                                       'diffusion_model.layers.0.proj.q.lora_B.weight': b}, alpha=4)
            self.assertTrue(moss_lora.inspect_file(path)['ok'])
            model, x = Tiny(), torch.randn(3, 4)
            plain = model(x)
            handles = moss_lora.attach(model, [dict(path=str(path), strength=0.5)], 'cpu')
            expected = plain + x @ a.T @ b.T * 0.5 * 2   # strength x alpha / rank
            self.assertTrue(torch.allclose(model(x), expected, atol=0.1))
            for handle in handles:
                handle.remove()
            self.assertTrue(torch.equal(model(x), plain))

    def test_other_model_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, {'transformer_blocks.0.attn.to_q.lora_down.weight': torch.zeros(2, 4)})
            self.assertEqual(moss_lora.inspect_file(path)['reason'], 'other-model')


class SubfolderNameTest(unittest.TestCase):
    def test_forward_slash_name_matches_a_windows_listing(self):
        from freevideo_engine.comfy_assets import resolve_loras
        listed = ['eclipse-18plus' + chr(92) + 'a.safetensors']
        rows = resolve_loras(json.dumps([dict(name='eclipse-18plus/a.safetensors')]), listed, lambda n: 'C:/x/' + n)
        self.assertEqual(len(rows), 1)
        with self.assertRaises(ValueError):
            resolve_loras(json.dumps([dict(name='eclipse-18plus/b.safetensors')]), listed, lambda n: n)


if __name__ == '__main__':
    unittest.main()
