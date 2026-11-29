"""Tracked graphics (fork addition, plan 6.3): a logo, picture or screen recording pinned onto a flat surface in a
take (a phone screen, a sign, a wall) and kept there as the camera and the surface move.

The user gives the surface's four corners on the first frame (top left, top right, bottom right, bottom left).
Textured points on and around the surface are followed from frame to frame by patch matching, a perspective
(homography) is fitted to them each frame with outliers left out, and the corners ride on it. The graphic is warped
into the corners and blended in with a soft edge.
"""
from pathlib import Path

import numpy as np

PATCH, SEARCH = 12, 18          # half sizes in pixels at the working size: the patch matched, and how far it may move
WORK = 540                      # the short side of the working (tracking) size
POINTS = 40                     # textured points followed
SURE = .6                       # a point is used only when its match is at least this alike
SMOOTH = 5                      # frames the corners are averaged over (centred)
REFINE = 3                      # pixels: how far the correction against frame 0 may move a point


def grey(frame, scale):
    from PIL import Image
    image = Image.fromarray(frame).convert('L')
    return np.asarray(image.resize((round(image.width * scale), round(image.height * scale)), Image.BILINEAR), np.float32)


def _normaliser(points):
    """Moves points to their centre and scales them to an average distance of sqrt(2) (Hartley), for a stable fit."""
    points = np.asarray(points, np.float64)
    centre = points.mean(axis=0)
    spread = np.sqrt(2) / max(np.linalg.norm(points - centre, axis=1).mean(), 1e-9)
    return np.array([[spread, 0, -spread * centre[0]], [0, spread, -spread * centre[1]], [0, 0, 1]])


def homography(src, dst):
    """3x3 H with dst ~ H @ src for four or more point pairs (normalised least squares, DLT)."""
    ns, nd = _normaliser(src), _normaliser(dst)
    rows = []
    for (x, y), (u, v) in zip(apply(ns, src), apply(nd, dst)):
        rows.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        rows.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    _, _, vt = np.linalg.svd(np.asarray(rows, np.float64))
    h = np.linalg.inv(nd) @ vt[-1].reshape(3, 3) @ ns
    return h / h[2, 2]


def apply(h, points):
    p = np.c_[np.asarray(points, np.float64), np.ones(len(points))] @ h.T
    return p[:, :2] / p[:, 2:3]


def affine(src, dst):
    """3x3 affine map (no perspective) with dst ~ A @ src, least squares; steadier than a homography on generated
    video, whose surfaces are seldom perfectly flat and whose far corners often leave the frame."""
    src, dst = np.asarray(src, np.float64), np.asarray(dst, np.float64)
    m, *_ = np.linalg.lstsq(np.c_[src, np.ones(len(src))], dst, rcond=None)
    return np.vstack([m.T, [0, 0, 1]])


def robust(src, dst, rounds=200, tolerance=1.5, perspective=False):
    """A map from point pairs (affine, or a homography with `perspective`), refitted on the largest set that agrees
    within `tolerance` pixels (RANSAC)."""
    src, dst = np.asarray(src), np.asarray(dst)
    fit, need = (homography, 4) if perspective else (affine, 3)
    best = np.ones(len(src), bool)
    if len(src) > 4:
        rng, best_count = np.random.default_rng(0), 0
        for _ in range(rounds):
            pick = rng.choice(len(src), need, replace=False)
            try:
                h = fit(src[pick], dst[pick])
            except np.linalg.LinAlgError:
                continue
            good = np.linalg.norm(apply(h, src) - dst, axis=1) < tolerance
            if good.sum() > best_count:
                best, best_count = good, good.sum()
        if best.sum() < need + 2:
            best = np.ones(len(src), bool)
    return fit(src[best], dst[best]), best


def inside(polygon, xs, ys):
    """Whether each (x, y) is inside the polygon (ray casting)."""
    result = np.zeros(len(xs), bool)
    for (x1, y1), (x2, y2) in zip(polygon, np.roll(polygon, -1, axis=0)):
        crosses = (y1 > ys) != (y2 > ys)
        at = (x2 - x1) * (ys - y1) / np.where(y2 == y1, 1e-9, y2 - y1) + x1
        result ^= crosses & (xs < at)
    return result


def pick_points(image, quad):
    """Textured points inside the surface and in a band around it (the surface itself may be a plain screen)."""
    from scipy.ndimage import uniform_filter
    h, w = image.shape
    gy, gx = np.gradient(image)
    # Corner-like texture (both directions), so a point on a straight edge cannot slide along it.
    sxx, syy, sxy = (uniform_filter(v, 2 * PATCH + 1) for v in (gx * gx, gy * gy, gx * gy))
    strength = (sxx + syy) / 2 - np.sqrt(((sxx - syy) / 2) ** 2 + sxy ** 2)
    centre = quad.mean(axis=0)
    margin = PATCH + SEARCH
    ys, xs = np.mgrid[margin:h - margin:4, margin:w - margin:4]
    xs, ys = xs.ravel(), ys.ravel()
    near = inside(centre + (quad - centre) * 1.8, xs, ys)
    xs, ys = xs[near], ys[near]
    values = strength[ys, xs]
    chosen = []
    for i in np.argsort(-values):            # strongest first, kept apart from each other
        if values[i] <= 1e-2:
            break
        if all(abs(xs[i] - x) + abs(ys[i] - y) > 1.5 * PATCH for x, y in chosen):
            chosen.append((float(xs[i]), float(ys[i])))
        if len(chosen) >= POINTS:
            break
    return np.asarray(chosen, np.float64)


