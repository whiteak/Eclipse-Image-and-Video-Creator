"""Camera path presets (fork addition, plan 6.1): a guide clip made from the opening picture, moving the way the camera
should, given to the video as a depth-only reference (the engine turns it into depth and follows it for its first
steps). Push in, pull out, pan, crane and orbit.

The clip is saved under <input>/freevideo/camera/ and used as {"file": ..., "role": "reference", "depth": true}.
"""
import hashlib
import json
import math
from pathlib import Path

PRESETS = ('push_in', 'pull_out', 'pan_left', 'pan_right', 'crane_up', 'crane_down', 'orbit_left', 'orbit_right')
ZOOM = 1.28          # push in / pull out end this much closer / start this much closer
TRAVEL = .16         # pan and crane move the view this share of the frame
PARALLAX = .06       # orbit: the nearest things move this share of the width against the farthest
FPS = 24


def ease(x):
    return .5 - .5 * math.cos(math.pi * x)


def view(image, size, zoom, dx, dy):
    """The picture seen through a camera `zoom` times closer, moved by (dx, dy) shares of the frame, at `size`."""
    from PIL import Image
    w, h = image.size
    cw, ch = w / zoom, h / zoom
    left = (w - cw) / 2 + dx * w
    top = (h - ch) / 2 + dy * h
    left, top = min(max(left, 0), w - cw), min(max(top, 0), h - ch)
    return image.transform(size, Image.EXTENT, (left, top, left + cw, top + ch), Image.BICUBIC)


def near(height, width):
    """How near each pixel is, 0 far to 1 near, guessed from height in the frame (floor near the bottom is near): the
    fallback when the depth model is not downloaded (depth_of)."""
    import numpy as np
    rows = np.linspace(0, 1, height, dtype=np.float32) ** 1.5
    return np.repeat(rows[:, None], width, axis=1)


def orbit(image, size, phase, depth):
    """The picture with near things moved against far ones by `phase` (-1..1): a small orbit around the subject."""
    import numpy as np
    from PIL import Image
    from scipy.ndimage import map_coordinates
    base = np.asarray(view(image, size, 1.08, 0, 0), np.float32)    # a little room at the edges for the move
    h, w = base.shape[:2]
    shift = (depth - .5) * PARALLAX * w * phase
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    out = np.stack([map_coordinates(base[..., c], [ys, xs - shift], order=1, mode='nearest') for c in range(3)], axis=-1)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def depth_of(source, size):
    """How near each pixel of the picture is, 0 far to 1 near, as float32 (height, width) at `size`, lined up with
    view(image, size, 1, 0, 0); from the Depth Anything V2 Small model Eclipse already ships (depth_reference, one CPU
    frame). Scaled between the 2nd and 98th percentiles so one bright window or a black corner does not squash the rest.
    None (and one log line) when the model is not downloaded or anything else fails: the move is then flat as before."""
    try:
        import numpy as np
        from PIL import Image
        from .depth_reference import convert
        path = convert(source, mode='still', device='cpu')
        raw = np.asarray(Image.open(path), np.float32)
        raw = np.asarray(Image.fromarray(raw, 'F').resize(tuple(size), Image.BILINEAR), np.float32)
        lo, hi = np.percentile(raw, [2, 98])
        return np.clip((raw - lo) / max(float(hi - lo), 1e-6), 0, 1).astype(np.float32)
    except Exception as error:  # noqa: BLE001 - the flat move is the fallback
        print('[Eclipse] camera path: no depth for %s (%s); the move is flatter' % (Path(str(source)).name, error))
        return None


def _base(image, size, zoom, depth):
    """The whole picture at `zoom` times the guide size (its centre crop is view(image, size, zoom, 0, 0)), as float32,
    with the depth (given at `size` for the whole picture) at the same size."""
    import numpy as np
    from PIL import Image
    w, h = max(size[0], round(size[0] * zoom)), max(size[1], round(size[1] * zoom))
    base = np.asarray(image.resize((w, h), Image.BICUBIC), np.float32)
    deep = np.asarray(Image.fromarray(depth.astype(np.float32), 'F').resize((w, h), Image.BILINEAR), np.float32)
    return base, deep


