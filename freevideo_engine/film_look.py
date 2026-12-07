"""Film look, transitions and an exposure check for finished films (fork addition), all on the CPU with numpy.

Adapted from the finishing tools of ESCAPEMENT by Leon Lin (https://github.com/Leonxlnx/escapement, MIT License,
Copyright 2026 Leon Lin; see licenses/Escapement-MIT.txt): the lift/gamma/gain grade with split toning, halation
glow, vignette, mid-tone film grain, letterbox, light leak, the whip and zoom-blur moves, the luma dissolve and the
exposure scores. Changed here: frames are 8-bit RGB from the assembler, the looks are general presets instead of
one film's acts, grain comes from a small bank of noise tiles (fast enough for every frame of a long film), and the
exposure check reads a few frames of a take and words its findings for the take's Report Card.
"""
from __future__ import annotations

import math

import numpy as np

# The ways one shot can hand over to the next. "cut" has no overlap; every other kind overlaps the two shots for
# the transition's length.
TRANSITIONS = ('cut', 'crossfade', 'fade_black', 'luma', 'whip', 'zoom', 'flash')
LOOKS = ('none', 'modern', 'cinema', 'warm', 'cool', 'noir', 'vintage', 'dream',
         'night', 'luxury', 'lifestyle', 'social', 'classic', 'mono')
WIDE = 2.39  # letterbox ratio: the bars only go on a picture wider than tall

# lift/gain/gamma per channel, shadow and highlight tints, saturation, contrast, then the finishing passes.
_N = dict(lift=(0, 0, 0), gamma=(1, 1, 1), gain=(1, 1, 1), sh=(0, 0, 0), hi=(0, 0, 0), sat=1.0, con=0.0,
          glow=0.0, glow_threshold=.75, glow_tint=(1.0, .5, .3), vignette=0.0, grain=0.0, chroma=0.0, mono=False)
PRESETS = {
    'none': _N,
    # Clean present-day digital (Jason, 6 Dec 2026: "videos have a 80's look to them, I want a modern look"): a touch of
    # contrast and nothing else; no glow, grain, vignette or tint, which are what read as an old print.
    'modern': {**_N, 'con': .06, 'sat': 1.02},
    # Gentle teal shadows and warm highlights, a little glow, grain and vignette: the "movie" default.
    'cinema': {**_N, 'lift': (0.0, .004, .012), 'gamma': (1.0, 1.0, 1.02), 'gain': (1.04, 1.0, .95),
               'sh': (-.01, .015, .03), 'hi': (.03, .01, -.03), 'sat': 1.06, 'con': .12,
               'glow': .18, 'glow_threshold': .74, 'vignette': .25, 'grain': .022, 'chroma': .0010},
    'warm': {**_N, 'gain': (1.07, 1.0, .9), 'sh': (.01, .0, -.015), 'hi': (.035, .015, -.03), 'sat': 1.05, 'con': .08,
             'glow': .16, 'glow_tint': (1.0, .55, .3), 'vignette': .2, 'grain': .018},
    'cool': {**_N, 'lift': (0.0, .005, .015), 'gain': (.95, 1.0, 1.06), 'sh': (-.01, .01, .035), 'hi': (-.01, .005, .02),
             'sat': .95, 'con': .1, 'glow': .1, 'glow_tint': (.6, .8, 1.0), 'vignette': .22, 'grain': .018},
    # Black and white with deep blacks and a soft glow.
    'noir': {**_N, 'mono': True, 'con': .3, 'gamma': (.95, .95, .95), 'glow': .14, 'glow_tint': (1.0, 1.0, 1.0),
             'vignette': .38, 'grain': .035},
    # Faded blacks, warm cast, stronger grain: an old print.
    'vintage': {**_N, 'lift': (.05, .04, .02), 'gain': (1.02, .97, .86), 'hi': (.02, .01, -.02), 'sat': .82, 'con': .04,
                'glow': .12, 'vignette': .32, 'grain': .045, 'chroma': .0018},
    # Soft bright glow and lifted shadows.
    # The grades of the look presets (drama.LOOK_PRESETS, 7 Dec 2026): light touches that match each look's words, no
    # glow or vignette; only Classic film has a little grain.
    'night': {**_N, 'gamma': (1.06, 1.06, 1.06), 'sh': (-.005, .0, .012), 'con': .15},
    'luxury': {**_N, 'hi': (.02, .01, -.012), 'con': .2, 'sat': .94},
    'lifestyle': {**_N, 'lift': (.012, .008, .0), 'gain': (1.06, 1.0, .92), 'sat': 1.06, 'con': .04},
    'social': {**_N, 'sat': 1.14, 'con': .08},
    'classic': {**_N, 'lift': (.03, .025, .015), 'gain': (1.04, 1.0, .93), 'sat': .9, 'con': .06, 'glow': .08, 'grain': .02},
    'mono': {**_N, 'mono': True, 'con': .2},
    'dream': {**_N, 'lift': (.03, .025, .035), 'gain': (1.02, 1.0, 1.02), 'hi': (.02, .0, .02), 'sat': 1.04,
              'glow': .38, 'glow_threshold': .55, 'glow_tint': (1.0, .85, .9), 'vignette': .15, 'grain': .012},
}
_LUMA = np.array([.2126, .7152, .0722], np.float32)


