"""Camera path presets (fork addition, plan 6.1): a guide clip made from the opening picture, moving the way the camera
should, given to the video as a depth-only reference (the engine turns it into depth and follows it for its first
steps). Push in, pull out, pan, crane and orbit.

The clip is saved under <input>/freevideo/camera/ and used as {"file": ..., "role": "reference", "depth": true}.
"""
import hashlib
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
    """How near each pixel is, 0 far to 1 near.
    shortcut: guessed from height in the frame (floor near the bottom is near), upgrade to the depth model for indoor
    close-ups where that guess is poor."""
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


def frames(image, preset, size, count):
    """The guide clip's frames (PIL RGB) for one preset."""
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
    """Writes the guide clip for `opening` (a file in the input folder) and returns its input-relative name."""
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
    key = hashlib.sha256(('%s|%s|%s|%d|%d|%d' % (source.stat().st_mtime_ns, opening, preset, count, width, height)).encode()).hexdigest()[:16]
    out = root / 'freevideo' / 'camera' / ('%s-%s.mp4' % (key, preset))
    if not out.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        image = Image.open(source).convert('RGB')
        part = out.with_name(out.stem + '.part.mp4')
        with av.open(str(part), 'w') as container:
            stream = container.add_stream('libx264', rate=FPS)
            stream.width, stream.height, stream.pix_fmt = width, height, 'yuv420p'
            stream.options = {'crf': '16'}
            for frame in frames(image, preset, (width, height), count):
                for packet in stream.encode(av.VideoFrame.from_ndarray(np.asarray(frame), format='rgb24')):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        part.replace(out)
    return out.relative_to(root).as_posix()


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
        return web.json_response(dict(file=name, row=dict(file=name, role='reference', enabled=True, depth=True)))
