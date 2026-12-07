"""Still pictures for the layer track: a logo or a picture (PNG, JPEG or WebP), see-through parts kept.

A picture is kept once (by its contents) as an RGBA PNG under FreeVideo/.editor/pictures/<id>.png with its name and
size beside it. A layer part shows it by naming it in `picture` instead of having a `source`; the export lays it over
the picture through its own see-through parts (editor_layer.composite), the page shows the same file in an <img>.
"""
import hashlib
import io
import json
import re
from pathlib import Path

PICTURE_ID = re.compile(r'[0-9a-f]{16}')
MOST_BYTES = 32 * 1024 * 1024
MOST_SIDE = 4096
_CACHE = {}
_ROOT = None


def set_root(root):
    """Where pictures are kept (the output folder); found from ComfyUI when not set."""
    global _ROOT
    _ROOT = root
    _CACHE.clear()


def _root():
    if _ROOT is not None:
        return Path(_ROOT)
    import folder_paths
    return Path(folder_paths.get_output_directory())


def _folder(root=None):
    return Path(root if root is not None else _root()).resolve() / 'FreeVideo' / '.editor' / 'pictures'


def save(name, data, root=None):
    """Keep a picture file once and return its {id, name, width, height}."""
    from PIL import Image, ImageOps
    if not isinstance(data, (bytes, bytearray)) or not data or len(data) > MOST_BYTES:
        raise ValueError('Invalid picture file')
    if not isinstance(name, str):
        raise ValueError('Invalid picture name')
    name = re.sub(r'[\x00-\x1f\x7f]', '', name).strip()[:120] or 'Picture'
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ('PNG', 'JPEG', 'WEBP'):
                raise ValueError('Only PNG, JPEG or WebP pictures')
            if image.width * image.height > 80_000_000:
                raise ValueError('Picture is too large')
            image = ImageOps.exif_transpose(image).convert('RGBA')
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Unreadable picture') from error
    if max(image.size) > MOST_SIDE:
        image.thumbnail((MOST_SIDE, MOST_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, 'PNG', optimize=False)
    png = out.getvalue()
    identity = hashlib.sha256(png).hexdigest()[:16]
    folder = _folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (identity + '.png')).write_bytes(png)
    meta = dict(name=name, width=image.width, height=image.height)
    (folder / (identity + '.json')).write_text(json.dumps(meta), encoding='utf-8')
    return dict(id=identity, **meta)


def listed(root=None):
    folder, items = _folder(root), []
    if folder.is_dir():
        for found in sorted(folder.glob('*.json')):
            if PICTURE_ID.fullmatch(found.stem) and (folder / (found.stem + '.png')).is_file():
                try:
                    meta = json.loads(found.read_text(encoding='utf-8'))
                    items.append(dict(id=found.stem, name=str(meta.get('name', 'Picture'))[:120],
                                      width=int(meta['width']), height=int(meta['height'])))
                except (OSError, ValueError, TypeError, KeyError):
                    continue
    return sorted(items, key=lambda item: item['name'].lower())


def path(identity, root=None):
    if not isinstance(identity, str) or not PICTURE_ID.fullmatch(identity):
        raise ValueError('Invalid picture id')
    found = _folder(root) / (identity + '.png')
    if not found.is_file():
        raise FileNotFoundError('Picture unavailable')
    return found


def load(identity, root=None):
    """H x W x 4 uint8, or None when the file is gone (the layer then shows nothing)."""
    key = (str(root), identity)
    if key not in _CACHE:
        import numpy as np
        from PIL import Image
        try:
            with Image.open(path(identity, root)) as image:
                _CACHE[key] = np.asarray(image.convert('RGBA'))
        except (OSError, ValueError):
            return None
        if len(_CACHE) > 8:
            _CACHE.pop(next(iter(_CACHE)))
    return _CACHE[key]


def sized(identity, width, height, root=None):
    """The picture resized to width x height (premultiplied area resampling, so see-through edges stay clean)."""
    import numpy as np
    from PIL import Image
    rgba = load(identity, root)
    if rgba is None:
        return None
    image = Image.fromarray(rgba, 'RGBA')
    if image.size != (width, height):
        image = image.convert('RGBa').resize((width, height), Image.BICUBIC if width > image.width else Image.LANCZOS).convert('RGBA')
    return np.asarray(image)