def check_transition(kind):
    if kind not in TRANSITIONS:
        raise ValueError('transition must be one of: %s' % ', '.join(TRANSITIONS))
    return kind


def check_look(look):
    if look is None:
        return 'none'
    if look not in LOOKS:
        raise ValueError('look must be one of: %s' % ', '.join(LOOKS))
    return look


# --- Primitives (float32 RGB in 0..1) ------------------------------------------------------------------------------

def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a + 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


def ease(t):
    t = min(max(float(t), 0.), 1.)
    return t * t * (3 - 2 * t)


def luma(img):
    return img @ _LUMA


def box_blur(img, r, axis):
    if r < 1:
        return img
    c = np.cumsum(img, axis=axis, dtype=np.float32)
    pad = [(0, 0)] * img.ndim
    pad[axis] = (r + 1, r)
    c = np.pad(c, pad, mode='edge')
    hi, lo = [slice(None)] * img.ndim, [slice(None)] * img.ndim
    n = img.shape[axis]
    hi[axis], lo[axis] = slice(2 * r + 1, 2 * r + 1 + n), slice(0, n)
    return (c[tuple(hi)] - c[tuple(lo)]) / (2 * r + 1)


def blur(img, r, passes=2):
    for _ in range(passes):
        img = box_blur(box_blur(img, r, 0), r, 1)
    return img


