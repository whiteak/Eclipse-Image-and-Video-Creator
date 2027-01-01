"""Face detail on a finished take (fork addition): each cast face is filmed again up close and put back.

A face that is small in the frame, or that shares the frame with someone else, loses its likeness: the video model
gives it few pixels, and in a shot of two people their LoRAs cannot be used (they blend the faces). So after the take
is made, for each cast member with a LoRA linked to their card:

- the face is followed through the take (the Report Card's face checker, four times a second);
- one steady window around it is cut out of every frame, so that the face fills it the way it does in a close-up, and
  scaled to a size the video model draws (896x512 or 512x896);
- that clip is drawn again part of the way by Eclipse's own video node with that person's LoRA alone, at 1.5 times its
  size, listening to the take's own sound, so the lips keep their words (work_upscale's route with the detail
  schedule of refine_schedule: pose, light and movement stay, the features of the face are drawn again);
- the redrawn face, and only the face, is pasted back over the take through a soft oval, first moved onto where the
  take's face is in each frame (Flow Lock, so it does not swim) and given the take's soft light and colour (Tone
  Match, so the oval has no edge).

The result is kept only for the people whose face score rose; the take's original stays beside it as
video.before-face.mp4 and Undo puts it back. Nothing here depends on who the people are.
"""
import json
import math
import re
import time
import uuid
from fractions import Fraction
from pathlib import Path

ORIGINAL = 'video.before-face.mp4'
STATE = 'video.face-detail.json'
STRENGTHS = ('detail', 'detail-strong')      # the node's Upscale size values (refine_schedule.DETAILS)
SIZES = dict(wide=(896, 512), tall=(512, 896))   # what the clip is cut at; the pass returns it 1.5 times larger
FACE_SHARE = .42      # of the window's height the face fills: a close-up, where a LoRA holds a face best
STEP = .25            # seconds between two readings of the faces
KNOWN = .3            # report_card.SAME_PERSON: under this a face is someone else
MIN_SIGHTINGS = 3
GAP = 1.              # seconds a face may be lost between two sightings and still be followed across
OVAL = 1.5            # the pasted oval's size against the face box; it is whole inside 70% of that and fades out
MIN_GAIN = .02        # a redrawn face is kept when its median score rose by this much


def _level(value):
    """A score mark set on buffalo_l, on the scale of the face model in use (report_card.level)."""
    from .report_card import level
    return level(value)


def _gap(value):
    from .report_card import gap
    return gap(value)


SEED = 4242


class FaceDetailError(ValueError):
    pass


# --- Where the face is --------------------------------------------------------------------------------------------

def sightings(samples, name, alone=False):
    """[(t, box)] of `name` through the take: each reading's best-scoring face named so, when it is known to be that
    person (KNOWN). `alone`: the take has one cast member, so a lone face on screen is theirs even when it no longer
    looks like them (the very face this pass is for)."""
    found = []
    for sample in samples:
        faces = sample.get('faces') or []
        mine = sorted((f for f in faces if f.get('name') == name), key=lambda f: -(f.get('score') or 0))
        if mine and ((mine[0].get('score') or 0) >= _level(KNOWN) or alone and len(faces) == 1):
            found.append((float(sample['t']), [float(v) for v in mine[0]['box']]))
    return found


