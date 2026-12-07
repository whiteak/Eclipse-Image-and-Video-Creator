"""Transitions between two picture parts that touch: dissolve, dip to black or white, and a soft wipe.

The part after the cut carries the field (``transition``: kind and length in frames). The transition is centred on
the cut: the first half plays over the end of the part before, the second half over the start of the part after.
A dissolve or wipe shows the other part's frames beyond its edge (its handles); where a source has none left, its
first or last frame is held. A dip needs no handles. Parts with a changed speed or direction keep a plain cut for a
dissolve or wipe. The page draws the same thing (web/editor_transition_fields.js).
"""
KINDS = ('dissolve', 'dip_black', 'dip_white', 'wipe')
MOST_FRAMES = 96
WIPE_SOFT = .08


def fields(value):
    if not isinstance(value, dict) or value.get('kind') not in KINDS:
        return {}
    frames = value.get('frames')
    if type(frames) is not int or not 2 <= frames <= MOST_FRAMES:
        return {}
    return {'kind': value['kind'], 'frames': frames}


def clip_fields(raw, kind):
    if 'transition' not in raw:
        return {}
    if kind != 'video' or not isinstance(raw['transition'], dict):
        raise ValueError('Invalid transition')
    value = fields(raw['transition'])
    return {'transition': value} if value else {}


def _speed_changed(clip):
    return clip.get('speed', 1) != 1 or clip.get('reverse', False)


def windows(clips):
    """Every transition on the picture track as dicts: cut, start, end, kind, before (part), after (part)."""
    result = []
    ordered = sorted(clips, key=lambda c: c['start'])
    for before, after in zip(ordered, ordered[1:]):
        value = fields(after.get('transition'))
        if not value or before['start'] + before['frames'] != after['start'] or not before.get('source') or not after.get('source'):
            continue
        if value['kind'] in ('dissolve', 'wipe') and (_speed_changed(before) or _speed_changed(after)):
            continue
        first = min(value['frames'] // 2, before['frames'])
        second = min(value['frames'] - value['frames'] // 2, after['frames'])
        if first + second < 2:
            continue
        cut = after['start']
        result.append(dict(cut=cut, start=cut - first, end=cut + second, kind=value['kind'], before=before, after=after))
    return result


def at(found, number):
    """(window, progress 0..1) for timeline frame `number`, or (None, 0)."""
    for window in found:
        if window['start'] <= number < window['end']:
            return window, (number - window['start'] + .5) / (window['end'] - window['start'])
    return None, 0.


def needs_other(window):
    return window['kind'] in ('dissolve', 'wipe')


def other_frame(window, number):
    """The other part and the source frame it shows at timeline frame `number` (held at its source's ends)."""
    if number < window['cut']:
        other = window['after']
        frame = other['in'] - (window['cut'] - number)
        return other, max(0, frame)
    other = window['before']
    frame = other['in'] + other['frames'] + (number - window['cut'])
    return other, min(other['length'] - 1, frame)


def dip_amount(progress):
    """How far the picture is taken to black or white at `progress` through a dip (1 at the cut)."""
    return 2 * progress if progress < .5 else 2 * (1 - progress)


def wipe_reveal(progress, width):
    """Per column, how much of the part after the cut shows (0..1) as the soft edge moves left to right."""
    import numpy as np
    edge = progress * (1 + 2 * WIPE_SOFT) - WIPE_SOFT
    x = (np.arange(width, dtype=np.float32) + .5) / width
    return np.clip((edge + WIPE_SOFT - x) / (2 * WIPE_SOFT), 0, 1)


def mix(window, progress, number, active_pixels, other_pixels=None):
    """The timeline frame: `active_pixels` is the part under the playhead, `other_pixels` the other side (if needed)."""
    import numpy as np
    kind = window['kind']
    if kind in ('dip_black', 'dip_white'):
        amount = dip_amount(progress)
        image = active_pixels.astype(np.float32) * (1 - amount) + (255 * amount if kind == 'dip_white' else 0)
        return (np.clip(image, 0, 255) + .5).astype(np.uint8)
    if other_pixels is None:
        return active_pixels
    before, after = (active_pixels, other_pixels) if number < window['cut'] else (other_pixels, active_pixels)
    if kind == 'dissolve':
        weight = np.float32(progress)
    else:
        weight = wipe_reveal(progress, active_pixels.shape[1])[None, :, None]
    image = before.astype(np.float32) * (1 - weight) + after.astype(np.float32) * weight
    return (np.clip(image, 0, 255) + .5).astype(np.uint8)