def down(img, k):
    h, w = img.shape[0] // k * k, img.shape[1] // k * k
    return img[:h, :w].reshape(h // k, k, w // k, k, -1).mean(axis=(1, 3))


def up(img, k, shape):
    u = np.repeat(np.repeat(img, k, axis=0), k, axis=1)
    out = np.empty(shape, np.float32)
    out[:u.shape[0], :u.shape[1]] = u[:shape[0], :shape[1]]
    if u.shape[0] < shape[0]:
        out[u.shape[0]:] = out[u.shape[0] - 1]
    if u.shape[1] < shape[1]:
        out[:, u.shape[1]:] = out[:, u.shape[1] - 1:u.shape[1]]
    return out


def glow(img, threshold=.75, radius=24, strength=.25, tint=(1.0, .45, .25)):
    """Halation: the highlights blurred and added back, tinted (film halation is red-orange)."""
    k = 4
    if min(img.shape[:2]) < 4 * k:
        return img
    hl = np.clip(img - threshold, 0, None) / (1 - threshold)
    small = blur(down(hl, k), max(1, radius // k), passes=3)
    return img + up(small, k, img.shape) * np.array(tint, np.float32) * strength


class _Grid:
    def __init__(self):
        self.cache = {}

    def __call__(self, h, w):
        if (h, w) not in self.cache:
            self.cache.clear()
            self.cache[(h, w)] = np.mgrid[0:h, 0:w].astype(np.float32)
        return self.cache[(h, w)]


_grid = _Grid()


_scaled = {}


def scale_about_center(img, s):
    h, w = img.shape[:2]
    key = (h, w, round(float(s), 6))
    if key not in _scaled:
        if len(_scaled) > 64:
            _scaled.clear()
        yy, xx = _grid(h, w)
        sx = np.clip(((xx[0] - w / 2) / s + w / 2).astype(np.int32), 0, w - 1)
        sy = np.clip(((yy[:, 0] - h / 2) / s + h / 2).astype(np.int32), 0, h - 1)
        _scaled[key] = (sy, sx)
    sy, sx = _scaled[key]
    return img[sy][:, sx]


def chroma_ab(img, amount=.0015):
    if amount <= 0:
        return img
    out = img.copy()
    out[..., 0] = scale_about_center(img[..., 0], 1 + amount)
    out[..., 2] = scale_about_center(img[..., 2], 1 - amount)
    return out


def zoom_blur(img, amount=.08, samples=6):
    acc = np.zeros_like(img)
    for i in range(samples):
        acc += scale_about_center(img, 1 + amount * i / max(1, samples - 1))
    return acc / samples


def vignette_mask(h, w, strength, softness=.8):
    yy, xx = _grid(h, w)
    d = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / math.sqrt(2)
    return (1 - strength * smoothstep(1 - softness, 1.05, d))[..., None].astype(np.float32)


def letterbox(img, ratio=WIDE):
    """Black bars top and bottom down to `ratio`; a picture already that wide (or taller than wide) is left as it is."""
    h, w = img.shape[:2]
    if w <= h or w / h >= ratio - 1e-3:
        return img
    bar = int(round((h - w / ratio) / 2))
    if bar > 0:
        img = img.copy()
        img[:bar] = 0
        img[h - bar:] = 0
    return img


def light_leak(img, t, strength=.5, color=(1.0, .35, .12), x=.85, seed=0):
    """A warm vertical leak drifting across the frame, screened over the picture."""
    h, w = img.shape[:2]
    yy, xx = _grid(h, w)
    cx = (x + .15 * math.sin(t * 2.3 + seed)) * w
    band = np.exp(-((xx - cx) / (w * .06)) ** 2) * (.6 + .4 * np.exp(-((yy - h * .3) / (h * .7)) ** 2))
    leak = np.clip(band[..., None] * np.array(color, np.float32) * strength, 0, 1)
    return 1 - (1 - np.clip(img, 0, 1)) * (1 - leak)


def _curve(x, g):
    """The per-channel part of the grade (gain, lift, gamma, then contrast unless the look is black and white)."""
    x = np.clip(x, 0, None)
    x = x * np.array(g['gain'], np.float32) + np.array(g['lift'], np.float32) * (1 - x)
    gamma = np.array(g['gamma'], np.float32)
    if np.any(gamma != 1):
        x = np.power(np.clip(x, 0, None), 1. / gamma)
    if g.get('con') and not g.get('mono'):
        x = np.clip(x, 0, 1)
        x = x + (x * x * (3 - 2 * x) - x) * g['con']
    return x


def _tone(x, g):
    """The parts of the grade that need the brightness: black and white, split toning and saturation."""
    if g.get('mono'):
        x = luma(x)[..., None]
        if g.get('con'):
            x = np.clip(x, 0, 1)
            x = x + (x * x * (3 - 2 * x) - x) * g['con']
        x = np.repeat(x, 3, axis=2)
    if any(g['sh']) or any(g['hi']):
        lum = luma(x)[..., None]
        x = (x + np.array(g['sh'], np.float32) * (1 - smoothstep(0., .5, lum))
             + np.array(g['hi'], np.float32) * smoothstep(.45, 1., lum))
    if g.get('sat', 1.) != 1. and not g.get('mono'):
        lum = luma(x)[..., None]
        x = lum + (x - lum) * g['sat']
    return x


def grade(img, g):
    return _tone(_curve(img, g), g)


def grade_lut(g):
    """The per-channel curve as a 256 x 3 table, so an 8-bit frame is graded with one lookup per channel."""
    ramp = np.repeat((np.arange(256, dtype=np.float32) / 255.)[:, None], 3, axis=1)
    return _curve(ramp, g).astype(np.float32)


def apply_lut(frame, lut):
    out = np.empty(frame.shape, np.float32)
    for c in range(3):
        out[..., c] = lut[frame[..., c], c]
    return out


def to_float(frame):
    return frame.astype(np.float32) * (1 / 255.)


def to_bytes(img):
    return (np.clip(img, 0, 1) * 255 + .5).astype(np.uint8)


# --- Finishing every frame -----------------------------------------------------------------------------------------

class Finisher:
    """Applies one look (and optional letterbox) to 8-bit RGB frames of one size; `active` is False for no change."""

    TILES = 8

    def __init__(self, look='none', letterbox_bars=False, seed=0):
        self.look = check_look(look)
        self.g = PRESETS[self.look]
        self.bars = bool(letterbox_bars)
        self.active = self.look != 'none' or self.bars
        self.seed = seed
        self._shape = None

    def _prepare(self, h, w):
        self._shape = (h, w)
        g = self.g
        self._lut = grade_lut(g)
        self._vignette = vignette_mask(h, w, g['vignette']) if g['vignette'] else None
        self._noise = None
        if g['grain']:
            rng = np.random.default_rng(self.seed)
            tiles = []
            for _ in range(self.TILES):
                n = rng.standard_normal((h, w, 1)).astype(np.float32)
                tiles.append(box_blur(box_blur(n, 1, 0), 1, 1) * 1.8)   # grain a little bigger than one pixel
            self._noise = tiles

    def __call__(self, frame, index=0):
        if not self.active:
            return frame
        h, w = frame.shape[:2]
        if self.look == 'none':
            return letterbox(frame) if self.bars else frame
        if self._shape != (h, w):
            self._prepare(h, w)
        g = self.g
        img = _tone(apply_lut(frame, self._lut), g)
        if g['glow']:
            img = glow(img, g['glow_threshold'], max(8, round(min(h, w) / 38)), g['glow'], g['glow_tint'])
        if g['chroma']:
            img = chroma_ab(img, g['chroma'])
        if self._vignette is not None:
            img = img * self._vignette
        if self._noise is not None:
            # A tile from the bank, shifted by a different offset every frame, so the grain never repeats visibly.
            n = self._noise[index % self.TILES]
            n = np.roll(n, ((index * 7919) % h, (index * 104729) % w), axis=(0, 1))
            lum = luma(np.clip(img, 0, 1))[..., None]
            tint = (1., 1., 1.) if g['mono'] else (1.0, .92, 1.08)
            img = img + n * np.array(tint, np.float32) * g['grain'] * (.35 + .65 * (4 * lum * (1 - lum)))
        out = to_bytes(img)
        return letterbox(out) if self.bars else out


# --- Transitions ---------------------------------------------------------------------------------------------------

def _shift(img, px):
    """The picture moved sideways by `px` (right when positive), the edge column stretched into the gap."""
    w = img.shape[1]
    px = max(-w + 1, min(w - 1, px))
    if px > 0:
        return np.concatenate([np.repeat(img[:, :1], px, axis=1), img[:, :w - px]], axis=1)
    if px < 0:
        return np.concatenate([img[:, -px:], np.repeat(img[:, -1:], -px, axis=1)], axis=1)
    return img


def mix(a, b, weight, kind):
    """One frame of a transition from 8-bit frame `a` to `b`; `weight` runs from just over 0 to just under 1."""
    t = min(max(float(weight), 0.), 1.)
    if kind == 'crossfade':
        return to_bytes(to_float(a) * (1 - t) + to_float(b) * t)
    if kind == 'fade_black':
        # Down to black over the first half, up from black over the second.
        return to_bytes(to_float(a) * (1 - ease(t * 2)) if t < .5 else to_float(b) * ease(t * 2 - 1))
    if kind == 'luma':
        # The bright parts of the next shot appear first, then the rest.
        fb = to_float(b)
        lb = blur(luma(fb)[..., None], max(2, min(a.shape[:2]) // 120), 1)
        m = smoothstep(1. - t * 1.6, 1. - t * 1.6 + .35, lb)
        return to_bytes(to_float(a) * (1 - m) + fb * m)
    if kind == 'whip':
        # A fast pan: the shot streaks away to the left and the next one streaks in from the right.
        h, w = a.shape[:2]
        e = ease(t)
        src, shift = (to_float(a), -e * w * .5) if t < .5 else (to_float(b), (1 - e) * w * .5)
        strength = 1 - abs(2 * t - 1)                     # strongest blur in the middle
        img = box_blur(_shift(src, int(shift)), max(1, int(w * .12 * strength)), 1)
        if .35 < t < .65:                                 # blend the two streaks through the middle
            m = (t - .35) / .3
            other = to_float(b if t < .5 else a)
            other = box_blur(_shift(other, int((1 - e) * w * .5 if t < .5 else -e * w * .5)),
                             max(1, int(w * .12 * strength)), 1)
            img = img * (1 - m) + other * m if t < .5 else other * (1 - m) + img * m
        return to_bytes(img)
    if kind == 'zoom':
        # Punch in on the shot with a zoom blur, land on the next shot zooming back out.
        strength = 1 - abs(2 * t - 1)
        src = to_float(a) if t < .5 else to_float(b)
        img = zoom_blur(src, .25 * strength)
        img = scale_about_center(img, 1 + .3 * strength)
        if .4 < t < .6:
            m = (t - .4) / .2
            other = scale_about_center(zoom_blur(to_float(b if t < .5 else a), .25 * strength), 1 + .3 * strength)
            img = img * (1 - m) + other * m if t < .5 else other * (1 - m) + img * m
        return to_bytes(img)
    if kind == 'flash':
        # A warm light leak blooms over the cut and the picture flashes bright at the middle.
        w = 1 - abs(2 * t - 1)
        base = to_float(a if t < .5 else b)
        img = light_leak(base, t * 3, strength=1.2 * w, x=.3 + .5 * t)
        return to_bytes(img + w * w * .9)
    raise ValueError('Unknown transition %r' % kind)


# --- Exposure check ------------------------------------------------------------------------------------------------

EXPOSURE_FRAMES = 6
EXPOSURE_WIDTH = 320


def exposure_scores(img):
    """Scores for one float RGB frame: luma percentiles, clipped and near-white area, saturation, colourfulness."""
    lum = luma(img)
    p5, p50, p95 = (float(v) for v in np.percentile(lum, [5, 50, 95]))
    mx, mn = img.max(axis=2), img.min(axis=2)
    sat = np.where(mx > 1e-3, (mx - mn) / np.maximum(mx, 1e-3), 0)
    lit = lum > .08
    rg = img[..., 0] - img[..., 1]
    yb = .5 * (img[..., 0] + img[..., 1]) - img[..., 2]
    return dict(p5=p5, p50=p50, p95=p95,
                clipped=float((mx > .985).mean() * 100), white=float((lum > .92).mean() * 100),
                saturation=float(sat[lit].mean()) if lit.any() else 0.,
                colourful=float((np.sqrt(rg.std() ** 2 + yb.std() ** 2) + .3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2)) * 255))


def exposure_flags(scores, fps=24., frames=None):
    """Report Card flags from per-frame scores [(frame index, scores)]. A flag needs at least half the sampled frames
    to agree, so one flash or a dark moment does not trip it. Thresholds are looser than ESCAPEMENT's (a studio
    grade): they catch a take that is clearly blown out, murky, washed out or grey, not a deliberate style."""
    if not scores:
        return []
    rows = [s for _, s in scores]
    need = max(1, (len(rows) + 1) // 2)
    first = lambda test: next((i for i, s in scores if test(s)), scores[0][0])
    tests = [
        ('blown_out', lambda s: s['clipped'] > 3. or s['white'] > 8.,
         'Too bright: {pct:.0f}% of the picture is pure white, so detail is lost there. Ask for softer light, or grade it down.',
         lambda s: max(s['clipped'], s['white'])),
        ('murky', lambda s: s['p50'] < .035 and s['p95'] < .2,
         'Too dark: most of the picture is near black. Ask for more light on the faces, or brighten it.', None),
        ('washed_out', lambda s: s['p5'] > .2,
         'Washed out: the darkest parts are grey, not black (haze or flat light). A film look with contrast helps.', None),
        ('flat', lambda s: s['p95'] - s['p5'] < .22,
         'Flat: very little contrast between light and dark.', None),
        ('dull', lambda s: s['colourful'] < 10 and s['saturation'] < .08,
         'Dull colour: the picture is almost grey. Ask for coloured light, or use a warm or cinema look.', None),
    ]
    flags = []
    for name, test, text, value in tests:
        hits = [s for s in rows if test(s)]
        if len(hits) >= need:
            frame = first(test)
            pct = max(value(s) for s in hits) if value else 0
            flags.append(dict(check=name, frame=frame, t=round(frame / (fps or 24.), 2), text=text.format(pct=pct)))
    return flags


def exposure(video, samples=EXPOSURE_FRAMES):
    """{"flags": [...], "frames": [{frame, p5, p50, p95, clipped, white, saturation, colourful}]} for a video file,
    from `samples` frames spread over it (skipping the first and last few, whose pops are checked elsewhere)."""
    import av
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        total = stream.frames or 0
        if not total:
            total = sum(1 for _ in container.decode(stream))
            container.seek(0)
        first, last = min(3, max(0, total - 1)), max(0, total - 3)
        wanted = sorted({round(first + (last - first) * i / max(1, samples - 1)) for i in range(samples)})
        picked = []
        for index, frame in enumerate(container.decode(stream)):
            if index in wanted:
                height = max(2, round(frame.height * EXPOSURE_WIDTH / frame.width))
                picked.append((index, to_float(frame.reformat(width=EXPOSURE_WIDTH, height=height, format='rgb24').to_ndarray())))
            if index >= wanted[-1]:
                break
    scores = [(i, exposure_scores(img)) for i, img in picked]
    return dict(flags=exposure_flags(scores, fps),
                frames=[dict(frame=i, **{k: round(v, 3) for k, v in s.items()}) for i, s in scores])


# Skin shine (Jason, 7 Dec 2026: "How do we fix the shiny skin?"): an option, never a default. Every take of the night's
# look tests had oily-looking highlights on the skin whatever the look; the video model takes no negative words and
# "natural matte skin" in the prompt changed nothing. This rolls bright highlights off on skin only: skin is found by
# its colour (YCbCr), softened, and only its brightest part is pulled down toward a knee; the rest of the picture,
# whites, lamps and the dress's own gloss outside skin, stays as filmed.
SHINE_KNEE = .62      # luma above this, on skin, is rolled off
SHINE_AMOUNT = .55    # share of the luma above the knee taken away at full skin
SHINE_SOFTEN = .35    # how much of a shiny patch's colour is pulled back toward the surrounding skin


def skin_mask(img):
    """0..1 skin membership of a float RGB image, by YCbCr colour, softened."""
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    y = .299 * r + .587 * g + .114 * b
    cb = .5 + (b - y) * .564
    cr = .5 + (r - y) * .713
    # Skin: Cr about 0.52-0.68, Cb about 0.30-0.50 (all tones in daylight and warm light), with soft edges.
    m = (smoothstep(.505, .54, cr) * (1 - smoothstep(.66, .70, cr))
         * smoothstep(.28, .32, cb) * (1 - smoothstep(.49, .53, cb))
         * smoothstep(.08, .16, y))
    h, w = m.shape
    return np.clip(blur(m[..., None], max(1, round(min(h, w) / 160)), 2)[..., 0], 0, 1)


def skin_shine(frame, amount=SHINE_AMOUNT):
    """An 8-bit RGB frame with the bright shine on skin rolled off."""
    img = to_float(frame)
    mask = skin_mask(img)
    if float(mask.max()) < .05:
        return frame
    y = luma(img)
    over = np.clip(y - SHINE_KNEE, 0, None)
    weight = mask * smoothstep(SHINE_KNEE, 1., y)
    target = y - over * amount * mask
    scale = np.where(y > 1e-4, target / np.maximum(y, 1e-4), 1.)[..., None]
    out = img * scale
    # A shine is whitish: its colour is brought partly back to the skin around it.
    h, w = mask.shape
    around = blur(img * mask[..., None], max(2, round(min(h, w) / 40)), 2) / np.maximum(
        blur(mask[..., None], max(2, round(min(h, w) / 40)), 2), 1e-3)
    tint = around * (luma(out) / np.maximum(luma(around), 1e-3))[..., None]
    out = out + (tint - out) * (weight * SHINE_SOFTEN)[..., None]
    return to_bytes(np.clip(out, 0, 1))