def median_score(samples, name):
    """The median of `name`'s best score per reading (any size of face), or None when never seen."""
    values = sorted(max(f.get('score') or 0 for f in sample['faces'] if f.get('name') == name)
                    for sample in samples if any(f.get('name') == name for f in sample.get('faces') or ()))
    return round(values[len(values) // 2], 3) if values else None


def box_at(track, t):
    """The face box at time t, between the two sightings around it; None where the face is lost for longer than GAP
    or t lies more than half a GAP outside the sightings."""
    if not track:
        return None
    before = [row for row in track if row[0] <= t]
    after = [row for row in track if row[0] > t]
    if not before:
        return list(after[0][1]) if after[0][0] - t <= GAP / 2 else None
    if not after:
        return list(before[-1][1]) if t - before[-1][0] <= GAP / 2 else None
    (t0, a), (t1, b) = before[-1], after[0]
    if t1 - t0 > GAP:
        return list(a) if t - t0 <= GAP / 2 else list(b) if t1 - t <= GAP / 2 else None
    w = (t - t0) / (t1 - t0) if t1 > t0 else 0.
    return [a[i] + (b[i] - a[i]) * w for i in range(4)]


def window(track, width, height):
    """(x, y, w, h, size): one steady window for the whole take, in the shape of SIZES (wide for a wide take), big
    enough for the face to fill FACE_SHARE of its height and to hold everywhere the face goes, inside the frame.
    `size` is the SIZES entry the window is scaled to."""
    size = SIZES['wide' if width >= height else 'tall']
    shape = size[0] / size[1]
    heights = sorted(box[3] - box[1] for _, box in track)
    face = heights[len(heights) // 2]
    x0, y0 = min(box[0] for _, box in track), min(box[1] for _, box in track)
    x1, y1 = max(box[2] for _, box in track), max(box[3] for _, box in track)
    margin = face * (OVAL - 1) / 2 + face * .15     # room for the oval and a little of what is around it
    h = max(face / FACE_SHARE, y1 - y0 + 2 * margin, (x1 - x0 + 2 * margin) / shape)
    w = h * shape
    scale = min(1., width / w, height / h)
    w, h = w * scale, h * scale
    # even numbers, at least 2 px, never past the frame
    w, h = max(2, min(width, int(round(w / 2)) * 2)), max(2, min(height, int(round(h / 2)) * 2))
    x = min(max(0, int(round((x0 + x1) / 2 - w / 2))), width - w)
    y = min(max(0, int(round((y0 + y1) / 2 - h / 2))), height - h)
    return x, y, w, h, size


def oval(w, h, box):
    """A float (h, w, 1) mask for a window of w x h: 1 over the face `box` (window coordinates), fading smoothly to 0
    at OVAL times its size."""
    import numpy as np
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    rx, ry = max(1., (box[2] - box[0]) / 2 * OVAL), max(1., (box[3] - box[1]) / 2 * OVAL)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xs + .5 - cx) / rx) ** 2 + ((ys + .5 - cy) / ry) ** 2)
    a = np.clip((1 - r) / .3, 0, 1)
    return (a * a * (3 - 2 * a))[..., None]


# --- Putting the redrawn face on the take's own ------------------------------------------------------------------
# Two steps from FaceRefine Plus (AnniCodex, MIT, Dec 2026), written here from its description: Flow Lock and Tone Match.

FLOW_SIDE = 256       # the longer side the flow between the two faces is measured at (finer only adds noise)
FLOW_SMOOTH = .35     # the flow is blurred by this share of the face's height: the face is moved, its features kept
FLOW_REACH = .12      # and moved at most this share of the face's height
TONE_SMOOTH = .25     # Tone Match keeps the take's light softer than this share of the face's height


def _switch(name):
    import os
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'no', 'false')


