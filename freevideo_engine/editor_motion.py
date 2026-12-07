"""A slow zoom or pan over one picture part (the "Ken Burns" move), on its placed frame.

The move is a scale `s` about the frame's middle and a shift `d` (fractions of the frame), linear over the part:
an output point p' shows the placed picture at (p' - c - d) / s + c. The page draws the same with CSS `scale` and
`translate` on the picture (web/editor_motion_fields.js). It goes on before the colour, so a vignette stays put.
"""
import math

KINDS = ('zoom_in', 'zoom_out', 'pan_left', 'pan_right', 'pan_up', 'pan_down')
AMOUNT = (.05, .5)
DEFAULT_AMOUNT = .15


def fields(value):
    if not isinstance(value, dict) or value.get('kind') not in KINDS:
        return {}
    amount = value.get('amount', DEFAULT_AMOUNT)
    if type(amount) not in (int, float) or not math.isfinite(amount):
        amount = DEFAULT_AMOUNT
    return {'kind': value['kind'], 'amount': round(min(AMOUNT[1], max(AMOUNT[0], amount)), 4)}


def clip_fields(raw, kind):
    if 'motion' not in raw:
        return {}
    if kind != 'video' or not isinstance(raw['motion'], dict):
        raise ValueError('Invalid picture motion')
    value = fields(raw['motion'])
    return {'motion': value} if value else {}


def at(motion, frames, local):
    """(scale, shift x, shift y) at frame `local` of a part `frames` long; held at the part's ends."""
    t = min(1., max(0., (local + .5) / max(1, frames)))
    a, kind = motion['amount'], motion['kind']
    if kind == 'zoom_in':
        return 1 + a * t, 0., 0.
    if kind == 'zoom_out':
        return 1 + a * (1 - t), 0., 0.
    s = 1 + a
    m = (s - 1) / 2
    travel = -m + 2 * m * t
    return {'pan_left': (s, travel, 0.), 'pan_right': (s, -travel, 0.),
            'pan_up': (s, 0., travel), 'pan_down': (s, 0., -travel)}[kind]


def apply(pixels, clip, local):
    motion = fields(clip.get('motion'))
    if not motion:
        return pixels
    import numpy as np
    from PIL import Image
    h, w = pixels.shape[:2]
    s, dx, dy = at(motion, clip['frames'], local)
    cx, cy = w / 2, h / 2
    a, e = 1 / s, 1 / s
    c = cx - (cx + dx * w) / s
    f = cy - (cy + dy * h) / s
    image = Image.fromarray(np.ascontiguousarray(pixels)).transform((w, h), Image.Transform.AFFINE, (a, 0, c, 0, e, f),
                                                                    resample=Image.Resampling.BILINEAR)
    return np.asarray(image)
