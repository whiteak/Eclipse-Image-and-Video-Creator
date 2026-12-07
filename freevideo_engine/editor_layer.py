"""The layer track (v2): a picture over the main picture, such as a logo, a picture in picture or a cutaway.

One track of its own, kept apart from the media tracks the way text is (web/editor_layer_model.js has the same
rules). A layer part plays its source from `in` for `frames`; its sound is never used. A still picture (a logo, with its
see-through parts) names its file in `picture` instead (editor_still.py). `layer` holds where it sits:
centre `x`, `y` (0..1 of the frame), `size` (its width as a share of the frame's width), `opacity`, fades in and out
(frames) and `fill`, which covers the whole frame instead (a cutaway).
"""
import math
import re

LAYER_DEFAULTS = dict(x=.5, y=.5, size=.35, opacity=1., fade_in=0, fade_out=0, fill=False)
SIZE = (.05, 1.)
FADE_MOST = 120
TRACK_ORDER = ('v1', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'v2', 't1', 's1')
_ID = re.compile(r'c[1-9]\d{0,8}')
PICTURE_ID = re.compile(r'[0-9a-f]{16}')
STILL_LENGTH = 24 * 60 * 60 * 4      # a still picture can be stretched up to four hours


def is_layer_track(track):
    return isinstance(track, dict) and track.get('kind') == 'layer'


def has_layer_data(record):
    return isinstance(record, dict) and isinstance(record.get('tracks'), list) and any(is_layer_track(t) for t in record['tracks'])


def _check(ok):
    if not ok:
        raise ValueError('Invalid layer')


def _number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def clean(raw):
    """The settings that differ from the defaults; anything unknown or out of range is refused."""
    _check(isinstance(raw, dict))
    result = {}
    for key, value in raw.items():
        _check(key in LAYER_DEFAULTS)
        if key == 'fill':
            _check(type(value) is bool)
        elif key in ('fade_in', 'fade_out'):
            _check(type(value) is int and 0 <= value <= FADE_MOST)
        elif key == 'size':
            _check(_number(value, *SIZE))
        else:
            _check(_number(value, 0, 1))
        if value != LAYER_DEFAULTS[key]:
            result[key] = value
    return result


def fields(clip):
    return {**LAYER_DEFAULTS, **clip.get('layer', {})}


def validate_layer_project(raw, validate_media):
    """The media and text tracks through their own rules, then the layer track."""
    from .comfy_editor import _source
    tracks = raw.get('tracks')
    _check(isinstance(tracks, list) and sum(map(is_layer_track, tracks)) == 1)
    result = validate_media({**raw, 'tracks': [t for t in tracks if not is_layer_track(t)]})
    ids = {c['id'] for t in result['tracks'] for c in t['clips']}
    track = next(t for t in tracks if is_layer_track(t))
    _check(track.get('id') == 'v2' and isinstance(track.get('clips'), list) and len(track['clips']) <= 500)
    _check(set(track) <= {'id', 'kind', 'clips', 'hidden'} and track.get('hidden', False) in (False, True))
    row = dict(id='v2', kind='layer', clips=[])
    if track.get('hidden'):
        row['hidden'] = True
    end = 0
    for c in track['clips']:
        _check(isinstance(c, dict))
        identity = c.get('id')
        _check(isinstance(identity, str) and _ID.fullmatch(identity) and identity not in ids and int(identity[1:]) <= raw['serial'])
        ids.add(identity)
        _check(all(type(c.get(k)) is int and low <= c[k] <= 10**7 for k, low in (('start', 0), ('frames', 1), ('in', 0), ('length', 1))))
        _check(c['start'] >= end and c['in'] + c['frames'] <= c['length'])
        end = c['start'] + c['frames']
        _check(set(c) <= {'id', 'start', 'frames', 'in', 'length', 'source', 'picture', 'layer', 'text', 'link', 'part', 'pending',
                          'reason', 'job', 'extend', 'versions'})
        # A still picture (a logo) names its file instead of a source, and can be any length.
        still = c.get('picture') is not None
        _check(not still or (isinstance(c['picture'], str) and PICTURE_ID.fullmatch(c['picture']) and c.get('source') is None
                             and c['in'] == 0 and c['length'] == STILL_LENGTH))
        _check(all(c.get(k) is None for k in ('link', 'part', 'pending', 'reason', 'job')) and c.get('extend', False) is False
               and c.get('versions', []) == [] and c.get('text', '') == '')
        clip = dict(id=identity, start=c['start'], frames=c['frames'], length=c['length'],
                    source=None if still else _source(c.get('source')),
                    link=None, text='', part=None, pending=None, reason=None, job=None, extend=False, versions=[],
                    layer=clean(c.get('layer', {})), **{'in': c['in']})
        if still:
            clip['picture'] = c['picture']
        row['clips'].append(clip)
    if row['clips']:
        result['tracks'].append(row)
    result['tracks'].sort(key=lambda t: TRACK_ORDER.index(t['id']))
    return result


def layer_clips(project):
    """The layer parts that show, in time order; a hidden layer track shows none."""
    track = next((t for t in project.get('tracks', []) if is_layer_track(t)), None)
    return [] if track is None or track.get('hidden') else track['clips']


def box(layer, source_width, source_height, width, height):
    """Where the picture lands in a width x height frame: left, top, box width, box height (pixels, unrounded)."""
    if layer['fill']:
        return 0., 0., float(width), float(height)
    w = layer['size'] * width
    h = w * source_height / max(1, source_width)
    return layer['x'] * width - w / 2, layer['y'] * height - h / 2, w, h


def strength(layer, clip, number):
    """How much of the layer shows at timeline frame `number`: its opacity times its fades."""
    local = number - clip['start']
    amount = layer['opacity']
    if layer['fade_in']:
        amount *= min(1., (local + .5) / layer['fade_in'])
    if layer['fade_out']:
        amount *= min(1., (clip['frames'] - local - .5) / layer['fade_out'])
    return max(0., min(1., amount))


def pixel_box(layer, source_width, source_height, width, height):
    left, top, w, h = box(layer, source_width, source_height, width, height)
    w, h = max(2, round(w)), max(2, round(h))
    return round(left), round(top), w, h


def composite(pixels, picture, left, top, alpha):
    """`picture` (h x w x 3, or x 4 with its own see-through parts) over `pixels` at (left, top), clipped to the
    frame, at `alpha`."""
    import numpy as np
    if alpha <= 0:
        return pixels
    height, width = pixels.shape[:2]
    h, w = picture.shape[:2]
    x0, y0, x1, y1 = max(0, left), max(0, top), min(width, left + w), min(height, top + h)
    if x0 >= x1 or y0 >= y1:
        return pixels
    out = pixels.copy()
    part = picture[y0 - top:y1 - top, x0 - left:x1 - left]
    if part.shape[2] == 4:
        cover = part[..., 3:4].astype(np.float32) * (alpha / 255)
        under = out[y0:y1, x0:x1].astype(np.float32)
        out[y0:y1, x0:x1] = np.clip(under + (part[..., :3].astype(np.float32) - under) * cover + .5, 0, 255).astype(np.uint8)
        return out
    if alpha >= 1:
        out[y0:y1, x0:x1] = part
    else:
        under = out[y0:y1, x0:x1].astype(np.float32)
        out[y0:y1, x0:x1] = np.clip(under + (part.astype(np.float32) - under) * alpha + .5, 0, 255).astype(np.uint8)
    return out
