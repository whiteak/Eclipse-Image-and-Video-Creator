"""Ensemble model for Eclipse's own engine (fork addition): the prepared int8 package with the Ref2VA modulation of
blocks 25-49, so ensemble shots run at Eclipse's speed (8 + 3 steps) instead of in plain ComfyUI.

The package keeps no AdaLN projections, only per-schedule tables of their outputs. Those tables are exactly what the
ComfyUI "curve" checkpoints give (modulation(t) = W @ lerp(adaln_t_table, t) + b; checked equal on every table of the
package), so a variant needs only new tables: blocks 0-24 from the FL2VA file, blocks 25-49 from the Ref2VA file, both
on the FL2VA curve, as in the hybrid that held two faces in ComfyUI. Everything else is hardlinked, so the variant costs
only its tables (a few hundred MB). It sits beside the package; the package itself is never written.
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

NAME = 'vdn-ensemble-ref2va-b25-49'
BLOCKS = 50
REF_BLOCKS = range(25, 50)


def link_tree(source, target):
    """Hardlink every file of `source` into `target` except the manifest and the AdaLN tables (copy across drives)."""
    for path in source.rglob('*'):
        rel = path.relative_to(source)
        if rel.parts[0].startswith('adaln-tables-') or rel.as_posix() == 'manifest.json' or not path.is_file():
            continue
        out = target / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            continue
        try:
            os.link(path, out)
        except OSError:
            shutil.copy2(path, out)


class Tensors:
    """Reads single tensors of a safetensors file. safe_open maps the whole file, and Windows counts a mapping against
    its memory limit: two H3 files beside the loaded picture and video models stopped with "The paging file is too
    small" (1 Jan 2027). Only a few hundred MB of them are needed."""

    def __init__(self, path):
        self.stream = open(path, 'rb')
        size = struct.unpack('<Q', self.stream.read(8))[0]
        self.rows, self.base = json.loads(self.stream.read(size)), 8 + size

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stream.close()

    def get(self, name):
        import torch
        row = self.rows[name]
        kind = {'F32': torch.float32, 'F16': torch.float16, 'BF16': torch.bfloat16, 'F64': torch.float64}[row['dtype']]
        start, end = row['data_offsets']
        self.stream.seek(self.base + start)
        return torch.frombuffer(bytearray(self.stream.read(end - start)), dtype=kind).reshape(row['shape']).float()


def projections(fl_file, ref_file):
    """(curve table, [(weight, bias)] per block) in float32: FL2VA blocks with Ref2VA blocks 25-49 on the FL2VA curve."""
    rows = []
    with Tensors(fl_file) as fl, Tensors(ref_file) as ref:
        curve = fl.get('adaln_t_table')
        for i in range(BLOCKS):
            source = ref if i in REF_BLOCKS else fl
            rows.append((source.get('blocks.%d.adaln_proj.linear.weight' % i), source.get('blocks.%d.adaln_proj.linear.bias' % i)))
    return curve, rows


def embedding(curve, t):
    import torch
    pos = min(max(float(t), 0.), 1.) * (curve.shape[0] - 1)
    low = min(int(pos), curve.shape[0] - 2)
    return torch.lerp(curve[low], curve[low + 1], pos - low)


def table(curve, weight, bias, timesteps):
    """{step_i: (3 * len(times), channels * 6) BF16} for one block, as TableCache stores it."""
    import torch
    return {'step_%d' % i: torch.cat([(weight @ embedding(curve, t) + bias).view(3, -1) for t in times]).to(torch.bfloat16)
            for i, times in enumerate(timesteps)}


def schedules():
    """Every (steps, timesteps) a request asks tables for: the 8-step first pass and every 3-step refine schedule
    (community, upscale and the face-detail ones), per task. The package keeps no projections, so a schedule without
    its table made the engine fetch 26 GB of projections by itself (face pass on the ensemble model, 3 Dec 2026)."""
    from .adaln import schedule_timesteps
    from .media_request import TASKS
    from .refine_schedule import SIGMAS, timesteps as refine_timesteps
    for task in TASKS:
        yield [t.tolist() for t in schedule_timesteps(8, device='cpu', task=task)]
        for name in SIGMAS:
            yield [t.tolist() for t in refine_timesteps('cpu', task, name)]


