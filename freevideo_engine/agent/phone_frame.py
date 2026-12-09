"""App screens shown in a film as a real phone: a drawn handset with a soft shadow, a light glass sheen, a gentle 3D tilt
and slow camera motion, on a background that suits the shot. Everything is drawn here (no outside artwork), the screen
itself stays sharp and unblurred, and nothing depends on the app: any project's screenshots work.

Jason, 9 Dec 2026: the screens in the promos looked "a bit bland" (a flat screenshot on a blurred copy of itself).

Styles:
  scene  the phone floats over the shot it is laid on, which is softly blurred and dimmed behind it (default)
  studio the phone turns slowly in a clean dark space lit by the screen's own colour
  hero   the phone faces the camera, which pushes slowly in towards the screen
"""
import math

STYLES = ('scene', 'studio', 'hero')
DEFAULT_STYLE = 'scene'

BEZEL = .034          # frame width beyond the glass, as a share of the screen's width
CORNER = .135         # outer corner radius, as a share of the phone's width
STATUS = .042         # height of the dark strip above the screenshot that holds the camera (x 2.2), share of the glass's width
PHONE_TALL = .80      # the phone's height as a share of a portrait film's height (landscape: LANDSCAPE_TALL)
LANDSCAPE_TALL = .86
SAMPLE = 2            # drawn at twice the size, then reduced: clean edges on a tilted phone

_flat_cache = {}


def _ease(t):
    t = min(1., max(0., t))
    return t * t * (3 - 2 * t)


def _ease_out(t):
    t = min(1., max(0., t))
    return 1 - (1 - t) ** 3


def _rounded_mask(size, radius, scale=4):
    from PIL import Image, ImageDraw
    w, h = size
    big = Image.new('L', (w * scale, h * scale), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * scale - 1, h * scale - 1), radius * scale, fill=255)
    return big.resize(size, Image.LANCZOS)


