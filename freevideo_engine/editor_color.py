"""Colour and picture fades of one editor part: sparse record fields and the export's pixel work.

The page draws the same thing with an SVG filter and two overlays (web/editor_color_fields.js); both follow the
order below, so what is seen while editing is what is exported:

0. blur, then sharpen (an unsharp mask), sized by the frame's width; then an imported LUT (editor_lut.py)
1. one straight line per channel: white balance, exposure, highlights, shadows (lift), contrast; kept within 0..1
2. midtones as a power curve; kept within 0..1
3. saturation with Rec. 709 weights; kept within 0..1
4. vignette: the frame darkened towards its corners
5. the fade to black or white at the part's start or end

Nothing here is applied unless the part carries the field: no part ever gets a look of its own by default.
"""
import math

COLOR_DEFAULTS = dict(exposure=0, contrast=0, midtones=0, shadows=0, highlights=0, saturation=1,
                      temperature=0, tint=0, vignette=0, blur=0, sharpen=0)
COLOR_RANGES = dict(exposure=(-2, 2), contrast=(-1, 1), midtones=(-1, 1), shadows=(-1, 1), highlights=(-1, 1),
                    saturation=(0, 2), temperature=(-1, 1), tint=(-1, 1), vignette=(0, 1),
                    blur=(0, 1), sharpen=(0, 1))
FADE_FRAMES = 240
FADE_TO = ('black', 'white')
LUMA = (.2126, .7152, .0722)


def _number(value, default, low, high):
    if type(value) not in (int, float) or not math.isfinite(value):
        return default
    return min(high, max(low, value))


def color_fields(value):
    """The part's colour without its defaults ({} for an untouched part); bad values fall back, big ones clamp."""
    value = value if isinstance(value, dict) else {}
    result = {}
    for key, default in COLOR_DEFAULTS.items():
        item = _number(value.get(key), default, *COLOR_RANGES[key])
        if item != default:
            result[key] = round(item, 4)
    from .editor_lut import lut_fields
    result.update(lut_fields(value))
    return result


def fade_fields(value):
    value = value if isinstance(value, dict) else {}
    result = {}
    for key in ('in', 'out'):
        item = value.get(key)
        if type(item) is int and 0 < item <= FADE_FRAMES:
            result[key] = item
    if result and value.get('to') == 'white':
        result['to'] = 'white'
    return result


def clip_fields(raw, kind):
    """Validated colour/fade fields of a record's clip; picture parts only."""
    result = {}
    for name, read in (('color', color_fields), ('picture_fade', fade_fields)):
        if name not in raw:
            continue
        if kind != 'video' or not isinstance(raw[name], dict):
            raise ValueError('Invalid picture ' + name)
        fields = read(raw[name])
        if fields:
            result[name] = fields
    return result


def balance(color):
    """Per-channel white balance gains from temperature (warm +) and tint (magenta +)."""
    t, m = color.get('temperature', 0), color.get('tint', 0)
    return (1 + .12 * t + .06 * m, 1 - .1 * m, 1 - .12 * t + .06 * m)


def lines(color):
    """Step 1 as (slopes, intercepts), one per channel."""
    g = 2 ** color.get('exposure', 0) * (1 + .5 * color.get('highlights', 0))
    s = .25 * color.get('shadows', 0)
    c = 2 ** color.get('contrast', 0)
    slopes = tuple(g * b * (1 - s) * c for b in balance(color))
    intercept = (s - .5) * c + .5
    return slopes, (intercept,) * 3


def exponent(color):
    return 2 ** -color.get('midtones', 0)


def saturation_matrix(color):
    s = color.get('saturation', 1)
    return tuple(tuple(LUMA[j] * (1 - s) + (s if i == j else 0) for j in range(3)) for i in range(3))