def flow_lock(old, new, face):
    """`new` (float h x w x 3) moved onto where the take's face (`old`) is in this frame. The redrawn clip is drawn
    a little off the take, a different little each frame, which shows as a face that swims on its head; the flow from
    the take to the redrawn face, blurred to a slow, whole-face move and held to FLOW_REACH, puts it back."""
    import cv2
    import numpy as np
    h, w = old.shape[:2]
    scale = min(1., FLOW_SIDE / max(h, w))
    size = (max(8, int(round(w * scale))), max(8, int(round(h * scale))))
    grey = lambda a: cv2.cvtColor(cv2.resize(np.clip(a, 0, 255).astype(np.uint8), size, interpolation=cv2.INTER_AREA),
                                  cv2.COLOR_RGB2GRAY)
    flow = cv2.calcOpticalFlowFarneback(grey(old), grey(new), None, .5, 3, 15, 3, 5, 1.2, 0)
    sigma = max(1., face * scale * FLOW_SMOOTH)
    flow = cv2.GaussianBlur(flow, (0, 0), sigma) / scale
    reach = max(1., face * FLOW_REACH)
    length = np.sqrt((flow ** 2).sum(-1, keepdims=True))
    flow = flow * np.minimum(1., reach / np.maximum(length, 1e-6))
    flow = cv2.resize(flow, (w, h), interpolation=cv2.INTER_LINEAR)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    return cv2.remap(new, xs + flow[..., 0], ys + flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def tone_match(old, new, face):
    """`new` with the take's light and colour: in Lab, the redrawn face keeps its own fine detail (eyes, lips, skin)
    and takes the take's soft shading, so a face lit from one side stays lit from that side and the oval has no edge."""
    import cv2
    import numpy as np
    h, w = old.shape[:2]
    scale = min(1., FLOW_SIDE / max(h, w))       # the soft light is smooth: blurred small, then brought back up
    small = (max(8, int(round(w * scale))), max(8, int(round(h * scale))))
    sigma = max(1., face * scale * TONE_SMOOTH)
    lab = lambda a: cv2.cvtColor(np.clip(a, 0, 255).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    soft = lambda a: cv2.resize(cv2.GaussianBlur(cv2.resize(a, small, interpolation=cv2.INTER_AREA), (0, 0), sigma),
                                (w, h), interpolation=cv2.INTER_LINEAR)
    a, b = lab(old), lab(new)
    out = b - soft(b) + soft(a)
    return np.clip(cv2.cvtColor(out, cv2.COLOR_LAB2RGB) * 255, 0, 255)


FADE_FULL, FADE_NONE = 110, 180   # Size Fade (Pixel AI Labs, MIT): face heights in px on a 1080-line picture


def size_fade(face, picture_height):
    """How much of the redrawn face goes on in a frame where the face is `face` px tall: all of it for a small face,
    none for a big one (redrawing a face that is already well drawn can add age and wrinkles), a smooth ramp between.
    Off (always 1) unless FREEVIDEO_FACE_SIZE_FADE=1: on bigger faces the pass also mends likeness from the card."""
    import os
    if os.environ.get('FREEVIDEO_FACE_SIZE_FADE', '0').strip().lower() not in ('1', 'on', 'yes', 'true'):
        return 1.
    tall = face * 1080. / max(1., float(picture_height))
    a = min(1., max(0., (FADE_NONE - tall) / float(FADE_NONE - FADE_FULL)))
    return a * a * (3 - 2 * a)


def blend_ready(old, new, mask, face):
    """The redrawn window ready to blend over the take's: Flow Lock then Tone Match (FREEVIDEO_FACE_FLOW_LOCK=0 and
    FREEVIDEO_FACE_TONE_MATCH=0 turn them off). Without OpenCV, or with Tone Match off, one gain over the oval takes the
    face's colour and brightness instead."""
    import numpy as np
    try:
        import cv2  # noqa: F401
    except ImportError:
        cv2 = None
    face = max(2., float(face))
    if cv2 is not None and _switch('FREEVIDEO_FACE_FLOW_LOCK'):
        new = flow_lock(old, new, face)
    if cv2 is not None and _switch('FREEVIDEO_FACE_TONE_MATCH'):
        return tone_match(old, new, face)
    weight = mask.sum()
    gain = ((old * mask).sum((0, 1)) / weight + 1) / ((new * mask).sum((0, 1)) / weight + 1)
    return np.clip(new * np.clip(gain, .8, 1.25), 0, 255)


# --- What the pass is told ----------------------------------------------------------------------------------------

def speaks(prompt, name):
    """True when the take's prompt gives `name` a line (films write "Name (S1) says: <d>...</d>"), False when it gives
    lines only to others, None when it has no lines at all."""
    lines = re.findall(r'^[ \t]*([^\n<]*?)<d>', prompt or '', re.M)
    if not lines:
        return None
    return any(re.match(r'\W*%s\b' % re.escape(name), who, re.I) for who in lines)


def prompt_for(name, speaking, trigger=None):
    """What the pass is told: the person, close up, as they already are. Nothing of what is said is written, so no
    words are added to the sound (it is the take's own, used as is)."""
    text = ('A close-up of %s, the same person in the same pose, with the same expression, hair, clothes and light as '
            'in the footage. The face is sharp and detailed, with natural skin.' % name)
    if speaking is True:
        text += ' %s is the one speaking, lips moving with the voice.' % name
    elif speaking is False:
        text += ' %s listens and does not speak: the voice heard is someone else, off screen.' % name
    if trigger:
        from .lora_triggers import prepend_words
        text = prepend_words(text, trigger)
    return text


def linked(input_root, card_id, names):
    """(LoRA file name, strength, trigger words) linked to a cast card when the file is installed, else None."""
    from .lora_studio.cast_loras import read_links
    link = read_links(input_root).get(card_id)
    if not isinstance(link, dict) or not isinstance(link.get('lora'), str) or link['lora'] not in names:
        return None
    strength = link.get('strength', 1.)
    try:
        from .lora_triggers import get_trigger_words
        trigger = get_trigger_words(link['lora'])
    except Exception:   # noqa: BLE001 - the words linked with the card stand in
        trigger = None
    trigger = trigger or link.get('trigger_words') or link.get('trigger')
    return (link['lora'], float(strength) if type(strength) in (int, float) and strength else 1.,
            trigger.strip() if isinstance(trigger, str) and trigger.strip() else None)


GUIDES = ('lora', 'photos')
# On the PC (3 Dec 2026, one take, Scarlett from 0.691): LoRA detail 0.682, LoRA strong 0.659, photos detail 0.758,
# photos strong 0.769, about 3.3 minutes a face. So photos at the strong level is the default.
# lora: the person's LoRA alone draws the face. A LoRA draws its own version of a face: at the stronger level it gave
# Scarlett fuller lips, heavier make-up and another nose, and her score fell (0.69 to 0.66, 3 Dec 2026).
# photos: the person's own card photos as references on the ensemble model (no LoRA), the setup that held two faces
# at 0.85 and 0.73 in a shot of two people: the face is drawn toward the very pictures it is scored against.


def photo_prompt(text, count, name):
    """The ensemble model's subject line for one person's card photos in front of the pass's own words."""
    tags = ' and '.join('<Picture %d>' % n for n in range(1, count + 1))
    return 'subject_definitions: <Subject 1> is %s: face %s. The footage is <Subject 1>; keep their face exactly as in %s.\n\n%s' % (
        name, tags, tags, text)


def graph(text, clip, seed, lora, strength, level, photos=()):
    """The ComfyUI API prompt of one pass: Eclipse's own video node drawing `clip` (a path under the output folder)
    again with one LoRA, or with `photos` (input names of the person's card photos) on the ensemble model. The node
    sets the size and length from the clip."""
    inputs = dict(text=text, width=1344, height=768, seconds=5., seed=seed, upscale_from=clip, upscale_to=level,
                  force_regenerate=True)
    g = {'video': dict(class_type='FreeVideoGenerate', inputs=inputs)}
    if photos:
        g['media'] = dict(class_type='FreeVideoMedia', inputs=dict(assets=json.dumps(
            [dict(file=name, role='reference', enabled=True) for name in photos])))
        inputs.update(media=['media', 0], model='ensemble')
    else:
        g['lora'] = dict(class_type='FreeVideoLoRAStack',
                         inputs=dict(adapters=json.dumps([dict(name=lora, strength=strength, enabled=True)])))
        inputs['loras'] = ['lora', 0]
    return g


# --- Cutting and pasting ------------------------------------------------------------------------------------------

def cut(source, out, box, size):
    """The window `box` (x, y, w, h) of every frame of `source` at `size`, nearly lossless, with the take's own sound
    copied as is. Returns the number of frames."""
    import av
    from .comfy_metadata import _copy_stream
    x, y, w, h = box
    count = 0
    with av.open(str(source)) as reader, av.open(str(out), 'w', format='mp4') as writer:
        stream = reader.streams.video[0]
        rate = stream.average_rate or 24
        picture = writer.add_stream('libx264', rate=rate)
        picture.width, picture.height, picture.pix_fmt = size[0], size[1], 'yuv420p'
        picture.options = {'crf': '8', 'preset': 'fast'}
        sound_in = next(iter(reader.streams.audio), None)
        if sound_in is None:
            raise FaceDetailError('The take has no sound, which the pass needs to keep the lips in time.')
        sound_out = _copy_stream(writer, sound_in)
        for frame in reader.decode(stream):
            array = frame.to_ndarray(format='rgb24')[y:y + h, x:x + w]
            import numpy as np
            image = av.VideoFrame.from_ndarray(np.ascontiguousarray(array), format='rgb24').reformat(
                width=size[0], height=size[1], format='yuv420p', interpolation='LANCZOS')
            image.pts, image.time_base = count, Fraction(1) / Fraction(rate)
            count += 1
            for packet in picture.encode(image):
                writer.mux(packet)
        for packet in picture.encode(None):
            writer.mux(packet)
        reader.seek(0)
        for packet in reader.demux(sound_in):
            if packet.dts is None:
                continue
            packet.stream = sound_out
            writer.mux(packet)
    if not count:
        raise FaceDetailError('The take has no picture to read.')
    return count


def paste(source, out, people):
    """`source` with each person's redrawn face over their own. `people`: [dict(video=the redrawn clip, box=the window
    (x, y, w, h), track=sightings)]. The take's sound and saved tags are copied as is. Where a face is lost, or the
    redrawn clip has ended, the take's own picture stays."""
    import av
    import contextlib
    import numpy as np
    from .comfy_metadata import _copy_stream
    out = Path(out)
    temporary = out.with_name('.face-%s.mp4' % uuid.uuid4().hex)
    try:
        with contextlib.ExitStack() as stack:
            reader = stack.enter_context(av.open(str(source)))
            writer = stack.enter_context(av.open(str(temporary), 'w', format='mp4',
                                                 options={'movflags': 'use_metadata_tags+faststart'}))
            for key, value in reader.metadata.items():   # the take's graph rides along, so Another take still works
                writer.metadata[key] = value
            stream = reader.streams.video[0]
            rate = stream.average_rate or 24
            width, height = stream.codec_context.width, stream.codec_context.height
            picture = writer.add_stream('libx264', rate=rate)
            picture.width, picture.height, picture.pix_fmt = width, height, 'yuv420p'
            picture.options = {'crf': '14', 'preset': 'medium'}
            sound_in = next(iter(reader.streams.audio), None)
            sound_out = _copy_stream(writer, sound_in) if sound_in is not None else None
            redrawn = []
            for person in people:
                x, y, w, h = person['box']
                clip = stack.enter_context(av.open(str(person['video'])))
                # Each person's own size, bound now: read when the frames are, every clip came out at the last
                # person's window size and the first paste of two people stopped on it (3 Dec 2026).
                redrawn.append((lambda clip=clip, w=w, h=h: (
                    f.to_ndarray(width=w, height=h, format='rgb24', interpolation='LANCZOS')
                    for f in clip.decode(clip.streams.video[0])))())
            for index, frame in enumerate(reader.decode(stream)):
                array = frame.to_ndarray(format='rgb24')
                t = index / float(rate)
                for person, frames in zip(people, redrawn):
                    new = next(frames, None)
                    face = box_at(person['track'], t)
                    if new is None or face is None:
                        continue
                    x, y, w, h = person['box']
                    mask = oval(w, h, [face[0] - x, face[1] - y, face[2] - x, face[3] - y]) * size_fade(face[3] - face[1], height)
                    if not mask.any():
                        continue
                    old = array[y:y + h, x:x + w].astype(np.float32)
                    new = blend_ready(old, new.astype(np.float32), mask, face[3] - face[1])
                    array[y:y + h, x:x + w] = np.clip(old * (1 - mask) + new * mask + .5, 0, 255).astype(np.uint8)
                image = av.VideoFrame.from_ndarray(np.ascontiguousarray(array), format='rgb24').reformat(format='yuv420p')
                image.pts, image.time_base = index, Fraction(1) / Fraction(rate)
                for packet in picture.encode(image):
                    writer.mux(packet)
            for packet in picture.encode(None):
                writer.mux(packet)
            if sound_out is not None:
                reader.seek(0)
                for packet in reader.demux(sound_in):
                    if packet.dts is None:
                        continue
                    packet.stream = sound_out
                    writer.mux(packet)
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
    return out


# --- The pass -----------------------------------------------------------------------------------------------------

def _call(url, method, path, body=None, timeout=60):
    import urllib.request
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url + path, method=method, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b'{}')


def made_from(output_root, clip, since):
    """The work Eclipse's video node saved for `clip` (its comfy-request.json names the clip it drew again)."""
    wanted = str(Path(clip).resolve())
    for path in sorted((Path(output_root) / 'FreeVideo').glob('*/*/comfy-request.json'), key=lambda p: -p.stat().st_mtime):
        if path.stat().st_mtime < since - 5:
            break
        try:
            state = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if state.get('upscaled_work') and str(Path(state['upscaled_work']).resolve()) == wanted:
            video = path.parent / 'video.mp4'
            return video if video.is_file() else None
    return None


def stopped(status):
    """Why ComfyUI stopped a prompt, from its history status: the error's own words, not the whole record."""
    for message in reversed(status.get('messages') or []):
        if isinstance(message, (list, tuple)) and len(message) > 1 and isinstance(message[1], dict) and message[1].get('exception_message'):
            detail = message[1]
            return ('%s: %s' % (detail.get('exception_type') or 'error', str(detail['exception_message']).strip()))[-1500:]
    return str(status.get('status_str') or 'stopped')


def redraw(url, output_root, clip, text, lora, strength, level, seed=SEED, wait=3600, poll=3., photos=()):
    """Queues one pass on this ComfyUI and waits for it. Returns the redrawn clip's path."""
    output_root = Path(output_root).resolve()
    since = time.time()
    g = graph(text, Path(clip).resolve().relative_to(output_root).as_posix(), seed, lora, strength, level, photos)
    prompt = _call(url, 'POST', '/prompt', dict(prompt=g)).get('prompt_id')
    if not prompt:
        raise FaceDetailError('ComfyUI did not take the face pass')
    deadline = time.monotonic() + wait
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError('The face pass took longer than %d minutes' % (wait // 60))
        time.sleep(poll)
        history = _call(url, 'GET', '/history/' + prompt).get(prompt)
        if not history:
            continue
        status = history.get('status') or {}
        if status.get('status_str') and status['status_str'] != 'success':
            raise FaceDetailError('The face pass stopped in ComfyUI: %s' % stopped(status))
        if status.get('completed') or history.get('outputs'):
            video = made_from(output_root, clip, since)
            if video is None:
                raise FaceDetailError('The face pass finished without a video')
            return video


def timing(video):
    """Where a pass spent its time, from the engine's own record beside the redrawn clip (seconds); {} when unread."""
    try:
        engine = json.loads(Path(video).with_suffix('.engine.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    found = {}
    for key in ('first_pass_load_seconds', 'sample_seconds', 'decode_seconds', 'load_seconds', 'total_seconds'):
        if isinstance(engine.get(key), (int, float)):
            found[key] = round(engine[key], 1)
    if isinstance(engine.get('step_seconds'), list):
        found['step_seconds'] = [round(v, 1) for v in engine['step_seconds'] if isinstance(v, (int, float))]
    return found


def _forget(output_root, video):
    """A redrawn clip is a work of its own in Creations until it is pasted in: it is removed from there after."""
    try:
        from .comfy_library import delete_video
        folder = Path(video).parent
        delete_video(output_root, '%s/%s' % (folder.parent.name, folder.name))
    except Exception:   # noqa: BLE001 - a clip left in Creations is clutter, not a failure
        pass


def apply(url, output_root, input_root, identity, lora_names, update=lambda **values: None, level='detail-strong',
          only=None, keep_all=False, guide='photos'):
    """Runs the face pass on one saved take and, for the people whose face score rose, puts the result in its place.
    `only`: card names to do (default: every cast member with a linked LoRA). `keep_all`: keep every redrawn face
    whatever its score did (to look at a pass that the score does not favour). Returns the take's new Report Card,
    with what was done under 'face_detail'."""
    from .effects import previous_cards
    from .report_card import take_folder, build, cast_cards, run_faces, FILE
    if level not in STRENGTHS:
        raise FaceDetailError('The strength is detail or detail-strong')
    if guide not in GUIDES:
        raise FaceDetailError('The guide is lora or photos')
    output_root = Path(output_root).resolve()
    folder = take_folder(output_root, identity)
    original = folder / ORIGINAL
    source = original if original.is_file() else folder / 'video.mp4'
    if not source.is_file():
        raise FaceDetailError('The take has no video')
    cards = cast_cards(output_root, input_root, folder, previous_cards(output_root, folder))
    cast = []
    for card in cards:
        link = linked(input_root, card['id'], lora_names) if guide == 'lora' else (None, 1., None)
        if card['pictures'] and link and (not only or card['name'] in only):
            cast.append(dict(card, lora=link[0], strength=link[1], trigger=link[2]))
    if not cast:
        raise FaceDetailError('No cast member of this take has a LoRA linked to their card, which the face pass draws with.'
                              if guide == 'lora' else 'No cast member of this take has face pictures on their card.')
    if guide == 'photos':
        # The ensemble package keeps no projections: its tables for the face pass's schedules are made here, from the
        # two H3 files in ComfyUI's models, so the engine never sets off to fetch projections by itself.
        update(phase='preparing the ensemble model')
        from .ensemble import build_package
        build_package()
    update(phase='finding faces', people=[c['name'] for c in cast])
    seen = run_faces(source, cards, step=STEP)
    width, height = seen.get('width') or 0, seen.get('height') or 0
    try:
        prompt = (folder / 'prompt.txt').read_text(encoding='utf-8')
    except OSError:
        prompt = ''
    staging = output_root / 'eclipse-face-detail'
    staging.mkdir(parents=True, exist_ok=True)
    run = uuid.uuid4().hex[:10]
    done, staged, made = [], [], []
    candidate = folder / 'video.face.mp4'
    try:
        for number, person in enumerate(cast):
            name = person['name']
            track = sightings(seen['samples'], name, alone=len(cards) == 1)
            row = dict(name=name, before=median_score(seen['samples'], name))
            done.append(row)
            if len(track) < MIN_SIGHTINGS:
                row.update(kept=False, why='face not found often enough to follow')
                continue
            x, y, w, h, size = window(track, width, height)
            # The redrawn clip is kept beside the take, named by who, how strongly and which window: a pass that is
            # run again (after a failed paste, or to look at it once more) does not film the face a second time.
            video = folder / ('video.face-%s%s-%s-%d-%d-%d-%d.mp4' % (level, '-photos' if guide == 'photos' else '',
                                                                     person['id'], x, y, w, h))
            if not video.is_file():
                clip = staging / ('%s-%d.mp4' % (run, number))
                update(phase='rendering', person=name, done=number, of=len(cast))
                cut(source, clip, (x, y, w, h), size)
                staged.append(clip)
                started = time.monotonic()
                text = prompt_for(name, speaks(prompt, name), person['trigger'])
                photos = ()
                if guide == 'photos':
                    root = Path(input_root).resolve()
                    photos = [Path(p).resolve().relative_to(root).as_posix() for p in person['pictures']][:4]
                    text = photo_prompt(text, len(photos), name)
                work = redraw(url, output_root, clip, text, person['lora'], person['strength'], level,
                              seed=SEED + number, **({'photos': photos} if photos else {}))
                row['minutes'] = round((time.monotonic() - started) / 60, 1)
                row['timing'] = timing(work)
                import shutil
                shutil.copyfile(work, video)
                made.append(work)
            row.update(box=[x, y, w, h], zoom=round(size[1] * 1.5 / h, 2), _paste=dict(video=video, box=(x, y, w, h), track=track))
        pasted = [row for row in done if '_paste' in row]
        if pasted:
            update(phase='pasting')
            paste(source, candidate, [row['_paste'] for row in pasted])
            update(phase='checking')
            after = run_faces(candidate, cards, step=STEP)
            for row in pasted:
                row['after'] = median_score(after['samples'], row['name'])
                row['kept'] = bool(keep_all or row['after'] is not None and (row['before'] is None
                                                                               or row['after'] >= row['before'] + _gap(MIN_GAIN)))
                if not row['kept']:
                    row['why'] = 'the face score did not rise'
            kept = [row for row in pasted if row['kept']]
            if kept and len(kept) < len(pasted):
                paste(source, candidate, [row['_paste'] for row in kept])
            if kept:
                if not original.is_file():
                    (folder / 'video.mp4').replace(original)
                candidate.replace(folder / 'video.mp4')
        summary = dict(level=level, guide=guide, at=time.time(), people=[{k: v for k, v in row.items() if k != '_paste'} for row in done])
        (folder / STATE).write_text(json.dumps(summary, indent=1), encoding='utf-8')
    finally:
        candidate.unlink(missing_ok=True)
        for path in staged:
            Path(path).unlink(missing_ok=True)
        for video in made:
            _forget(output_root, video)
    report = build(output_root, input_root, identity, [c['id'] for c in cards])
    report['face_detail'] = summary
    (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def undo(output_root, input_root, identity):
    """Puts the take's own picture back; returns its Report Card."""
    from .effects import previous_cards
    from .report_card import take_folder, build
    folder = take_folder(output_root, identity)
    original = folder / ORIGINAL
    if not original.is_file():
        raise FaceDetailError('This take has no face pass to undo')
    cards = previous_cards(output_root, folder)
    original.replace(folder / 'video.mp4')
    (folder / STATE).unlink(missing_ok=True)
    return build(output_root, input_root, identity, cards)


def applied(output_root, identity):
    from .report_card import take_folder
    try:
        return json.loads((take_folder(output_root, identity) / STATE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def film_switch():
    """Whether a film redraws the faces of its takes that fall under the bar (on unless FREEVIDEO_FILM_FACE_PASS=0).
    Jason judged a photo-guided pass fine by eye on 3 Dec 2026 (a face 0.69 rose to 0.77 with no seam)."""
    import os
    return os.environ.get('FREEVIDEO_FILM_FACE_PASS', '1').strip().lower() not in ('0', 'off', 'no', 'false')


# How far under its bar a face may be for a film to redraw it. In the first film (3 Dec 2026) the pass lifted faces by
# 0.06 to 0.14: faces 0.03 to 0.04 under passed, while a waiter shot whose guests look up at him (0.10 to 0.25 under)
# never passed after six takes and 75 minutes of passes. Those are left to the judge, which reshoots.
FILM_REACH = .08


def short_faces(report, reach=None):
    """Names of the faces a take's Report Card failed that were seen well enough to redraw (and, with `reach`, are at
    most that far under their bar)."""
    return [f['name'] for f in (report or {}).get('faces') or ()
            if f.get('passed') is False and f.get('median') is not None
            and (reach is None or f.get('bar') is None or f['bar'] - f['median'] <= reach)]


def film_pass(url, output_root, input_root, identity, lora_names):
    """A film take whose faces fall under the bar gets the face pass (card photos, strong) for those people only,
    once: a take that already had one is left as it is. Returns a note for the take's check, or None when nothing ran."""
    from .report_card import take_folder, FILE
    folder = take_folder(Path(output_root).resolve(), identity)
    if (folder / STATE).is_file():
        return None
    try:
        report = json.loads((folder / FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    names = short_faces(report, _gap(FILM_REACH))
    if not names:
        return None
    report = apply(url, output_root, input_root, identity, lora_names, only=names)
    people = (report.get('face_detail') or {}).get('people') or []
    kept = ['%s %.2f to %.2f' % (p['name'], p['before'], p['after']) for p in people
            if p.get('kept') and p.get('before') is not None and p.get('after') is not None]
    if kept:
        return 'Faces redrawn from the card photos: ' + ', '.join(kept)
    return 'Face pass tried on %s; the score did not rise, so the take is as filmed' % ', '.join(names)


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    from .effects import _start, run_state
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_face_detail', False):
        return
    server._freevideo_face_detail = True

    def allowed(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/face-detail')
    async def face_detail_state(request):
        """?run= reads a running pass; ?take= says what the last pass on a take did."""
        run = request.query.get('run')
        if run:
            state = run_state(run)
            if state is None:
                return web.json_response(dict(error='Unknown run'), status=404)
            return web.json_response(state, headers={'Cache-Control': 'no-store'})
        try:
            body = dict(applied=applied(folder_paths.get_output_directory(), request.query.get('take')))
        except (ValueError, TypeError):
            body = dict(applied=None)
        return web.json_response(body, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/face-detail')
    async def face_detail_apply(request):
        allowed(request)
        try:
            body = await request.json()
            identity, level, only = body.get('id'), body.get('level', 'detail-strong'), body.get('only')
            guide = body.get('guide', 'photos')
            if not isinstance(identity, str) or level not in STRENGTHS or guide not in GUIDES:
                raise ValueError('Give a take id; level is detail or detail-strong; guide is lora or photos')
            if only is not None and not (isinstance(only, list) and all(isinstance(n, str) for n in only)):
                raise ValueError('only is a list of cast names')
            from .report_card import take_folder
            take_folder(folder_paths.get_output_directory(), identity)
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        url = 'http://127.0.0.1:%d' % server.port
        names = set(folder_paths.get_filename_list('loras'))

        def work(set_):
            report = apply(url, folder_paths.get_output_directory(), folder_paths.get_input_directory(), identity,
                           names, set_, level=level, only=only, keep_all=body.get('keep_all') is True,
                           guide=guide)
            return dict(phase='complete', report=report)
        state = _start('face-detail', identity, dict(text='Face detail: %s' % identity, run=work))
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/face-detail/undo')
    async def face_detail_undo(request):
        allowed(request)
        try:
            body = await request.json()
            report = await asyncio.to_thread(undo, folder_paths.get_output_directory(),
                                             folder_paths.get_input_directory(), body.get('id'))
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})
