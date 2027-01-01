"""The two-person model is prepared in Eclipse's own Python, reading only the tensors it needs (1 Jan 2027)."""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from freevideo_engine import hybrid_cache


class Ensure(unittest.TestCase):
    def test_made_once_in_eclipses_python(self):
        with tempfile.TemporaryDirectory() as folder:
            cache, asked = Path(folder) / 'cache', []
            out = cache.parent / hybrid_cache.NAME

            def run(command, **options):
                asked.append((command, options))
                out.mkdir(exist_ok=True)
                (out / 'ensemble.json').write_text(json.dumps(dict(code=hybrid_cache.code())))
                return SimpleNamespace(returncode=0, stderr=b'')
            for _ in range(2):
                self.assertEqual(hybrid_cache.ensure('C:/eclipse/python.exe', cache, 'fl', 'ref', run=run), out)
            self.assertEqual(len(asked), 1)
            self.assertEqual(asked[0][0], ['C:/eclipse/python.exe', '-B', '-m', 'freevideo_engine.hybrid_cache', str(cache), 'fl', 'ref'])
            self.assertTrue((Path(asked[0][1]['cwd']) / 'freevideo_engine' / 'hybrid_cache.py').is_file())
            # Schedules that changed since ask again.
            (out / 'ensemble.json').write_text(json.dumps(dict(code='older')))
            hybrid_cache.ensure('C:/eclipse/python.exe', cache, 'fl', 'ref', run=run)
            self.assertEqual(len(asked), 2)

    def test_a_failure_says_why(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(RuntimeError, 'could not be prepared: OSError: disk full'):
            hybrid_cache.ensure('python', Path(folder) / 'cache', 'fl', 'ref',
                                run=lambda *_, **__: SimpleNamespace(returncode=1, stderr=b'Traceback\nOSError: disk full\n'))


class Reading(unittest.TestCase):
    def test_single_tensors(self):
        try:
            import torch
        except ImportError:
            self.skipTest('torch is not installed')
        with tempfile.TemporaryDirectory() as folder:
            path, rows, data = Path(folder) / 'a.safetensors', {}, b''
            made = dict(a=torch.randn(3, 4), b=torch.randn(5).to(torch.bfloat16), c=torch.randn(2, 2).half())
            for (name, value), kind in zip(made.items(), ('F32', 'BF16', 'F16')):
                raw = bytes(value.contiguous().view(torch.uint8).numpy().tobytes())
                rows[name] = dict(dtype=kind, shape=list(value.shape), data_offsets=[len(data), len(data) + len(raw)])
                data += raw
            head = json.dumps(rows).encode()
            path.write_bytes(struct.pack('<Q', len(head)) + head + data)
            with hybrid_cache.Tensors(path) as tensors:
                for name, value in made.items():
                    self.assertTrue(torch.equal(tensors.get(name), value.float()), name)


if __name__ == '__main__':
    unittest.main()