def _sample(base, ys, xs):
    import numpy as np
    from PIL import Image
    from scipy.ndimage import map_coordinates
    out = np.stack([map_coordinates(base[..., c], [ys, xs], order=1, mode='nearest') for c in range(3)], axis=-1)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def deep_frames(image, preset, size, count, depth):
    """The guide clip's frames with real parallax (11 Dec 2026): near things move more than far ones, from the depth of
    the picture. Near things (depth 1) move exactly as the flat preset moves the whole picture, so each move keeps its
    end framing on the subject; far things zoom or slide less. Inverse mapping uses the depth at the output pixel."""
    import numpy as np
    W, H = size
    if preset.startswith('orbit'):
        deep = np.asarray(_base(image, size, 1.08, depth)[1], np.float32)
        top, left = (deep.shape[0] - H) // 2, (deep.shape[1] - W) // 2
        here = deep[top:top + H, left:left + W]
        for index in range(count):
            p = ease(index / max(1, count - 1))
            yield orbit(image, size, (2 * p - 1) * (1 if preset == 'orbit_right' else -1), here)
        return
    zoom = 1. if preset in ('push_in', 'pull_out') else 1 + TRAVEL * 1.2
    base, deep = _base(image, size, zoom, depth)
    top, left = (base.shape[0] - H) / 2, (base.shape[1] - W) / 2
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    cy, cx = (H - 1) / 2, (W - 1) / 2
    from scipy.ndimage import map_coordinates

    def depth_at(y, x):
        # The depth where a pixel comes from if it were near: near things win where they move over far ones, so a
        # near face grows over the wall behind it instead of being cut by it (depth read at the output pixel kept the
        # face's outline still while its inside zoomed).
        return map_coordinates(deep, [y, x], order=1, mode='nearest')
    for index in range(count):
        p = ease(index / max(1, count - 1))
        if preset in ('push_in', 'pull_out'):
            amount = (ZOOM - 1) * (p if preset == 'push_in' else 1 - p)
            here = depth_at(top + cy + (ys - cy) / (1 + amount), left + cx + (xs - cx) / (1 + amount))
            scale = 1 + amount * (.35 + .65 * here)
            yield _sample(base, top + cy + (ys - cy) / scale, left + cx + (xs - cx) / scale)
        elif preset in ('pan_left', 'pan_right', 'crane_up', 'crane_down'):
            sign = -1 if preset in ('pan_left', 'crane_up') else 1
            along = (W if preset.startswith('pan') else H) * zoom
            most = sign * TRAVEL * (p - .5) * along
            pan = preset.startswith('pan')
            at = (lambda move: depth_at(top + ys, left + xs + move)) if pan else (lambda move: depth_at(top + ys + move, left + xs))
            first = at(most)
            shift = most * (.3 + .7 * first)
            # Behind a near thing that has slid away, the far shift lands back on the near thing and drew it twice;
            # there the wall beside it is stretched instead (what was hidden is unknown either way).
            shift = np.where(at(shift) - first > .3, most, shift)
            yield _sample(base, top + ys, left + xs + shift) if pan else _sample(base, top + ys + shift, left + xs)
        else:
            raise ValueError('Unknown camera path: %s' % preset)


def frames(image, preset, size, count, depth=None):
    """The guide clip's frames (PIL RGB) for one preset; with `depth` (depth_of), moves with real parallax."""
    if depth is not None:
        yield from deep_frames(image, preset, size, count, depth)
        return
    depth = near(size[1], size[0]) if preset.startswith('orbit') else None
    for index in range(count):
        p = ease(index / max(1, count - 1))
        if preset == 'push_in':
            yield view(image, size, 1 + (ZOOM - 1) * p, 0, 0)
        elif preset == 'pull_out':
            yield view(image, size, ZOOM - (ZOOM - 1) * p, 0, 0)
        elif preset in ('pan_left', 'pan_right'):
            sign = -1 if preset == 'pan_left' else 1
            yield view(image, size, 1 + TRAVEL * 1.2, sign * TRAVEL * (p - .5), 0)
        elif preset in ('crane_up', 'crane_down'):
            sign = -1 if preset == 'crane_up' else 1
            yield view(image, size, 1 + TRAVEL * 1.2, 0, sign * TRAVEL * (p - .5))
        elif preset in ('orbit_left', 'orbit_right'):
            yield orbit(image, size, (2 * p - 1) * (1 if preset == 'orbit_right' else -1), depth)
        else:
            raise ValueError('Unknown camera path: %s' % preset)


def guide(input_root, opening, preset, seconds, width, height):
    """Writes the guide clip for `opening` (a file in the input folder) and returns its input-relative name. A sidecar
    <clip>.json says depth_source 'model' or 'guess' (guide_info)."""
    import av
    import numpy as np
    from PIL import Image
    if preset not in PRESETS:
        raise ValueError('Unknown camera path: %s' % preset)
    root = Path(input_root).resolve()
    source = (root / opening).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError('Unknown opening picture: %s' % opening)
    count = max(2, round(float(seconds) * FPS))
    depth = depth_of(source, (width, height))
    # depth or flat in the key: a flat clip made while the model was missing is not reused once it is downloaded.
    key = hashlib.sha256(('%s|%s|%s|%d|%d|%d|%s' % (source.stat().st_mtime_ns, opening, preset, count, width, height,
                                                    'flat' if depth is None else 'depth')).encode()).hexdigest()[:16]
    out = root / 'freevideo' / 'camera' / ('%s-%s.mp4' % (key, preset))
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        image = Image.open(source).convert('RGB')
        part = out.with_name(out.stem + '.part.mp4')
        with av.open(str(part), 'w') as container:
            stream = container.add_stream('libx264', rate=FPS)
            stream.width, stream.height, stream.pix_fmt = width, height, 'yuv420p'
            stream.options = {'crf': '16'}
            for frame in frames(image, preset, (width, height), count, depth):
                for packet in stream.encode(av.VideoFrame.from_ndarray(np.asarray(frame), format='rgb24')):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        part.replace(out)
        out.with_suffix('.json').write_text(json.dumps(dict(depth_source='guess' if depth is None else 'model')), encoding='utf-8')
    return out.relative_to(root).as_posix()


def guide_info(input_root, name):
    """{depth_source: 'model' | 'guess'} for a guide clip guide() made (its sidecar); 'guess' when unknown."""
    try:
        return json.loads((Path(input_root) / name).with_suffix('.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return dict(depth_source='guess')


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_camera_paths', False):
        return
    server._freevideo_camera_paths = True

    @server.routes.post('/freevideo/camera-path')
    async def camera_route(request):
        """{opening, preset, seconds, width, height} -> {file, row}: the guide clip and the media row that uses it."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            name = await asyncio.to_thread(guide, folder_paths.get_input_directory(), body.get('opening'), body.get('preset'),
                                           float(body.get('seconds', 10)), int(body.get('width', 832)), int(body.get('height', 1472)))
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        info = guide_info(folder_paths.get_input_directory(), name)
        return web.json_response(dict(file=name, row=dict(file=name, role='reference', enabled=True, depth=True),
                                      depth_source=info.get('depth_source', 'guess')))