def smoothstep(a, b, x):
    t = min(1., max(0., (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


VIGNETTE_START, VIGNETTE_DEPTH = .4, .75


def vignette_shade(strength, distance):
    """How much of the picture is taken away at a distance of 0 (centre) to 1 (corner)."""
    return VIGNETTE_DEPTH * strength * smoothstep(VIGNETTE_START, 1., distance)


def fade_amount(fade, frames, local):
    """0 (no fade) to 1 (all black or white) at frame `local` (0-based) of a part `frames` long."""
    amount = 0.
    if fade.get('in') and local < fade['in']:
        amount = max(amount, 1 - (local + 1) / (fade['in'] + 1))
    if fade.get('out') and local >= frames - fade['out']:
        amount = max(amount, 1 - (frames - local) / (fade['out'] + 1))
    return amount


BLUR_SIZE, SHARPEN_SIZE, SHARPEN_AMOUNT = .01, .0015, 1.5


def blur_sigma(color, width):
    """The blur's standard deviation in pixels of a frame `width` wide."""
    return color.get('blur', 0) * BLUR_SIZE * width


def sharpen_sigma(width):
    return max(.5, SHARPEN_SIZE * width)


def _gaussian(pixels, sigma):
    import numpy as np
    from PIL import Image, ImageFilter
    return np.asarray(Image.fromarray(np.ascontiguousarray(pixels)).filter(ImageFilter.GaussianBlur(sigma)))


def _small_gaussian(image, sigma):
    """An exact Gaussian with edges extended (Pillow's box steps are rough below a few pixels)."""
    import numpy as np
    radius = max(1, math.ceil(3 * sigma))
    taps = np.exp(-.5 * (np.arange(-radius, radius + 1) / sigma) ** 2).astype(np.float32)
    taps /= taps.sum()
    for axis in (0, 1):
        padded = np.pad(image, [(radius, radius) if a == axis else (0, 0) for a in range(3)], mode='edge')
        size = image.shape[axis]
        image = sum(t * padded.take(range(k, k + size), axis=axis) for k, t in enumerate(taps))
    return image


def _detail(pixels, color):
    """Step 0 on 8-bit pixels: the blur, then the unsharp mask."""
    import numpy as np
    width = pixels.shape[1]
    if color.get('blur'):
        pixels = _gaussian(pixels, blur_sigma(color, width))
    if color.get('sharpen'):
        soft = _small_gaussian(pixels.astype(np.float32), sharpen_sigma(width))
        a = color['sharpen'] * SHARPEN_AMOUNT
        pixels = (np.clip(pixels.astype(np.float32) * (1 + a) - soft * a, 0, 255) + .5).astype(np.uint8)
    return pixels


def active(clip):
    return bool(clip.get('color') or clip.get('picture_fade'))


_MASKS = {}


def _mask(strength, height, width):
    import numpy as np
    key = (strength, height, width)
    if key not in _MASKS:
        if len(_MASKS) > 8:
            _MASKS.clear()
        y = (np.arange(height, dtype=np.float32) + .5) / height * 2 - 1
        x = (np.arange(width, dtype=np.float32) + .5) / width * 2 - 1
        d = np.sqrt(x[None, :] ** 2 + y[:, None] ** 2) / math.sqrt(2)
        t = np.clip((d - VIGNETTE_START) / (1 - VIGNETTE_START), 0, 1)
        _MASKS[key] = (1 - VIGNETTE_DEPTH * strength * t * t * (3 - 2 * t))[..., None].astype(np.float32)
    return _MASKS[key]


def _table(color):
    import numpy as np
    ramp = np.arange(256, dtype=np.float32) / 255.
    slopes, intercepts = lines(color)
    p = exponent(color)
    return np.stack([np.clip(np.clip(ramp * slopes[c] + intercepts[c], 0, 1) ** p, 0, 1) for c in range(3)], axis=1)


def apply(pixels, clip, local):
    """Colour and fade of `clip` on its placed H x W x 3 uint8 frame `local` (0-based in the part); a new array.

    A part with neither field gets its own pixels back unchanged.
    """
    import numpy as np
    color = clip.get('color') or {}
    fade = clip.get('picture_fade') or {}
    amount = fade_amount(fade, clip['frames'], local) if fade else 0.
    if not color and not amount:
        return pixels
    image = pixels.astype(np.float32) * (1 / 255.)
    if color.get('blur') or color.get('sharpen'):
        pixels = _detail(pixels, color)
    if color.get('lut'):
        # An imported LUT comes first; the sliders work on what it gives. A LUT whose file is gone is left out.
        from .editor_lut import load, apply as apply_lut
        lut = load(color['lut'])
        if lut is not None:
            pixels = apply_lut(pixels, lut, color.get('lut_amount', 1))
    if color:
        table = _table(color)
        image = np.stack([table[pixels[..., c], c] for c in range(3)], axis=2)
        if color.get('saturation', 1) != 1:
            image = np.clip(image @ np.array(saturation_matrix(color), np.float32).T, 0, 1)
        if color.get('vignette'):
            image = image * _mask(color['vignette'], *pixels.shape[:2])
    if amount:
        image = image * (1 - amount) + (amount if fade.get('to') == 'white' else 0)
    return (np.clip(image, 0, 1) * 255 + .5).astype(np.uint8)