def follow(previous, current, points, search=SEARCH):
    """Where each point went from `previous` to `current` (sub-pixel), and how alike the match is (-1..1)."""
    from numpy.lib.stride_tricks import sliding_window_view
    moved, sure = [], []
    h, w = current.shape
    for x, y in points:
        xi, yi = int(round(x)), int(round(y))
        if not (PATCH + search <= xi < w - PATCH - search and PATCH + search <= yi < h - PATCH - search):
            moved.append((x, y))
            sure.append(-1.)
            continue
        patch = previous[yi - PATCH:yi + PATCH + 1, xi - PATCH:xi + PATCH + 1]
        area = current[yi - PATCH - search:yi + PATCH + search + 1, xi - PATCH - search:xi + PATCH + search + 1]
        windows = sliding_window_view(area, patch.shape)
        p = patch - patch.mean()
        wm = windows - windows.mean(axis=(2, 3), keepdims=True)
        score = (wm * p).sum(axis=(2, 3)) / (np.sqrt((wm * wm).sum(axis=(2, 3)) * (p * p).sum()) + 1e-6)
        j, i = np.unravel_index(np.argmax(score), score.shape)
        dx = dy = 0.
        if 0 < i < score.shape[1] - 1:       # a parabola through the peak and its neighbours: sub-pixel position
            a, b, c = score[j, i - 1], score[j, i], score[j, i + 1]
            dx = .5 * (a - c) / (a - 2 * b + c - 1e-9)
        if 0 < j < score.shape[0] - 1:
            a, b, c = score[j - 1, i], score[j, i], score[j + 1, i]
            dy = .5 * (a - c) / (a - 2 * b + c - 1e-9)
        moved.append((x + i - search + float(np.clip(dx, -.5, .5)), y + j - search + float(np.clip(dy, -.5, .5))))
        sure.append(float(score[j, i]))
    return np.asarray(moved), np.asarray(sure)


def track(frames, corners, perspective=False):
    """The surface's four corners (full-size pixels) on every frame."""
    height, width = frames[0].shape[:2]
    scale = WORK / min(height, width)
    quad = np.asarray(corners, np.float64) * scale
    previous = first = grey(frames[0], scale)
    start = pick_points(previous, quad)
    if len(start) < 6:
        raise ValueError('Not enough detail on or around that surface to follow it. Pick a surface with edges or texture near it.')
    total, points = np.eye(3), start.copy()      # total maps frame 0 to the current frame
    result = [np.asarray(corners, np.float64)]
    for frame in frames[1:]:
        current = grey(frame, scale)
        moved, sure = follow(previous, current, points)
        keep = sure > SURE
        if keep.sum() >= 6:
            # Fitted from frame 0's points straight to where they are now, so small errors do not add up.
            total, _ = robust(start[keep], moved[keep], perspective=perspective)
            # Then frame 0, warped by that estimate, is matched against this frame and the fit corrected: matching
            # only frame to frame would carry each frame's small error into the next.
            reference = warp_grey(first, total, current.shape)
            fixed, alike = follow(reference, current, apply(total, start), REFINE)
            keep = alike > SURE
            if keep.sum() >= 6:
                total, _ = robust(start[keep], fixed[keep], perspective=perspective)
        points = apply(total, start)
        previous = current
        result.append(apply(total, quad) / scale)
    return smooth(result)


def smooth(quads, span=SMOOTH):
    """Corners averaged over `span` frames centred on each frame: no lag (the whole take is known), and the small
    wobble left when most points have left the frame is gone. The first frame stays exactly where it was placed."""
    q = np.asarray(quads, np.float64)
    if len(q) < span:
        return list(q)
    pad = span // 2
    # Mirrored about the end frames (2*end - neighbour), so steady motion stays exact up to the first and last frame.
    padded = np.concatenate([2 * q[:1] - q[pad:0:-1], q, 2 * q[-1:] - q[-2:-pad - 2:-1]])
    kernel = np.ones(span) / span
    out = np.apply_along_axis(lambda v: np.convolve(v, kernel, 'valid'), 0, padded)
    out[0] = q[0]
    return list(out)