def build(cache, fl_file, ref_file, out=None, *, channels=5376):
    """The variant package beside `cache` (made once, reused after). Returns its path."""
    from safetensors.torch import save_file
    from . import adaln_assets as assets
    from .monitoring import save
    cache = Path(cache)
    out = Path(out) if out else cache.parent / NAME
    done = out / 'ensemble.json'
    vdn = str(Path(__file__).resolve().parents[1] / 'vendor' / 'vdn')   # the schedules read OpenVDN's keyframe noise level
    if vdn not in sys.path:
        sys.path.append(vdn)
    if done.is_file():
        # A package made before a schedule was added gets only that schedule's tables, from the same two files.
        manifest = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
        weights = assets.weight_identity(manifest)
        have = {row['directory'] for row in manifest.get('adaln_tables') or ()}
        if all(assets.directory(assets.identity(weights, t, channels)) in have for t in schedules()):
            save(done, dict(json.loads(done.read_text(encoding='utf-8')), code=code()))
            return out
        curve, rows = projections(fl_file, ref_file)
    else:
        out.mkdir(parents=True, exist_ok=True)
        link_tree(cache, out)
        manifest = json.loads((cache / 'manifest.json').read_text(encoding='utf-8'))
        curve, rows = projections(fl_file, ref_file)
        # A new weight identity: the tables are looked up by it, so the package's own tables are never picked up here.
        for group in manifest['adaln_sources']['groups']:
            index = int(group['group'].split('/')[1])
            if index in REF_BLOCKS:
                group['sha256'] = hashlib.sha256(rows[index][0].numpy().tobytes() + rows[index][1].numpy().tobytes()).hexdigest()
        manifest.update(source_id=manifest['source_id'] + '+ref2va-adaln-b25-49',
                        modification=manifest.get('modification', '') + ' AdaLN of blocks 25-49 from MiniMax H3 Ref2VA (ensemble shots).')
        weights = assets.weight_identity(manifest)
    tables, seen = [], set()
    for timesteps in schedules():
        identity = assets.identity(weights, timesteps, channels)
        folder = out / assets.directory(identity)
        if folder.name in seen:
            continue
        seen.add(folder.name)
        if not (folder / ('%02d.json' % (BLOCKS - 1))).is_file():
            folder.mkdir(parents=True, exist_ok=True)
            save(folder / 'identity.json', identity)
            for index, (weight, bias) in enumerate(rows):
                path = folder / ('%02d.safetensors' % index)
                save_file(table(curve, weight, bias, timesteps), path)
                save(path.with_suffix('.json'), {'bytes': path.stat().st_size, 'sha256': assets.file_hash(path)})
        # The slim package format lists its tables in the manifest (adaln_assets.validate_catalog).
        files = [dict(index=index, file='%s/%02d.safetensors' % (folder.name, index),
                      **json.loads((folder / ('%02d.json' % index)).read_text(encoding='utf-8'))) for index in range(BLOCKS)]
        tables.append(dict(identity=identity, directory=folder.name, files=files,
                           producer=dict(implementation='freevideo hybrid_cache curve tables')))
    manifest['adaln_tables'] = tables
    assets.validate_catalog(manifest, BLOCKS)
    save(out / 'manifest.json', manifest)
    save(done, dict(source=str(cache), fl2va=str(fl_file), ref2va=str(ref_file), ref_blocks=[REF_BLOCKS.start, REF_BLOCKS.stop - 1], code=code()))
    return out


def code():
    """What decides which tables a package needs: the files that hold the schedules. A package made by the same ones is complete."""
    here = Path(__file__).resolve().parent
    return hashlib.sha256(b''.join((here / name).read_bytes().replace(b'\r\n', b'\n') for name in
                                   ('hybrid_cache.py', 'adaln.py', 'step_grid.py', 'refine_schedule.py', 'media_request.py'))).hexdigest()


def ensure(python, cache, fl_file, ref_file, *, run=subprocess.run):
    """The package's path, made first when it is missing or older than the schedules, in Eclipse's own Python: the
    schedules come from diffusers, which ComfyUI's Python does not have ("cannot import name MiniMaxH3Scheduler")."""
    out = Path(cache).parent / NAME
    try:
        if json.loads((out / 'ensemble.json').read_text(encoding='utf-8')).get('code') == code():
            return out
    except (OSError, ValueError):
        pass
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update(CUDA_VISIBLE_DEVICES='', PYTHONUTF8='1')       # a few small products: the card stays free
    made = run([str(python), '-B', '-m', 'freevideo_engine.hybrid_cache', str(cache), str(fl_file), str(ref_file)],
               cwd=str(Path(__file__).resolve().parents[1]), env=env, stdin=subprocess.DEVNULL, capture_output=True,
               timeout=3600, **({'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}))
    if made.returncode:
        said = made.stderr.decode('utf-8', 'replace').strip().splitlines()
        raise RuntimeError('The two-person model could not be prepared: %s' % (said[-1] if said else 'exit code %d' % made.returncode))
    return out


if __name__ == '__main__':
    print(build(*sys.argv[1:4]))
