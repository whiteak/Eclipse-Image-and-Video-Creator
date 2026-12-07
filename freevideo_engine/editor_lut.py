"""LUTs for the editor's Colour tab: .cube files a person imports, kept once each, and used on a part's picture.

A part names its LUT in `color.lut` (the file's id) with `color.lut_amount` (0..1, how much of it). The export
applies the LUT exactly (trilinear, before the Colour sliders); the page previews a close fit of it
(web/editor_lut.js). Only 3D LUTs in the .cube text format are taken.
"""
import hashlib
import json
import math
import re
from pathlib import Path

LUT_ID = re.compile(r'[0-9a-f]{16}')
MOST_BYTES = 16 * 1024 * 1024
SIZES = range(2, 66)
_CACHE = {}
_ROOT = None


def parse_cube(text):
    """(size, table) from .cube text: table[b, g, r] = (r, g, b) out, the file's own order (red changes fastest)."""
    import numpy as np
    size, low, high, rows = None, [0., 0., 0.], [1., 1., 1.], []
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        word = line.split()[0].upper()
        if word == 'LUT_3D_SIZE':
            size = int(line.split()[1])
        elif word == 'LUT_1D_SIZE':
            raise ValueError('Only 3D LUTs')
        elif word == 'DOMAIN_MIN':
            low = [float(v) for v in line.split()[1:4]]
        elif word == 'DOMAIN_MAX':
            high = [float(v) for v in line.split()[1:4]]
        elif word in ('TITLE', 'LUT_3D_INPUT_RANGE'):
            continue
        else:
            values = line.split()
            if len(values) != 3:
                raise ValueError('Invalid LUT line')
            rows.append([float(v) for v in values])
    if size not in SIZES or len(rows) != size ** 3:
        raise ValueError('Invalid LUT size')
    table = np.asarray(rows, np.float32).reshape(size, size, size, 3)
    if not np.isfinite(table).all() or len(low) != 3 or len(high) != 3 or any(h <= l for l, h in zip(low, high)):
        raise ValueError('Invalid LUT values')
    # Inputs are scaled into the domain; outputs are taken as 0..1.
    return size, table, (tuple(low), tuple(high))


def apply(pixels, lut, amount=1.):
    """H x W x 3 uint8 through the LUT (trilinear), mixed with the picture by `amount`; a new array."""
    import numpy as np
    size, table, (low, high) = lut
    image = pixels.astype(np.float32) / 255.
    scaled = np.clip((image - np.array(low, np.float32)) / (np.array(high, np.float32) - np.array(low, np.float32)), 0, 1) * (size - 1)
    base = np.minimum(np.floor(scaled).astype(np.int32), size - 2)
    frac = scaled - base
    r0, g0, b0 = base[..., 0], base[..., 1], base[..., 2]
    fr, fg, fb = frac[..., 0:1], frac[..., 1:2], frac[..., 2:3]
    out = 0
    for db, wb in ((0, 1 - fb), (1, fb)):
        for dg, wg in ((0, 1 - fg), (1, fg)):
            for dr, wr in ((0, 1 - fr), (1, fr)):
                out = out + table[b0 + db, g0 + dg, r0 + dr] * (wb * wg * wr)
    out = np.clip(out, 0, 1)
    if amount < 1:
        out = image + (out - image) * amount
    return (np.clip(out, 0, 1) * 255 + .5).astype(np.uint8)


def set_root(root):
    """Where LUT files are kept (the output folder); found from ComfyUI when not set."""
    global _ROOT
    _ROOT = root
    _CACHE.clear()


def _root():
    if _ROOT is not None:
        return Path(_ROOT)
    import folder_paths
    return Path(folder_paths.get_output_directory())


def _folder(root=None):
    return Path(root if root is not None else _root()).resolve() / 'FreeVideo' / '.editor' / 'luts'


def save(name, text, root=None):
    """Keep an imported .cube once (by its contents) and return its {id, name, size}."""
    if not isinstance(text, str) or len(text.encode('utf-8')) > MOST_BYTES:
        raise ValueError('Invalid LUT file')
    if not isinstance(name, str):
        raise ValueError('Invalid LUT name')
    name = re.sub(r'[\x00-\x1f\x7f]', '', name).strip()[:120] or 'LUT'
    size = parse_cube(text)[0]
    identity = hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
    folder = _folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (identity + '.cube')).write_text(text, encoding='utf-8')
    (folder / (identity + '.json')).write_text(json.dumps(dict(name=name, size=size)), encoding='utf-8')
    return dict(id=identity, name=name, size=size)


def listed(root=None):
    folder, items = _folder(root), []
    if folder.is_dir():
        for path in sorted(folder.glob('*.json')):
            if LUT_ID.fullmatch(path.stem) and (folder / (path.stem + '.cube')).is_file():
                try:
                    meta = json.loads(path.read_text(encoding='utf-8'))
                    items.append(dict(id=path.stem, name=str(meta.get('name', 'LUT'))[:120], size=int(meta.get('size', 0))))
                except (OSError, ValueError, TypeError):
                    continue
    return sorted(items, key=lambda item: item['name'].lower())


def path(identity, root=None):
    if not isinstance(identity, str) or not LUT_ID.fullmatch(identity):
        raise ValueError('Invalid LUT id')
    found = _folder(root) / (identity + '.cube')
    if not found.is_file():
        raise FileNotFoundError('LUT unavailable')
    return found


def load(identity, root=None):
    """The parsed LUT, or None when its file is gone (the picture then goes without it)."""
    key = (str(root), identity)
    if key not in _CACHE:
        try:
            _CACHE[key] = parse_cube(path(identity, root).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if len(_CACHE) > 8:
            _CACHE.pop(next(iter(_CACHE)))
    return _CACHE[key]


def lut_fields(value):
    """The LUT part of a colour record: {'lut': id, 'lut_amount': 0..1 (left out at 1)} or {}."""
    if not isinstance(value, dict) or not isinstance(value.get('lut'), str) or not LUT_ID.fullmatch(value['lut']):
        return {}
    result = dict(lut=value['lut'])
    amount = value.get('lut_amount', 1)
    if type(amount) in (int, float) and math.isfinite(amount) and amount != 1:
        result['lut_amount'] = round(min(1., max(0., amount)), 4)
    return result