def warp_grey(image, h, shape):
    """A grey working frame moved by homography `h` (frame 0 to now), at `shape`."""
    from PIL import Image
    inverse = np.linalg.inv(h)
    inverse /= inverse[2, 2]
    moved = Image.fromarray(image).transform((shape[1], shape[0]), Image.PERSPECTIVE, tuple(inverse.ravel()[:8]), Image.BILINEAR)
    return np.asarray(moved, np.float32)


def warp(graphic, size, corners):
    """The graphic (PIL RGBA) warped so its corners land on `corners` (TL, TR, BR, BL) in a frame of `size`."""
    from PIL import Image, ImageFilter
    gw, gh = graphic.size
    h = homography(corners, [(0, 0), (gw, 0), (gw, gh), (0, gh)])     # output -> graphic, the way PIL wants it
    layer = graphic.transform(size, Image.PERSPECTIVE, tuple(h.ravel()[:8]), Image.BICUBIC)
    layer.putalpha(layer.getchannel('A').filter(ImageFilter.GaussianBlur(1.2)))   # a soft edge, no hard cut-out line
    return layer


def place(video, out, corners, graphic_path, opacity=1., perspective=False):
    """Writes the take with the graphic pinned to the tracked surface; returns the corners on every frame. A graphic
    with no transparency (a glowing logo on black) is screen-blended, so its black does not show."""
    import av
    from PIL import Image
    from .finish import read_audio
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        frames = [f.to_ndarray(format='rgb24') for f in container.decode(stream)]
    path = Path(graphic_path)
    moving = path.suffix.lower() in ('.mp4', '.mov', '.webm', '.mkv')
    if moving:
        with av.open(str(path)) as container:
            art = [f.to_image().convert('RGBA') for f in container.decode(video=0)]
    else:
        art = [Image.open(path)]
    screen = moving or 'A' not in art[0].getbands()
    art = [a.convert('RGBA') for a in art]
    quads = track(frames, corners, perspective)
    rate = 48000
    audio = read_audio(video, rate)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.stem + '.part.mp4')
    with av.open(str(part), 'w') as container:
        vs = container.add_stream('libx264', rate=round(fps))
        vs.width, vs.height, vs.pix_fmt = frames[0].shape[1], frames[0].shape[0], 'yuv420p'
        vs.options = {'crf': '18'}
        aus = container.add_stream('aac', rate=rate) if audio.shape[1] else None
        if aus is not None:
            aus.layout = 'stereo'
        for index, (frame, quad) in enumerate(zip(frames, quads)):
            base = Image.fromarray(frame).convert('RGBA')
            layer = warp(art[min(index, len(art) - 1)], base.size, quad)
            if opacity < 1:
                layer.putalpha(layer.getchannel('A').point(lambda a: int(a * opacity)))
            if screen:
                glow = np.asarray(layer, np.float32)
                art_rgb = glow[..., :3] * (glow[..., 3:4] / 255)
                done = (255 - (255 - frame.astype(np.float32)) * (255 - art_rgb) / 255).clip(0, 255).astype(np.uint8)
            else:
                done = np.asarray(Image.alpha_composite(base, layer).convert('RGB'))
            for packet in vs.encode(av.VideoFrame.from_ndarray(done, format='rgb24')):
                container.mux(packet)
        for packet in vs.encode():
            container.mux(packet)
        if aus is not None:
            for begin in range(0, audio.shape[1], 1024):
                chunk = av.AudioFrame.from_ndarray(np.ascontiguousarray(audio[:, begin:begin + 1024]), format='fltp', layout='stereo')
                chunk.sample_rate = rate
                for packet in aus.encode(chunk):
                    container.mux(packet)
            for packet in aus.encode():
                container.mux(packet)
    part.replace(out)
    return quads


def place_take(output_root, input_root, identity, corners, graphic, opacity=1., perspective=False):
    """Pins `graphic` (a file in the input folder) onto a saved take; writes <output>/finished/tracked/."""
    from .activity import track as activity
    from .report_card import take_folder
    root = Path(input_root).resolve()
    art = (root / str(graphic)).resolve()
    if not art.is_relative_to(root) or not art.is_file():
        raise ValueError('Unknown graphic: %s' % graphic)
    points = [(float(x), float(y)) for x, y in corners]
    if len(points) != 4:
        raise ValueError('Give the four corners of the surface')
    video = take_folder(output_root, identity) / 'video.mp4'
    out = Path(output_root) / 'finished' / 'tracked' / ('%s-%s.mp4' % (identity.replace('/', '-'), art.stem))
    with activity('tracked', 'Tracked graphic · ' + identity):
        place(video, out, points, art, float(opacity), bool(perspective))
    return dict(video=str(out))


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_tracked', False):
        return
    server._freevideo_tracked = True

    @server.routes.post('/freevideo/tracked-graphic')
    async def tracked_route(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            result = await asyncio.to_thread(place_take, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('id'), body.get('corners'), body.get('graphic'), body.get('opacity', 1),
                                             body.get('perspective', False))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error='Could not make it: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