def _top_colour(screen):
    """The colour of the screenshot's top edge, so the status strip above it looks like part of the app."""
    import numpy as np
    row = np.asarray(screen.crop((0, 0, screen.width, max(1, screen.height // 200))), np.float32).reshape(-1, 3)
    return tuple(int(v) for v in np.median(row, axis=0))


def accent(screen, key=None):
    """The screen's most telling colour, remembered for a still picture (`key`)."""
    if key is None:
        return _accent(screen)
    if ('accent', key) not in _flat_cache:
        _flat_cache[('accent', key)] = _accent(screen)
    return _flat_cache[('accent', key)]


def _accent(screen):
    """The screen's most telling colour (its most colourful well-lit pixels), for light and glow that match the app."""
    import numpy as np
    small = np.asarray(screen.convert('RGB').resize((48, 96)), np.float32) / 255
    flat = small.reshape(-1, 3)
    top, bottom = flat.max(axis=1), flat.min(axis=1)
    chroma = top - bottom
    pick = chroma >= np.percentile(chroma, 97)
    colour = flat[pick].mean(axis=0) if pick.any() and chroma[pick].mean() > .12 else np.array([.42, .48, .62])
    peak = colour.max() or 1
    return tuple(float(v) for v in colour / peak)  # brightest channel at 1


def _layout(screen_size, width):
    """Sizes of a phone `width` pixels wide holding a screen of `screen_size`."""
    bezel = max(3, round(width * BEZEL / (1 + 2 * BEZEL)))
    glass_w = width - 2 * bezel
    shot_h = round(screen_size[1] * glass_w / screen_size[0])
    status = round(glass_w * STATUS * 2.2)
    return dict(bezel=bezel, glass_w=glass_w, shot_h=shot_h, status=status, glass_h=status + shot_h,
                height=status + shot_h + 2 * bezel, radius=round(width * CORNER), edge=max(1, round(width * .004)))


def phone_ratio(screen_size):
    """Width over height of the drawn phone, side keys included."""
    size = _layout(screen_size, 1000)
    return (1000 + 6 * size['edge']) / size['height']


def _body(screen_size, width):
    """The empty handset (frame, rim light, side keys) and the glass's mask: drawn once per size."""
    key = ('body', screen_size, width)
    if key in _flat_cache:
        return _flat_cache[key]
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    size = _layout(screen_size, width)
    height, radius, edge = size['height'], size['radius'], size['edge']
    # A dark graphite band with a lighter rim, brighter at the top left as if lit from there.
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    light = 1 - ((xx / width) * .35 + (yy / height) * .65)
    body = np.stack([22 + 30 * light, 23 + 31 * light, 26 + 34 * light], axis=-1)
    phone = Image.fromarray(body.clip(0, 255).astype(np.uint8)).convert('RGBA')
    outer = _rounded_mask((width, height), radius)
    rim = Image.new('L', (width, height), 0)
    ImageDraw.Draw(rim).rounded_rectangle((0, 0, width - 1, height - 1), radius, outline=255, width=edge)
    rim = rim.filter(ImageFilter.GaussianBlur(edge * .6))
    rim_light = Image.fromarray((np.asarray(rim, np.float32) * (.25 + .5 * light)).clip(0, 255).astype(np.uint8))
    phone = Image.composite(Image.new('RGBA', (width, height), (200, 205, 215, 255)), phone, rim_light)
    phone.putalpha(outer)
    # Side keys, just proud of the frame.
    full = Image.new('RGBA', (width + 6 * edge, height), (0, 0, 0, 0))
    keys = ImageDraw.Draw(full)
    for top, length, side in ((.20, .06, 0), (.28, .09, 0), (.39, .09, 0), (.30, .14, 1)):
        x = 0 if side == 0 else width
        keys.rounded_rectangle((x, round(height * top), x + 6 * edge, round(height * (top + length))), 3 * edge,
                               fill=(38, 40, 46, 255))
    full.alpha_composite(phone, (3 * edge, 0))
    mask = _rounded_mask((size['glass_w'], size['glass_h']), max(2, radius - size['bezel']))
    info = dict(image=full, mask=mask, size=size, glass=(3 * edge + size['bezel'], size['bezel'], size['glass_w'], size['glass_h']))
    if len(_flat_cache) > 16:
        _flat_cache.clear()
    _flat_cache[key] = info
    return info


def flat_phone(screen, width, key=None):
    """The phone, face on, `width` pixels wide, as {image: RGBA picture, glass: (x, y, w, h)}. The screenshot is scaled
    once, with Lanczos, so it stays sharp. `key` names a still picture so it is drawn once, not for every frame."""
    cached = ('phone', key, screen.size, width)
    if key is not None and cached in _flat_cache:
        return _flat_cache[cached]
    from PIL import Image, ImageDraw
    body = _body(screen.size, width)
    size = body['size']
    screen = screen.convert('RGB')
    # The status strip, in the app's own top colour, holds the camera above the screenshot.
    glass = Image.new('RGB', (size['glass_w'], size['glass_h']), _top_colour(screen))
    glass.paste(screen.resize((size['glass_w'], size['shot_h']), Image.LANCZOS), (0, size['status']))
    dot = max(3, round(size['glass_w'] * .028))
    cx, cy = size['glass_w'] // 2, size['status'] // 2
    draw = ImageDraw.Draw(glass)
    draw.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=(6, 6, 8))
    draw.ellipse((cx - dot * .35, cy - dot * .35, cx + dot * .05, cy + dot * .05), fill=(28, 32, 44))
    image = body['image'].copy()
    image.paste(glass, body['glass'][:2], body['mask'])
    info = dict(image=image, glass=body['glass'])
    if key is not None:
        _flat_cache[cached] = info
    return info


def _coefficients(target, source):
    """PIL perspective coefficients that map output corners `target` back to input corners `source`."""
    import numpy as np
    rows, values = [], []
    for (x, y), (u, v) in zip(target, source):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        values += [u, v]
    return np.linalg.solve(np.array(rows, float), np.array(values, float)).tolist()


def _corners(w, h, centre, yaw, pitch, roll, focal):
    """Where the corners of a w x h card land after turning it (degrees) and seen from `focal` pixels away."""
    a, b, c = (math.radians(v) for v in (yaw, pitch, roll))
    out = []
    for x, y in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        x, y = x * math.cos(c) - y * math.sin(c), x * math.sin(c) + y * math.cos(c)
        x, z = x * math.cos(a), x * math.sin(a)
        y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
        k = focal / (focal + z)
        out.append((centre[0] + x * k, centre[1] + y * k))
    return out


def _background(style, width, height, host, tint):
    import numpy as np
    from PIL import Image, ImageFilter
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    dist = np.sqrt(((xx - width * .5) / width) ** 2 + ((yy - height * .45) / height) ** 2)
    if style == 'scene' and host is not None:
        small = Image.fromarray(np.ascontiguousarray(host[..., :3])).resize((max(8, width // 8), max(8, height // 8)),
                                                                             Image.BILINEAR)
        soft = small.filter(ImageFilter.GaussianBlur(max(1.5, width / 8 / 90))).resize((width, height), Image.BICUBIC)
        return np.asarray(soft, np.float32) * (.6 - .3 * np.clip(dist, 0, 1))[..., None]
    # A clean studio: near black, lifted by a broad glow of the screen's own colour behind the phone.
    glow = np.exp(-(dist / .38) ** 2)[..., None]
    return np.array([9, 9, 12], np.float32) + glow * np.array(tint, np.float32) * 105


_sheen_cache = {}


def _sheen(info, size, t):
    """A faint diagonal reflection across the glass that drifts as the phone moves; the screen stays readable."""
    import numpy as np
    key = (info['glass'], size)
    if key not in _sheen_cache:
        if len(_sheen_cache) > 64:
            _sheen_cache.clear()
        w, h = size
        x0, y0, gw, gh = info['glass']
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        inside = np.zeros((h, w), np.float32)
        inside[y0:y0 + gh, x0:x0 + gw] = 1
        _sheen_cache[key] = (xx / w * .8 + yy / h * .55, (np.clip(.25 - yy / h, 0, None) * .08) * inside, inside)
    diagonal, top, inside = _sheen_cache[key]
    return np.exp(-((diagonal - (.15 + .5 * t)) / .12) ** 2) * .06 * inside + top


def render(screen, width, height, t, style=DEFAULT_STYLE, host=None, key=None):
    """One frame (an RGB uint8 array, height x width) of `screen` (a PIL picture) shown as a phone at time t (0 to 1
    through the overlay). `host` is the film's own frame under it, used by the scene style; `key` names a still
    picture, so its phone is drawn once."""
    import numpy as np
    from PIL import Image, ImageFilter
    style = style if style in STYLES else DEFAULT_STYLE
    s = SAMPLE
    W, H = width * s, height * s
    portrait = height >= width
    tint = accent(screen, key) if style == 'studio' else (1, 1, 1)
    e = _ease(t)
    if style == 'scene':
        rise = _ease_out(t / .35)
        yaw, pitch, roll = -12 + 6 * e, 4 - 2 * e, -1.5 + .8 * e
        zoom = .97 + .05 * e
        lift = (1 - rise) * .05
    elif style == 'studio':
        yaw, pitch, roll = 20 - 12 * e, 5 - 2.5 * e, 0
        zoom = .95 + .06 * e
        lift = -.01 * math.sin(math.pi * t)
    else:  # hero: face on, pushing in towards the upper half of the screen
        yaw, pitch, roll = 0, 0, 0
        zoom = 1 + .30 * e
        lift = 0
    tall = (PHONE_TALL if portrait else LANDSCAPE_TALL) * H
    ratio = phone_ratio(screen.size)
    phone_h = tall * zoom
    info = flat_phone(screen, max(8, int(round(tall * ratio * 1.3 / 8) * 8)), key)  # one size for every frame: drawn once
    picture = info['image']
    pw, ph = picture.size
    k = phone_h / ph
    centre = (W / 2, H * (.5 + lift)) if style != 'hero' else (W / 2, H / 2 + phone_h * .22 * e)
    corners = _corners(pw * k, ph * k, centre, yaw, pitch, roll, focal=max(W, H) * 1.6)
    coeffs = _coefficients(corners, [(0, 0), (pw, 0), (pw, ph), (0, ph)])

    rgba = np.asarray(picture, np.float32)
    lit = rgba[..., :3] + (_sheen(info, (pw, ph), t) * 255)[..., None]
    if style == 'studio':  # the screen's colour catches the frame's far edge
        rim = np.clip(np.linspace(-1, 1, pw, dtype=np.float32), 0, 1) ** 8 * (rgba[..., 3] / 255) * (1 - _sheen_cache[(info['glass'], (pw, ph))][2])
        lit += rim[..., None] * np.array(tint, np.float32) * 80
    picture = Image.fromarray(np.concatenate([lit.clip(0, 255), rgba[..., 3:]], axis=-1).astype(np.uint8), 'RGBA')
    warped = picture.transform((W, H), Image.PERSPECTIVE, coeffs, Image.BICUBIC).resize((width, height), Image.LANCZOS)
    alpha = np.asarray(warped.getchannel('A'), np.float32)[..., None] / 255

    base = _background(style, width, height, host, tint)
    # Shadow: a wide soft one falling down and away, plus a tight one where the phone meets its own shade.
    small = warped.getchannel('A').resize((max(8, width // 4), max(8, height // 4)), Image.BILINEAR)
    wide = Image.new('L', small.size, 0)
    wide.paste(small, (0, round(small.height * .025)))
    wide = np.asarray(wide.filter(ImageFilter.GaussianBlur(small.height * .035)).resize((width, height), Image.BILINEAR),
                      np.float32) / 255
    tight = np.asarray(small.filter(ImageFilter.GaussianBlur(small.height * .006)).resize((width, height), Image.BILINEAR),
                       np.float32) / 255
    base *= 1 - np.clip(wide * .6 + tight * .35, 0, .85)[..., None]
    out = base * (1 - alpha) + np.asarray(warped, np.float32)[..., :3] * alpha
    out += np.random.default_rng(int(t * 1000)).uniform(-.5, .5, out.shape[:2])[..., None] * (1 - alpha)  # no banding
    return (out + .5).clip(0, 255).astype(np.uint8)
