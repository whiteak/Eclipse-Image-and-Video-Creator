"""Inspect, sample and assemble media for agents. Clips are streamed, never held whole in RAM."""
from contextlib import contextmanager
from fractions import Fraction
import math
from pathlib import Path
import uuid

from .. import video_threads
from ..comfy_assets import media_kind_of

FPS = 24
MAX_SAMPLES = 64
MAX_CLIPS = 100
# As the sharing export: browsers play it, and quality survives one more encode.
VIDEO_OPTIONS = {'crf': '18', 'preset': 'fast'}
# A step in between (a take trimmed before it is joined): saved finer, since the join, the brand finish and the export
# each encode it again and every pass at the sharing quality takes a little more detail and grain away.
MASTER_OPTIONS = {'crf': '14', 'preset': 'medium'}
AUDIO_BIT_RATE = 192_000   # stereo AAC; 128k dulled voices over music after a second encode
AUDIO_CHUNK = 1024
EPSILON = Fraction(1, 10_000)  # Seconds given as floats may land a hair before a frame time.
SHARP_SIDE = 384  # Sharpness is measured on a copy this size: fast, and blind to pixel-level noise.


def inspect(path):
    path = _file(path)
    kind = media_kind_of(path)
    info = dict(path=str(path), name=path.name, kind=kind, bytes=path.stat().st_size)
    if kind == 'image':
        from PIL import Image
        try:
            with Image.open(path) as image:
                width, height = image.size
                orientation = image.getexif().get(0x0112, 1)
                info.update(format=image.format, mode=image.mode)
        except Exception as error:
            raise ValueError('Cannot read image %s: %s' % (path.name, error)) from None
        if orientation in (5, 6, 7, 8):
            width, height = height, width
        return dict(info, width=width, height=height)
    with _reading(path) as container:
        video, audio = _video_stream(container), next(iter(container.streams.audio), None)
        if kind == 'video' and video is None:
            raise ValueError('%s has no video stream' % path.name)
        if kind == 'audio' and audio is None:
            raise ValueError('%s has no audio stream' % path.name)
        seconds = _stream_seconds(video if kind == 'video' else audio, container)
        if kind == 'video':
            context = video.codec_context
            rate = video.average_rate or video.guessed_rate
            fps = float(rate) if rate else None
            rotation = 0
            for frame in container.decode(video):
                rotation = _rotation(frame)
                break
            width, height = (context.height, context.width) if rotation % 180 else (context.width, context.height)
            frames, exact = video.frames, video.frames > 0
            if not exact:
                frames = round(seconds * fps) if seconds and fps else None
            info.update(width=width, height=height, rotation=rotation, fps=fps, frames=frames, frames_exact=exact,
                        codec=context.name, pix_fmt=context.pix_fmt)
        info.update(seconds=seconds, has_audio=audio is not None)
        if audio is not None:
            context = audio.codec_context
            info['audio'] = dict(codec=context.name, sample_rate=context.sample_rate, channels=context.channels,
                                 seconds=_stream_seconds(audio, container))
    return info


MAX_UPLOAD_PIXELS = 50 * 1024 * 1024
MAX_UPLOAD_SECONDS = 3600
MAX_UPLOAD_FRAMES = 216000
IMAGE_SUFFIX = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp', 'BMP': '.bmp', 'TIFF': '.tiff'}


def validate_upload(path):
    """Decode before publication, with bounded dimensions, duration and work."""
    info = inspect(path)
    if info['kind'] == 'image':
        from PIL import Image
        with Image.open(path) as image:
            if image.width * image.height > MAX_UPLOAD_PIXELS or image.width > 16384 or image.height > 16384:
                raise ValueError('Image exceeds upload pixel limit')
            suffix = IMAGE_SUFFIX.get(image.format)
            if suffix is None:
                raise ValueError('Unsupported decoded image format')
            if getattr(image, 'n_frames', 1) > MAX_SAMPLES:
                raise ValueError('Too many image frames')
            for i in range(getattr(image, 'n_frames', 1)):
                image.seek(i)
                image.load()
        return info, suffix
    if info.get('seconds') is None or not 0 < info['seconds'] <= MAX_UPLOAD_SECONDS:
        raise ValueError('Media duration exceeds upload limit')
    if info.get('width', 1) * info.get('height', 1) > MAX_UPLOAD_PIXELS:
        raise ValueError('Video dimensions exceed upload limit')
    count = video_frames = 0
    audio_seconds = 0.
    with _reading(path) as container:
        formats = set(container.format.name.split(','))
        suffix = (('.m4a' if info['kind'] == 'audio' else '.mp4') if formats & {'mov', 'mp4'} else '.webm' if 'webm' in formats else
                  '.mkv' if 'matroska' in formats else '.wav' if 'wav' in formats else
                  '.mp3' if 'mp3' in formats else '.flac' if 'flac' in formats else
                  '.ogg' if 'ogg' in formats else '.aac' if 'aac' in formats else None)
        if suffix is None:
            raise ValueError('Unsupported decoded container format')
        for frame in container.decode():
            count += 1
            if hasattr(frame, 'width'):
                video_frames += 1
            elif getattr(frame, 'sample_rate', 0):
                audio_seconds += frame.samples / frame.sample_rate
            if count > MAX_UPLOAD_FRAMES or getattr(frame, 'width', 1) * getattr(frame, 'height', 1) > MAX_UPLOAD_PIXELS:
                raise ValueError('Media exceeds decoded resource limit')
    if count == 0:
        raise ValueError('Empty media')
    if info.get('frames_exact') and video_frames < info['frames']:
        raise ValueError('Incomplete video frames')
    if info['kind'] == 'audio' and audio_seconds + .1 < info['seconds']:
        raise ValueError('Incomplete audio samples')
    return info, suffix


def extract_frame(path, out, at='last'):
    """Save one frame as PNG: 'first', 'last' (decoded, not taken from metadata) or the frame at/before `at` s."""
    path = _file(path, 'video')
    if at not in ('first', 'last'):
        at = _seconds(at, 'at')
    with _reading(path) as container:
        stream = _decodable(container, path)
        origin, rate = _origin(stream), _rate(stream)
        if at == 'first':
            chosen = next(_timed(container, stream, origin), None)
        elif at == 'last':
            chosen = _last(container, stream, origin)
        else:
            chosen = _at(container, stream, origin, at, path)
        if chosen is None:
            raise ValueError('%s contains no frames' % path.name)
        time, frame = chosen
        image = _upright(frame.to_image(), _rotation(frame))
    _save(image, out, 'PNG')
    return dict(path=str(out), width=image.width, height=image.height, seconds=float(time),
                frame_index=round(time * rate))


def sample_frames(path, out_dir, count=6, max_side=768):
    """Evenly spaced frames including the first and last, downscaled for a vision model."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    max_side = _integer(max_side, 'max_side', 64, 4096)
    result = []
    for number, (index, time, image) in enumerate(_picked(path, count), 1):
        image.thumbnail((max_side, max_side))
        target = out_dir / ('frame-%02d.jpg' % number)
        _save(image.convert('RGB'), target, 'JPEG', quality=92)
        result.append(dict(path=str(target), seconds=float(time), frame_index=index,
                           width=image.width, height=image.height))
    return result


def contact_sheet(path, out, count=8, columns=4, width=1536):
    """A JPEG grid of evenly spaced frames, each labelled with its MM:SS.mmm time."""
    from PIL import Image, ImageDraw, ImageFont
    columns = _integer(columns, 'columns', 1, 16)
    width = _integer(width, 'width', 256, 4096)
    picked = list(_picked(path, count))
    columns = min(columns, len(picked))
    rows = math.ceil(len(picked) / columns)
    gap = max(4, width // 192)
    cell_width = (width - gap * (columns + 1)) // columns
    first = picked[0][2]
    cell_height = max(1, round(cell_width * first.height / first.width))
    sheet = Image.new('RGB', (width, rows * cell_height + gap * (rows + 1)), '#111720')
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=max(11, cell_width // 20))
    for number, (index, time, image) in enumerate(picked):
        x = gap + number % columns * (cell_width + gap)
        y = gap + number // columns * (cell_height + gap)
        image = image.convert('RGB')
        image.thumbnail((cell_width, cell_height), Image.Resampling.LANCZOS)
        sheet.paste(image, (x + (cell_width - image.width) // 2, y + (cell_height - image.height) // 2))
        label = clock(time)
        left, top, right, bottom = draw.textbbox((0, 0), label, font=font)
        pad = max(3, (bottom - top) // 3)
        box = (x + pad, y + cell_height - pad * 3 - (bottom - top), x + pad * 3 + right - left, y + cell_height - pad)
        draw.rounded_rectangle(box, radius=pad, fill='#0b0f14')
        draw.text((box[0] + pad - left, box[1] + pad - top), label, font=font, fill='#f2f5f8')
    _save(sheet, out, 'JPEG', quality=88)
    return dict(path=str(out), width=sheet.width, height=sheet.height, columns=columns, rows=rows,
                frames=[dict(seconds=float(time), frame_index=index) for index, time, _ in picked])


def clock(seconds):
    milliseconds = round(float(seconds) * 1000)
    return '%02d:%02d.%03d' % (milliseconds // 60000, milliseconds // 1000 % 60, milliseconds % 1000)


SOUND_GROUP = 8.     # LU: clips this close to the loudest one are the film's "speaking" level and are matched
SOUND_LIMIT = 6.     # dB: no clip is turned up or down more than this
SOUND_PEAK = .98     # a clip that is turned up never passes this sample peak
CUT_FADE = .03       # s: each side of a hard cut fades this long, so two unrelated soundtracks do not click


# LU: a shot nobody speaks in sits this far under the film's speaking level, no nearer, no further. The far end was 18,
# which left a quiet opening 13 dB under the rest of a film and still sounding like a drop-out (2 Dec 2026).
AMBIENT_UNDER = (6., 10.)
AMBIENT_LIMIT = 15.         # dB: such a shot is turned up or down by at most this


def sound_gains(levels, group=SOUND_GROUP, limit=SOUND_LIMIT, speaking=None):
    """One gain in dB per clip from its loudness in LUFS (-inf: silent), so shots made separately sit at one level.

    Takes are generated one by one and come out at different volumes, which a cut then shows as a jump.

    With `speaking` (one true or false per clip, as a film knows from its script): the clips somebody speaks in are
    brought to their median, by at most `limit` dB. A clip nobody speaks in is held between AMBIENT_UNDER below that
    level: room tone that came out louder than the dialogue is turned down under it, and a shot that came out almost
    silent is brought up to where it can be heard (a film's first run had -10 dBFS street sound next to -16 dBFS
    lines and a -40 dBFS opening).

    Without it: the clips within `group` LU of the loudest are brought to their median, by at most `limit` dB, and
    quieter clips are left as they are."""
    finite = [level for level in levels if math.isfinite(level)]
    if speaking is not None and len(speaking) == len(levels):
        said = sorted(level for level, spoken in zip(levels, speaking) if spoken and math.isfinite(level))
        if said and len(finite) >= 2:
            middle = len(said) // 2
            anchor = said[middle] if len(said) % 2 else (said[middle - 1] + said[middle]) / 2
            near, far = anchor - AMBIENT_UNDER[0], anchor - AMBIENT_UNDER[1]
            gains = []
            for level, spoken in zip(levels, speaking):
                if not math.isfinite(level):
                    gains.append(0.)
                elif spoken:
                    gains.append(max(-limit, min(limit, anchor - level)))
                else:
                    gains.append(max(-AMBIENT_LIMIT, min(AMBIENT_LIMIT, min(near, max(far, level)) - level)))
            return gains
    if len(finite) < 2:
        return [0.] * len(levels)
    top = max(finite)
    loud = sorted(level for level in finite if level >= top - group)
    if len(loud) < 2:
        return [0.] * len(levels)
    middle = len(loud) // 2
    anchor = loud[middle] if len(loud) % 2 else (loud[middle - 1] + loud[middle]) / 2
    return [max(-limit, min(limit, anchor - level)) if math.isfinite(level) and level >= top - group else 0. for level in levels]


SKIN_SAMPLES = 5          # frames read from each clip for its skin colour
SKIN_DEADBAND = .05       # a clip within 5 % of the film's middle is left exactly as it is
SKIN_LIMITS = (.85, 1.18)  # no clip's colour is weakened or strengthened more than this


def skin_gains(levels, deadband=SKIN_DEADBAND, limits=SKIN_LIMITS):
    """One saturation factor per clip from its skin saturation (None: no skin seen), so people keep one skin colour
    through a film whose shots were made separately. Clips are brought to the film's median; one already close to
    it, or with no skin in it, is left alone (1.0), and none is changed by more than `limits`."""
    seen = sorted(level for level in levels if level)
    if len(seen) < 2:
        return [1.] * len(levels)
    middle = len(seen) // 2
    anchor = seen[middle] if len(seen) % 2 else (seen[middle - 1] + seen[middle]) / 2
    gains = []
    for level in levels:
        ratio = anchor / level if level else 1.
        gains.append(1. if abs(ratio - 1) <= deadband else round(max(limits[0], min(limits[1], ratio)), 3))
    return gains


def _clip_skin(plans, width, height):
    """Skin saturation of every clip (report_card.continuity.skin_colour on a few of its frames); an empty list when
    it cannot be measured, and then nothing is matched."""
    try:
        from ..report_card.continuity import skin_colour
        levels = []
        for plan in plans:
            wanted = {round(2 + (plan['frames'] - 5) * i / (SKIN_SAMPLES - 1)) for i in range(SKIN_SAMPLES)} if plan['frames'] > 8 else {0}
            scale = min(1., max(.25, 256 / width))   # about 256 wide, as the continuity check measures
            small = (max(16, round(width * scale) // 2 * 2), max(16, round(height * scale) // 2 * 2))
            frames = [array for index, array in enumerate(_frames(plan, *small)) if index in wanted]
            levels.append(skin_colour(frames)[0])
        return levels
    except Exception:  # noqa: BLE001 - matching is a finish; the film joins without it
        return []


# Shots made separately can come out in another light: in a tall film James's booking shot (another room) was about a
# quarter brighter and bluer than the rest, and matching skin saturation alone left it so (3 Dec 2026). Each clip's
# average red, green and blue are brought to the film's middle, within limits, before the skin is matched.
COLOUR_DEADBAND = .04       # a clip whose channels are all within 4 % of the film's middle is left as it is
COLOUR_LIMITS = (.8, 1.2)   # no channel is darkened or brightened more than this


def colour_gains(means, deadband=COLOUR_DEADBAND, limits=COLOUR_LIMITS):
    """Per clip (r, g, b) gains bringing its average colour to the film's median (None: not measured, left alone)."""
    seen = [m for m in means if m and all(v > 1 for v in m)]
    if len(seen) < 3:
        return [(1., 1., 1.)] * len(means)
    target = []
    for channel in range(3):
        values = sorted(m[channel] for m in seen)
        middle = len(values) // 2
        target.append(values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2)
    gains = []
    for m in means:
        if not m or not all(v > 1 for v in m):
            gains.append((1., 1., 1.))
            continue
        ratios = [target[c] / m[c] for c in range(3)]
        if all(abs(r - 1) <= deadband for r in ratios):
            gains.append((1., 1., 1.))
        else:
            gains.append(tuple(round(max(limits[0], min(limits[1], r)), 3) for r in ratios))
    return gains


def scene_gains(values, groups, gains, unchanged):
    """`gains` (colour_gains or skin_gains) worked out within each scene: a scene of 3+ clips goes to its own median, a
    scene of 2 to its first clip, one clip alone is left as it is. Without groups: across the whole film, as before.
    Matching across the film pulled a dusk exterior toward a lit kitchen (11 Dec 2026)."""
    if not groups or len(groups) != len(values):
        return gains(values)
    result = [unchanged] * len(values)
    order = {}
    for index, group in enumerate(groups):
        order.setdefault(group, []).append(index)
    for group, members in order.items():
        if len(members) < 2:
            continue
        mine = [values[i] for i in members]
        if len(members) == 2:
            # The first clip twice makes it the median, so only the second clip moves.
            mine = [mine[0], mine[0], mine[1]]
            found = gains(mine)
            found = [found[0], found[2]]
        else:
            found = gains(mine)
        for i, g in zip(members, found):
            result[i] = g
    return result


def _clip_colour(plans, width, height):
    """Average (r, g, b) of a few frames of every clip; an empty list when it cannot be measured."""
    try:
        import numpy as np
        means = []
        for plan in plans:
            wanted = {round(2 + (plan['frames'] - 5) * i / (SKIN_SAMPLES - 1)) for i in range(SKIN_SAMPLES)} if plan['frames'] > 8 else {0}
            scale = min(1., max(.125, 128 / width))
            small = (max(16, round(width * scale) // 2 * 2), max(16, round(height * scale) // 2 * 2))
            frames = [array for index, array in enumerate(_frames(plan, *small)) if index in wanted]
            means.append(tuple(float(v) for v in np.stack(frames).reshape(-1, 3).mean(axis=0)) if frames else None)
        return means
    except Exception:  # noqa: BLE001 - matching is a finish; the film joins without it
        return []


def _balance(array, gains):
    """An RGB uint8 frame with each channel scaled by its gain."""
    import numpy as np
    return (array.astype(np.float32) * np.array(gains, np.float32)).clip(0, 255).astype(np.uint8)


def _saturate(array, factor):
    """An RGB uint8 frame with its colour scaled about its own grey."""
    import numpy as np
    image = array.astype(np.float32)
    grey = (image @ np.array([.299, .587, .114], np.float32))[..., None]
    return (grey + (image - grey) * factor).clip(0, 255).astype(np.uint8)


def _clip_levels(plans, starts, joins, overlaps, rate):
    """The loudness of every clip's own sound in LUFS; nothing is matched (an empty list) when it cannot be measured."""
    try:
        from ..audio_loudness import integrated
        levels = []
        for index, plan in enumerate(plans):
            count = _sample(starts[index] + plan['frames'], rate) - _sample(starts[index], rate)
            levels.append(integrated(_clip_audio(plan, count, rate).T, rate))
        return levels
    except Exception:  # noqa: BLE001 - levelling is a finish; the film joins without it
        return []


def assemble(clips, out, *, transition='cut', transition_seconds=.5, transitions=None, look='none', letterbox=False,
             width=None, height=None, audio=True, progress=None, cancelled=None, smooth_sound=True, master=False,
             match_skin=False, speaking=None, overlays=None, skin_shine=False, match_groups=None):
    """Join trimmed clips into one 24 fps H.264/AAC MP4.

    `overlays` lays pictures over clips, picture only, while the clips' sound plays on (lay_plans): an app screen
    recording or a picture the user made, or a filmed cutaway.

    `smooth_sound` brings the clips' sound to one level (sound_gains) and fades a few hundredths of a second on each
    side of every hard cut, so separately made shots do not jump in volume or click where they meet.
    `master` saves at MASTER_OPTIONS, for a file that will be encoded again.
    `match_skin` evens out skin colour between the clips of one film (skin_gains); with `match_groups` (one scene name
    or None per clip) within each scene only (scene_gains).
    `skin_shine` rolls off bright shine on skin (film_look.skin_shine), an option, never a default: true for every clip,
    or one true/false per clip.
    `speaking` says for each clip whether somebody speaks in it, so room tone is set under the dialogue (sound_gains).

    `transition` is how every clip hands over to the next (film_look.TRANSITIONS: a cut, a crossfade, or a styled
    move), unless `transitions` lists one kind per join. `look` grades every frame (film_look.LOOKS) and
    `letterbox` adds wide-screen bars to a landscape picture."""
    import av
    import numpy as np
    from ..file_ops import publish
    from .. import film_look
    if not isinstance(clips, (list, tuple)) or not 1 <= len(clips) <= MAX_CLIPS:
        raise ValueError('clips must list 1 to %d videos' % MAX_CLIPS)
    if transition not in film_look.TRANSITIONS:
        raise ValueError('transition must be one of: %s' % ', '.join(film_look.TRANSITIONS))
    if type(audio) is not bool:
        raise ValueError('audio must be true or false')
    if type(letterbox) is not bool:
        raise ValueError('letterbox must be true or false')
    finisher = film_look.Finisher(film_look.check_look(look), letterbox)
    plans = [_clip(row, index) for index, row in enumerate(clips)]
    joins = len(plans) - 1
    if transitions is None:
        kinds = [transition] * joins
    else:
        if not isinstance(transitions, (list, tuple)) or len(transitions) != joins:
            raise ValueError('transitions must list one kind for each of the %d joins' % joins)
        kinds = [film_look.check_transition(kind) for kind in transitions]
    overlaps = [0] * joins
    if any(kind != 'cut' for kind in kinds):
        seconds = _seconds(transition_seconds, 'transition_seconds')
        if not Fraction(1, FPS) <= seconds <= 3:
            raise ValueError('transition_seconds must be between 1/24 and 3 seconds')
        frames = max(1, round(seconds * FPS))
        overlaps = [0 if kind == 'cut' else frames for kind in kinds]
        for index, plan in enumerate(plans):
            inner, outer = overlaps[index - 1] if index else 0, overlaps[index] if index < joins else 0
            needed = inner + outer
            if needed and (index == 0 or index == joins):
                needed += 1
            if plan['frames'] < needed:
                raise ValueError('clips[%d] is too short (%.3f s) for a %.3f s %s'
                                 % (index, plan['frames'] / FPS, max(inner, outer) / FPS,
                                    (kinds[index - 1] if inner else kinds[index]).replace('_', ' ')))
    if (width is None) != (height is None):
        raise ValueError('Give both width and height, or neither')
    if width is None:
        width, height = plans[0]['width'] // 2 * 2, plans[0]['height'] // 2 * 2
    width, height = _integer(width, 'width', 16, 4096), _integer(height, 'height', 16, 4096)
    if width % 2 or height % 2:
        raise ValueError('width and height must be even')
    starts, position = [], 0
    for index, plan in enumerate(plans):
        starts.append(position)
        position += plan['frames'] - (overlaps[index] if index < joins else 0)
    total = position
    if type(master) is not bool:
        raise ValueError('master must be true or false')
    if type(match_skin) is not bool:
        raise ValueError('match_skin must be true or false')
    if isinstance(skin_shine, (list, tuple)):
        if len(skin_shine) != len(plans) or any(type(flag) not in (bool, int, float) or not 0 <= flag <= 1 for flag in skin_shine):
            raise ValueError('skin_shine must list true, false or a share from 0 to 1 for each clip')
        shine_clips = [float(flag) for flag in skin_shine]
    elif type(skin_shine) is bool:
        shine_clips = [skin_shine] * len(plans)
    else:
        raise ValueError('skin_shine must be true or false')
    groups = match_groups if isinstance(match_groups, (list, tuple)) and len(match_groups) == len(plans) else None
    balance = scene_gains(_clip_colour(plans, width, height), groups, colour_gains, (1., 1., 1.)) if match_skin and joins else []
    balance = balance if len(balance) == len(plans) else [(1., 1., 1.)] * len(plans)
    colours = scene_gains(_clip_skin(plans, width, height), groups, skin_gains, 1.) if match_skin and joins else []
    colours = colours if len(colours) == len(plans) else [1.] * len(plans)
    rate = next((plan['sample_rate'] for plan in plans if plan['sample_rate']), None) if audio else None
    if speaking is not None and (not isinstance(speaking, (list, tuple)) or len(speaking) != len(plans)
                                 or any(type(flag) is not bool for flag in speaking)):
        raise ValueError('speaking must list true or false for each clip')
    gains = (sound_gains(_clip_levels(plans, starts, joins, overlaps, rate), speaking=speaking)
             if rate and smooth_sound and joins else [])
    gains = gains if len(gains) == len(plans) else [0.] * len(plans)
    laid = lay_plans(overlays, plans, starts, overlaps, width, height, rate) if overlays else []
    painter = _Overlays(laid, width, height)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name('.assemble-%s.mp4' % uuid.uuid4().hex)
    written = 0
    def emit(writer, stream, array, sound, limit):
        nonlocal written
        if cancelled and cancelled():
            raise InterruptedError('Assembly cancelled')
        array = painter(array, written)
        share = shine_clips[max(i for i, start in enumerate(starts) if start <= written)]
        if share:
            array = film_look.skin_shine(array, amount=film_look.SHINE_AMOUNT * share)
        frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(finisher(array, written)), format='rgb24')
        frame.pts, frame.time_base = written, Fraction(1, FPS)
        for packet in stream.encode(frame):
            writer.mux(packet)
        written += 1
        if sound is not None:
            sound.flush(min(_sample(written, rate), limit))
        if progress and (written % 12 == 0 or written == total):
            progress(dict(done=written, total=total))
    try:
        with av.open(str(temporary), 'w', format='mp4', options={'movflags': 'faststart'}) as writer:
            stream = video_threads.pin(writer.add_stream('libx264', rate=FPS))
            stream.width, stream.height, stream.pix_fmt = width, height, 'yuv420p'
            stream.options = dict(MASTER_OPTIONS if master else VIDEO_OPTIONS)
            sound = _Audio(writer, rate) if rate else None
            if progress:
                progress(dict(done=0, total=total))
            held = []
            for index, plan in enumerate(plans):
                inner = overlaps[index - 1] if index else 0
                outer = overlaps[index] if index < joins else 0
                begin, end = starts[index], starts[index] + plan['frames']
                limit = _sample(end - outer, rate) if rate else 0
                if sound is not None:
                    samples = _clip_audio(plan, _sample(end, rate) - _sample(begin, rate), rate)
                    if gains[index]:
                        gain = 10 ** (gains[index] / 20)
                        peak = float(np.abs(samples).max()) if samples.size else 0.
                        if gain > 1 and peak * gain > SOUND_PEAK:
                            gain = max(1., SOUND_PEAK / peak)
                        gains[index] = round(20 * math.log10(gain), 2)
                        samples *= gain
                    if smooth_sound:
                        edge = min(round(CUT_FADE * rate), len(samples) // 2)
                        if edge > 1:
                            curve = np.sin((np.arange(edge, dtype=np.float32) + .5) / edge * (np.pi / 2))[:, None]
                            if index and kinds[index - 1] == 'cut':
                                samples[:edge] *= curve
                            if index < joins and kinds[index] == 'cut':
                                samples[-edge:] *= curve[::-1]
                    sound.add(_sample(begin, rate), samples)
                kept = []
                for number, array in enumerate(_frames(plan, width, height)):
                    if balance[index] != (1., 1., 1.):
                        array = _balance(array, balance[index])
                    if colours[index] != 1.:
                        array = _saturate(array, colours[index])
                    if number < inner:
                        weight = number + 1
                        if kinds[index - 1] == 'crossfade':
                            mixed = ((held[number].astype(np.uint16) * (inner + 1 - weight)
                                      + array.astype(np.uint16) * weight + (inner + 1) // 2) // (inner + 1)).astype(np.uint8)
                        else:
                            mixed = film_look.mix(held[number], array, weight / (inner + 1), kinds[index - 1])
                        emit(writer, stream, mixed, sound, limit)
                    elif outer and number >= plan['frames'] - outer:
                        kept.append(array)
                    else:
                        emit(writer, stream, array, sound, limit)
                held = kept
            for packet in stream.encode():
                writer.mux(packet)
            if sound is not None:
                sound.flush(_sample(total, rate), final=True)
        if written != total:
            raise RuntimeError('Assembled %d frames instead of %d' % (written, total))
        publish(temporary, out)
    finally:
        temporary.unlink(missing_ok=True)
    longest = max(overlaps, default=0)
    return dict(path=str(out), seconds=total / FPS, frames=total, width=width, height=height,
                has_audio=rate is not None, sample_rate=rate, transition=transition,
                transition_seconds=longest / FPS if longest else 0., transitions=kinds,
                look=finisher.look, letterbox=letterbox, sound_gains_db=[round(g, 2) for g in gains], skin_gains=colours, colour_gains=[list(g) for g in balance],
                overlays=[plan['report'] for plan in laid],
                clips=[dict(source=plan['path'], start=float(plan['start']), end=float(plan['end']),
                            seconds=plan['frames'] / FPS, frames=plan['frames'], output_start=starts[index] / FPS)
                       for index, plan in enumerate(plans)])


class _Audio:
    """Encode the mixed soundtrack as video frames are written, holding back a crossfade's overlap."""
    def __init__(self, writer, rate):
        import numpy as np
        self.np = np
        self.writer, self.rate = writer, rate
        self.stream = writer.add_stream('aac', rate=rate, layout='stereo')
        self.stream.codec_context.bit_rate = AUDIO_BIT_RATE
        self.base = 0
        self.pending = np.zeros((0, 2), np.float32)

    def add(self, start, samples):
        np = self.np
        overlap = self.base + len(self.pending) - start
        if not 0 <= overlap <= min(len(self.pending), len(samples)):
            raise RuntimeError('Audio overlap out of range')
        if overlap:
            # Equal-power fade: two unrelated soundtracks keep a steady loudness.
            curve = (np.arange(overlap, dtype=np.float32) + .5) / overlap * (np.pi / 2)
            self.pending[-overlap:] = (self.pending[-overlap:] * np.cos(curve)[:, None]
                                       + samples[:overlap] * np.sin(curve)[:, None])
        self.pending = np.concatenate([self.pending, samples[overlap:]])

    def flush(self, until, final=False):
        import av
        count = min(until, self.base + len(self.pending)) - self.base
        if not final:
            count -= count % AUDIO_CHUNK
        for offset in range(0, max(0, count), AUDIO_CHUNK):
            chunk = self.np.ascontiguousarray(self.pending[offset:min(count, offset + AUDIO_CHUNK)].T)
            frame = av.AudioFrame.from_ndarray(chunk, format='fltp', layout='stereo')
            frame.sample_rate, frame.pts, frame.time_base = self.rate, self.base + offset, Fraction(1, self.rate)
            for packet in self.stream.encode(frame):
                self.writer.mux(packet)
        if count > 0:
            self.pending = self.pending[count:]
            self.base += count
        if final:
            for packet in self.stream.encode():
                self.writer.mux(packet)


def _sample(frame, rate):
    return round(Fraction(frame * rate, FPS))


# Overlays: pictures laid over the film, picture only ------------------------------------------------------------------
LAY_DISSOLVE = .2        # seconds of dissolve in and out of every overlay, as for inserts between clips
PICTURE_SECONDS = 3.     # a picture with no length shows this long
PICTURE_PUSH = .04       # a still picture slowly grows by this much while it shows, so it does not sit dead
SAME_SHAPE = .06         # a screen within 6 % of the film's shape fills the frame; otherwise it sits whole on a blurred fill
PHONE_SHAPE = 1.6        # a screen at least this many times taller than wide is a phone's, and is shown in a phone (phone_frame)
MIN_LAY_FRAMES = 6       # an overlay squeezed shorter than a quarter second is left out


def speech_spans(samples, rate, *, window=.02, gap=.35, shortest=.2):
    """[(start, end)] seconds where someone speaks in stereo float samples, from their loudness: a cheap stand-in for the
    speech model, good enough for generated takes whose room tone sits far under the voice."""
    import numpy as np
    if samples is None or not len(samples) or not rate:
        return []
    mono = np.asarray(samples, np.float32)
    mono = mono.mean(axis=1) if mono.ndim == 2 else mono
    size = max(1, int(rate * window))
    count = len(mono) // size
    if not count:
        return []
    power = (mono[:count * size].reshape(count, size) ** 2).mean(axis=1)
    level = 10 * np.log10(power + 1e-12)
    peak, floor = float(level.max()), float(np.percentile(level, 10))
    if peak < -50:
        return []
    threshold = max(peak - 30, floor + 10)
    if threshold >= peak - 3:
        return []
    spans, begin = [], None
    for index, loud in enumerate(level >= threshold):
        if loud and begin is None:
            begin = index
        elif not loud and begin is not None:
            spans.append([begin * window, index * window])
            begin = None
    if begin is not None:
        spans.append([begin * window, count * window])
    joined = []
    for start, end in spans:
        if joined and start - joined[-1][1] < gap:
            joined[-1][1] = end
        else:
            joined.append([start, end])
    return [(round(a, 3), round(b, 3)) for a, b in joined if b - a >= shortest]


SPEECH_TAIL = .7          # seconds a shot runs on after its last word before it is cut
SPEECH_RATE = 2.          # words per second of the slowest read expected ("says clearly and slowly")
SPEECH_SHORTEST = 2.      # a shot is never cut shorter than this


def speech_end(path, words, *, start=0, end=None):
    """Where a take with `words` spoken words should end: shortly after its last real word, or None to keep it whole.

    The video model makes shots of a few fixed lengths, and a short line left time over that the person filled with
    silent mouthing (8 Dec 2026). Sound heard well after the line could have ended (a made-up word, a stray breath) does
    not count as the line."""
    try:
        plan = _clip(dict(path=str(path), start=start, end=end), 0)
        if not plan['sample_rate'] or not words:
            return None
        rate = plan['sample_rate']
        spans = speech_spans(_clip_audio(plan, _sample(plan['frames'], rate), rate), rate)
    except Exception:  # noqa: BLE001 - a take that cannot be heard is kept whole
        return None
    if not spans:
        return None
    length = plan['frames'] / FPS
    latest = spans[0][0] + words / SPEECH_RATE + .5
    last = max(b for a, b in spans if a <= latest)
    cut = max(SPEECH_SHORTEST, last + SPEECH_TAIL)
    if cut >= length - .25:
        return None
    return round(float(plan['start']) + cut, 3)


def line_start(spans, line, lines, length):
    """(seconds, how) where spoken line number `line` (1 = the first) of `lines` starts in a clip `length` seconds long.

    Lines are told apart by the longest pauses between the spans heard; with fewer spans than lines the speech is shared
    out evenly; with no speech heard the clip is."""
    spans = [list(s) for s in spans]
    if lines and len(spans) > lines:
        while len(spans) > lines:
            gaps = [spans[i + 1][0] - spans[i][1] for i in range(len(spans) - 1)]
            i = gaps.index(min(gaps))
            spans[i:i + 2] = [[spans[i][0], spans[i + 1][1]]]
    if spans and (not lines or len(spans) == lines) and line <= len(spans):
        return float(spans[line - 1][0]), 'heard'
    if spans:
        first, last = spans[0][0], spans[-1][1]
        return float(first + (last - first) * (line - 1) / max(lines, line)), 'estimated'
    return float(length * (line - 1) / max(lines or 1, line)), 'estimated'


def lay_plans(overlays, plans, starts, overlaps, width, height, rate):
    """Where each overlay shows, in frames of the joined film: [{path, kind, begin, frames, ...}].

    An overlay names its clip and the last clip it may run into (until); it starts as a spoken line starts (line), at a
    number of seconds (at, after that line or after the clip starts), or else ends where its clips end, after any other
    overlay of the same clips that also gave no time. It never runs past its clips nor over an earlier overlay."""
    if not isinstance(overlays, (list, tuple)) or len(overlays) > 80:
        raise ValueError('overlays must list at most 80 pictures')
    rows, heard = [], {}
    for index, row in enumerate(overlays):
        name = 'overlays[%d]' % index
        if not isinstance(row, dict) or 'path' not in row or type(row.get('clip')) is not int:
            raise ValueError('%s must be {path, clip, ...}' % name)
        clip, until = row['clip'], row.get('until', row['clip'])
        if type(until) is not int or not 0 <= clip <= until < len(plans):
            raise ValueError('%s: clip and until must name clips of this join' % name)
        path = _file(row['path'])
        kind = media_kind_of(path)
        if kind not in ('video', 'image'):
            raise ValueError('%s is not a video or a picture' % path.name)
        source = _clip(dict(path=str(path), start=row.get('start', 0), end=row.get('end')), index) if kind == 'video' else None
        begin = starts[clip]
        end = starts[until] + plans[until]['frames']
        if row.get('seconds') is not None:
            frames = round(_seconds(row['seconds'], name + '.seconds') * FPS)
        else:
            frames = source['frames'] if source else round(PICTURE_SECONDS * FPS)
        if source:
            frames = min(frames, source['frames'])
        found = None
        if row.get('line'):
            key = (clip, until)
            if key not in heard:
                heard[key] = _heard(plans[clip:until + 1], [starts[i] - begin for i in range(clip, until + 1)], rate)
            at, found = line_start(heard[key], row['line'], row.get('lines') or 0, (end - begin) / FPS)
            start = begin + round((at + float(row.get('at') or 0)) * FPS)
        elif row.get('at') is not None:
            start = begin + round(float(row['at']) * FPS)
        else:
            start = None   # ends with its clips, placed below
        phone = row.get('phone') or 'scene'
        if phone not in ('scene', 'studio', 'hero', 'none'):
            raise ValueError('%s.phone must be scene, studio, hero or none' % name)
        tap = row.get('tap', 'auto')
        if not (tap in ('auto', False, None) or (isinstance(tap, (list, tuple)) and len(tap) == 2
                                                 and all(type(v) in (int, float) and 0 <= v <= 1 for v in tap))):
            raise ValueError('%s.tap must be [x, y] shares of the screen (0 to 1), or false' % name)
        rows.append(dict(path=str(path), kind=row.get('kind', 'screen'), image=kind == 'image', source=source,
                         clip=clip, window=(begin, end), start=start, frames=frames, found=found, phone=phone,
                         tap=tuple(tap) if isinstance(tap, (list, tuple)) else tap or None))
    # Overlays with no time end where their clips end, one after another in the order given.
    for key in {r['window'] for r in rows if r['start'] is None}:
        group = [r for r in rows if r['start'] is None and r['window'] == key]
        position = key[1] - sum(min(r['frames'], key[1] - key[0]) for r in group)
        for r in group:
            r['start'] = max(key[0], position)
            position = r['start'] + r['frames']
    laid, last = [], 0
    for r in sorted(rows, key=lambda r: r['start']):
        begin = max(r['start'], r['window'][0], last)
        # A screen timed late in its shot moves earlier rather than being cut short at the shot's end: one timed 1.5 s
        # into a line near the end of its shot showed 1.3 s of its 2.5 s (7 Dec 2026).
        begin = max(r['window'][0], last, min(begin, r['window'][1] - r['frames']))
        end = min(begin + r['frames'], r['window'][1])
        report = dict(clip=r['clip'], kind=r['kind'], start=round(begin / FPS, 3), seconds=round(max(0, end - begin) / FPS, 3),
                      **({'line': r['found']} if r['found'] else {}))
        if end - begin < MIN_LAY_FRAMES:
            report['skipped'] = 'no room'
            laid.append(dict(report=report, frames=0, begin=begin))
            continue
        laid.append(dict(r, begin=begin, frames=end - begin, report=report))
        last = end
    return laid


def _heard(plans, offsets, rate):
    """Speech spans across the clips of one shot, in seconds from its first clip."""
    if not rate:
        return []
    spans = []
    try:
        for plan, offset in zip(plans, offsets):
            samples = _clip_audio(plan, _sample(plan['frames'], rate), rate)
            spans += [(a + offset / FPS, b + offset / FPS) for a, b in speech_spans(samples, rate)]
    except Exception:  # noqa: BLE001 - the line is then placed by estimate
        return []
    return spans


def lay_picture(array, width, height, kind, push=0., *, phone='none', t=0., host=None, key=None, seconds=3., tap=None):
    """One overlay frame on the film's canvas: a filmed shot fills it; a phone-shaped screen is shown in a drawn phone
    (`phone` names the style, phone_frame.STYLES; `t` is how far through the overlay, 0 to 1, `host` the film's frame
    under it, `key` names a still picture, `seconds` the overlay's length, `tap` where a finger taps: (x, y) shares,
    'auto' or None; a full-length screenshot scrolls); another screen fills the frame when it is nearly the same shape, else sits
    whole and centred on a blurred, darkened copy of itself (never black bars)."""
    import numpy as np
    from PIL import Image, ImageFilter
    picture = Image.fromarray(np.ascontiguousarray(array[..., :3]))
    shape = picture.width / picture.height
    if kind == 'screen' and phone != 'none' and picture.height >= PHONE_SHAPE * picture.width:
        from . import phone_frame
        return phone_frame.render(picture, width, height, t, phone, host=host, key=key, seconds=seconds, tap=tap)
    near = abs(shape / (width / height) - 1) <= SAME_SHAPE

    def cover(image, w, h):
        scale = max(w / image.width, h / image.height) * (1 + push)
        size = (max(w, round(image.width * scale)), max(h, round(image.height * scale)))
        image = image.resize(size, Image.LANCZOS)
        left, top = (size[0] - w) // 2, (size[1] - h) // 2
        return image.crop((left, top, left + w, top + h))

    if kind == 'shot' or near:
        return np.asarray(cover(picture, width, height), np.uint8)
    small = cover(picture, max(16, width // 8), max(16, height // 8)).filter(ImageFilter.GaussianBlur(3))
    canvas = small.resize((width, height), Image.BILINEAR)
    canvas = Image.fromarray((np.asarray(canvas, np.float32) * .45).astype(np.uint8))
    scale = min(width / picture.width, height / picture.height) * .94 * (1 + push)
    size = (max(2, round(picture.width * scale)), max(2, round(picture.height * scale)))
    canvas.paste(picture.resize(size, Image.LANCZOS), ((width - size[0]) // 2, (height - size[1]) // 2))
    return np.asarray(canvas, np.uint8)


class _Overlays:
    """Paints the overlays into the joined film as its frames are written, in order."""

    def __init__(self, laid, width, height):
        self.rows = [r for r in laid if r['frames']]
        self.width, self.height = width, height
        self.current, self.source, self.number, self.still = None, None, 0, None

    def _open(self, row):
        self.current, self.number = row, 0
        if row['image']:
            from PIL import Image, ImageOps
            import numpy as np
            with Image.open(row['path']) as image:
                self.still = np.asarray(ImageOps.exif_transpose(image).convert('RGB'))
            self.source = None
        else:
            plan = row['source']
            self.source = iter(_frames(plan, plan['width'], plan['height']))

    def __call__(self, array, index):
        row = self.current
        if row is None or index >= row['begin'] + row['frames']:
            row = next((r for r in self.rows if r['begin'] <= index < r['begin'] + r['frames']), None)
            if row is None:
                self.current = None
                return array
            self._open(row)
        import numpy as np
        number, total = index - row['begin'], row['frames']
        t = number / max(1, total - 1)
        phone = dict(phone=row.get('phone', 'none'), t=t, host=array, seconds=total / FPS, tap=row.get('tap'))
        if row['image']:
            picture = lay_picture(self.still, self.width, self.height, row['kind'], PICTURE_PUSH * t,
                                  key=(row['path'], row['begin']), **phone)
        else:
            # A recording moves by itself: no made-up tap on it.
            picture = lay_picture(next(self.source), self.width, self.height, row['kind'], **dict(phone, tap=None))
        fade = min(round(LAY_DISSOLVE * FPS), (total - 1) // 2)
        weight = 1.
        # One that opens with its clip comes in hard: dissolving in showed the clip's own first frames (a frame of the
        # person before the place detail, 7 Sins promo, 6 Dec 2026).
        opening = row['begin'] <= row['window'][0]
        if fade and number < fade and not opening:
            weight = (number + 1) / (fade + 1)
        elif fade and number >= total - fade:
            weight = (total - number) / (fade + 1)
        if weight >= 1:
            return picture
        return (array.astype(np.float32) * (1 - weight) + picture.astype(np.float32) * weight + .5).astype(np.uint8)


def _clip(row, index):
    name = 'clips[%d]' % index
    if isinstance(row, (str, Path)):
        row = dict(path=row)
    if not isinstance(row, dict) or set(row) - {'path', 'start', 'end'} or 'path' not in row:
        raise ValueError('%s must be {path, start?, end?}' % name)
    path = _file(row['path'], 'video')
    start = _seconds(row.get('start', 0), name + '.start')
    end = None if row.get('end') is None else _seconds(row['end'], name + '.end')
    with _reading(path) as container:
        stream = _decodable(container, path)
        origin, rate = _origin(stream), _rate(stream)
        first = next(container.decode(stream), None)
        if first is None:
            raise ValueError('%s contains no frames' % path.name)
        rotation = _rotation(first)
        _seek(container, stream, origin, 0)
        # The clip's true length from its packets; header durations can be rounded or missing.
        length, step = None, int(1 / (rate * stream.time_base)) or 1
        for packet in container.demux(stream):
            if packet.pts is not None:
                finish = packet.pts + (packet.duration or step)
                length = finish if length is None else max(length, finish)
        seconds = ((length - origin) * stream.time_base if length is not None
                   else Fraction(_stream_seconds(stream, container) or 0))
        audio = next(iter(container.streams.audio), None)
        sample_rate = audio.codec_context.sample_rate if audio is not None else None
        width, height = stream.codec_context.width, stream.codec_context.height
    stop = seconds if end is None else min(end, seconds)
    if start >= stop:
        raise ValueError('%s: start %.3f s is not before its end %.3f s' % (name, start, stop))
    if rotation % 180:
        width, height = height, width
    return dict(path=str(path), start=start, end=stop, frames=math.ceil((stop - start) * FPS - EPSILON),
                width=width, height=height, rotation=rotation, sample_rate=sample_rate)


def _frames(plan, width, height):
    """Exactly plan['frames'] RGB arrays: at each output time, the source frame shown then."""
    path, start, total = Path(plan['path']), plan['start'], plan['frames']
    produced, pending = 0, None
    for attempt in (0, 1):
        with _reading(path) as container:
            stream = _decodable(container, path)
            stream.thread_type = 'AUTO'
            origin = _origin(stream)
            if start > 2 and not attempt:
                _seek(container, stream, origin, start - 1)
            for time, frame in _timed(container, stream, origin):
                if pending is None and time > start + EPSILON and not attempt and start > 2:
                    break  # The seek overshot; decode from the start instead.
                if pending is not None:
                    while produced < total and start + Fraction(produced, FPS) + EPSILON < time:
                        yield pending
                        produced += 1
                if produced >= total:
                    return
                pending = _fit(frame, plan['rotation'], width, height)
            else:
                break
    if pending is None:
        raise ValueError('%s contains no frames' % path.name)
    while produced < total:
        yield pending
        produced += 1


def _fit(frame, rotation, width, height):
    import numpy as np
    turns = round(rotation / 90) % 4
    source_width, source_height = frame.width, frame.height
    shown_width, shown_height = (source_height, source_width) if turns % 2 else (source_width, source_height)
    if not turns and (shown_width, shown_height) == (width, height):
        return frame.to_ndarray(format='rgb24')
    scale = min(width / shown_width, height / shown_height)
    fit_width, fit_height = max(2, round(shown_width * scale)), max(2, round(shown_height * scale))
    if (fit_width, fit_height) != (shown_width, shown_height):
        size = (fit_height, fit_width) if turns % 2 else (fit_width, fit_height)
        frame = frame.reformat(width=size[0], height=size[1], format='rgb24', interpolation='LANCZOS')
    array = np.rot90(frame.to_ndarray(format='rgb24'), turns)
    if array.shape[:2] == (height, width):
        return np.ascontiguousarray(array)
    canvas = np.zeros((height, width, 3), np.uint8)
    top, left = (height - array.shape[0]) // 2, (width - array.shape[1]) // 2
    canvas[top:top + array.shape[0], left:left + array.shape[1]] = array
    return canvas


def _clip_audio(plan, count, rate):
    """`count` stereo float samples at `rate` from the clip's start; silence where it has none."""
    import av
    import numpy as np
    result = np.zeros((count, 2), np.float32)
    path = Path(plan['path'])
    with _reading(path) as container:
        audio, video = next(iter(container.streams.audio), None), _video_stream(container)
        if audio is None or not count:
            return result
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=rate)
        position = None  # Clip sample index of the next converted sample.
        def place(frames):
            nonlocal position
            for converted in frames:
                data = converted.to_ndarray().T
                begin, end = max(0, position), min(count, position + len(data))
                if begin < end:
                    result[begin:end] = data[begin - position:end - position]
                position += len(data)
        for frame in container.decode(audio):
            if position is None:
                # Samples before the clip's start are skipped; a late audio start leaves leading silence.
                began = Fraction(frame.pts or 0) * audio.time_base - _origin(video) * video.time_base
                position = round((began - plan['start']) * rate)
            place(resampler.resample(frame))
            if position >= count:
                break
        else:
            if position is not None:
                place(resampler.resample(None))
    return result


def trim_audio(path, out, start, end):
    """Write seconds [start, end) of the audio track as 16-bit mono WAV; returns the seconds written."""
    import av
    import numpy as np
    import wave
    from ..file_ops import publish
    chunks, rate, position = [], None, None
    with _reading(_file(path)) as container:
        audio = next(iter(container.streams.audio), None)
        if audio is None:
            raise ValueError('No audio stream')
        rate = audio.codec_context.sample_rate or 48000
        origin = Fraction(audio.start_time or 0) * audio.time_base if audio.start_time is not None else 0
        resampler = av.AudioResampler(format='s16', layout='mono', rate=rate)
        first, last = round(start * rate), round(end * rate)
        def place(frames):
            nonlocal position
            for converted in frames:
                data = converted.to_ndarray().reshape(-1)
                begin, stop = max(first, position), min(last, position + len(data))
                if begin < stop:
                    chunks.append(data[begin - position:stop - position])
                position += len(data)
        for frame in container.decode(audio):
            if position is None:
                position = round((Fraction(frame.pts or 0) * audio.time_base - origin) * rate)
            place(resampler.resample(frame))
            if position >= last:
                break
        else:
            if position is not None:
                place(resampler.resample(None))
    samples = np.concatenate(chunks).astype('<i2') if chunks else np.zeros(0, '<i2')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name('.%s-%s.partial' % (out.name, uuid.uuid4().hex[:8]))
    try:
        with wave.open(str(temporary), 'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(rate)
            stream.writeframes(samples.tobytes())
        publish(temporary, out)
    finally:
        temporary.unlink(missing_ok=True)
    return len(samples) / rate


def _resound(path, out, change):
    """A copy of a video with its sound passed through `change(sound, rate)` (float32, 2 x samples; the same shape
    comes back). The picture is copied untouched and the file's metadata rides along. Returns what change returned
    beside the sound: change gives (sound, extra)."""
    import av
    import numpy as np
    from ..comfy_metadata import _copy_stream
    from ..file_ops import publish
    path, out = _file(path), Path(out)
    chunks = []
    with _reading(path) as container:
        audio = next(iter(container.streams.audio), None)
        if audio is None:
            raise ValueError('%s has no sound to change' % path.name)
        rate = audio.codec_context.sample_rate or 48000
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=rate)
        for frame in container.decode(audio):
            chunks += [converted.to_ndarray() for converted in resampler.resample(frame)]
        chunks += [converted.to_ndarray() for converted in resampler.resample(None)]
    sound = np.concatenate(chunks, axis=1).astype(np.float32) if chunks else np.zeros((2, 0), np.float32)
    count = sound.shape[1]
    changed, extra = change(sound, rate)
    changed = np.asarray(changed, np.float32)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name('.sound-%s.mp4' % uuid.uuid4().hex)
    try:
        with _reading(path) as reader, av.open(str(temporary), 'w', format='mp4',
                                               options={'movflags': 'use_metadata_tags+faststart'}) as writer:
            for key, value in reader.metadata.items():   # the prompt and graph ride along, so Another take still works
                writer.metadata[key] = value
            source = _video_stream(reader)
            video = _copy_stream(writer, source)
            voice = writer.add_stream('aac', rate=rate, layout='stereo')
            voice.bit_rate = AUDIO_BIT_RATE
            for packet in reader.demux(source):
                if packet.dts is None:
                    continue
                packet.stream = video
                writer.mux(packet)
            step = 1024
            for begin in range(0, count, step):
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(changed[:, begin:begin + step]), format='fltp', layout='stereo')
                frame.sample_rate, frame.pts, frame.time_base = rate, begin, Fraction(1, rate)
                writer.mux(voice.encode(frame))
            writer.mux(voice.encode(None))
        publish(temporary, out)
    finally:
        temporary.unlink(missing_ok=True)
    return extra


def sound_from(path, out, parts):
    """A copy of a video whose sound is the sum of the sound files `parts` (any rate; cut or padded to the video's
    own length). The picture is copied untouched. Used to put back a take's separated voice and background without the
    music a model added to it."""
    import av
    import numpy as np

    def read(part, rate):
        chunks = []
        with _reading(_file(part)) as container:
            resampler = av.AudioResampler(format='fltp', layout='stereo', rate=rate)
            for frame in container.decode(audio=0):
                chunks += [converted.to_ndarray() for converted in resampler.resample(frame)]
            chunks += [converted.to_ndarray() for converted in resampler.resample(None) or ()]
        return np.concatenate(chunks, axis=1).astype(np.float32) if chunks else np.zeros((2, 0), np.float32)

    def change(sound, rate):
        mixed = np.zeros_like(sound)
        for part in parts:
            piece = read(part, rate)[:, :sound.shape[1]]
            mixed[:, :piece.shape[1]] += piece
        return np.clip(mixed, -1, 1), len(parts)
    if not parts:
        raise ValueError('parts must name at least one sound file')
    return _resound(path, out, change)


def shift_audio(path, out, seconds):
    """A copy of a video with its sound moved `seconds` later (negative: earlier), for lining a voice up with the lips.
    The picture is copied untouched; the sound keeps its length, with silence filling the gap and sound moved past either
    end dropped. Returns the number of samples moved."""
    import numpy as np
    if not isinstance(seconds, (int, float, Fraction)) or isinstance(seconds, bool) or not abs(seconds) <= 2:
        raise ValueError('seconds must be a number from -2 to 2')

    def change(sound, rate):
        count, moved = sound.shape[1], round(float(seconds) * rate)
        shifted = np.zeros_like(sound)
        if moved >= 0:
            shifted[:, moved:] = sound[:, :max(0, count - moved)]
        else:
            shifted[:, :max(0, count + moved)] = sound[:, -moved:]
        return shifted, moved
    return _resound(path, out, change)


HUSH_PAD = .12     # seconds of sound taken out on each side of a heard word (a breath, a word's tail)
HUSH_FADE = .03    # seconds of crossfade between the take's sound and the fill
HUSH_TONE = .25    # the shortest stretch of the take's own background that can stand in for a voice


def hush_spans(spans, seconds, pad=HUSH_PAD):
    """Heard words' (start, end) times widened by `pad`, clipped to the take and merged where they touch."""
    wide = sorted((max(0., float(a) - pad), min(float(seconds), float(b) + pad)) for a, b in spans if b > a)
    merged = []
    for a, b in wide:
        if merged and a <= merged[-1][1] + 2 * HUSH_FADE:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        elif b > a:
            merged.append((a, b))
    return merged


def hush(sound, rate, spans):
    """`sound` (2 x samples) with the stretches in `spans` (seconds, from hush_spans) replaced by the take's own
    background: the quietest steady stretch outside every span, laid end to end and crossfaded in. A take with no such
    stretch (someone talks from start to finish) goes silent there. Returns (sound, 'tone' or 'silence')."""
    import numpy as np
    out = np.array(sound, np.float32, copy=True)
    count = out.shape[1]
    marks = [(max(0, round(a * rate)), min(count, round(b * rate))) for a, b in spans]
    marks = [(a, b) for a, b in marks if b > a]
    if not marks:
        return out, 'tone'
    spoken = np.zeros(count, bool)
    for a, b in marks:
        spoken[a:b] = True
    size, hop, tone = round(HUSH_TONE * rate), max(1, round(.05 * rate)), None
    if count >= size:
        power = np.concatenate([[0.], np.cumsum(np.mean(np.square(out.astype(np.float64)), axis=0))])
        busy = np.concatenate([[0], np.cumsum(spoken)])
        starts = np.arange(0, count - size + 1, hop)
        free = (busy[starts + size] - busy[starts]) == 0
        level = (power[starts + size] - power[starts]) / size
        free &= level > 1e-9      # digital silence is no background
        if free.any():
            at = starts[free][np.argmin(level[free])]
            tone = out[:, at:at + size].copy()
    fade = max(1, round(HUSH_FADE * rate))
    for a, b in marks:
        length = b - a
        if tone is None:
            fill = np.zeros((out.shape[0], length), np.float32)
        else:
            from .sound import tile
            fill = tile(tone, length, rate).astype(np.float32)
        edge = min(fade, length // 2)
        if edge:
            rise = np.sin(np.linspace(0, np.pi / 2, edge, dtype=np.float32))
            fall = rise[::-1]
            if a:                     # the take's sound fades out as the fill comes in
                fill[:, :edge] = fill[:, :edge] * rise + out[:, a:a + edge] * fall
            if b < count:
                fill[:, -edge:] = fill[:, -edge:] * fall + out[:, b - edge:b] * rise
        out[:, a:b] = fill
    return out, 'tone' if tone is not None else 'silence'


def hush_voice(path, out, spans):
    """A copy of a video with the heard words in `spans` (seconds) taken out of its sound (hush); the picture is copied
    untouched. Returns 'tone' or 'silence', what stands in their place."""
    def change(sound, rate):
        return hush(sound, rate, hush_spans(spans, sound.shape[1] / rate))
    return _resound(path, out, change)


def sharpness(frame):
    """Variance of the 4-neighbour Laplacian on a small grey copy: higher is sharper."""
    import numpy as np
    scale = min(1., SHARP_SIDE / max(frame.width, frame.height))
    width, height = max(8, round(frame.width * scale)), max(8, round(frame.height * scale))
    grey = frame.reformat(width=width, height=height, format='gray').to_ndarray().astype(np.float32)
    laplacian = grey[:-2, 1:-1] + grey[2:, 1:-1] + grey[1:-1, :-2] + grey[1:-1, 2:] - 4 * grey[1:-1, 1:-1]
    return float(laplacian.var())


def sharpest_frames(path, outs, *, edge=.08, blur=.35):
    """Split a clip into len(outs) equal parts by progress and save the sharpest frame of each as PNG.

    Frames within `edge` of either end are skipped, and a part whose sharpest frame scores below
    `blur` times the clip's sharpest is left out (every frame in it is blurred). Decodes once and
    keeps one image per part. Returns one row per part: None for a part left out.
    """
    path = _file(path, 'video')
    count = _integer(len(outs), 'count', 1, MAX_SAMPLES)
    with _reading(path) as container:
        total = sum(1 for packet in container.demux(_decodable(container, path)) if packet.size)
    if not total:
        raise ValueError('%s contains no frames' % path.name)
    skip = max(0, min(math.floor(total * edge), (total - count) // 2))
    usable = total - 2 * skip
    best = [None] * count
    with _reading(path) as container:
        stream = _decodable(container, path)
        for index, (time, frame) in enumerate(_timed(container, stream, _origin(stream))):
            if index < skip:
                continue
            if index >= total - skip:
                break
            part = min(count - 1, (index - skip) * count // usable)
            score = sharpness(frame)
            if best[part] is None or score > best[part][0]:
                best[part] = score, index, time, _upright(frame.to_image(), _rotation(frame))
    top = max((row[0] for row in best if row), default=0)
    result = []
    for out, row in zip(outs, best):
        if row is None or top <= 0 or row[0] < blur * top:
            result.append(None)
            continue
        score, index, time, image = row
        _save(image.convert('RGB'), out, 'PNG')
        result.append(dict(seconds=float(time), frame_index=index, width=image.width, height=image.height,
                           sharpness=round(score, 3), progress=round(index / max(1, total - 1), 4)))
    return result


def _picked(path, count):
    """(frame index, seconds, upright PIL image) for evenly spaced frames, decoding once."""
    path = _file(path, 'video')
    count = _integer(count, 'count', 1, MAX_SAMPLES)
    with _reading(path) as container:
        total = sum(1 for packet in container.demux(_decodable(container, path)) if packet.size)
    if not total:
        raise ValueError('%s contains no frames' % path.name)
    count = min(count, total)
    wanted = {(total - 1) // 2} if count == 1 else {round(i * (total - 1) / (count - 1)) for i in range(count)}
    result, last = [], None
    with _reading(path) as container:
        stream = _decodable(container, path)
        for index, (time, frame) in enumerate(_timed(container, stream, _origin(stream))):
            last = index, time, frame
            if index in wanted:
                result.append((index, time, _upright(frame.to_image(), _rotation(frame))))
                if len(result) == len(wanted):
                    break
        if last is None:
            raise ValueError('%s contains no frames' % path.name)
        if len(result) < len(wanted) and (not result or result[-1][0] != last[0]):
            # Fewer decodable frames than packets: the true last frame stands in.
            result.append((last[0], last[1], _upright(last[2].to_image(), _rotation(last[2]))))
    return result


def _at(container, stream, origin, at, path):
    """The last frame shown at or before `at` seconds; up to one frame past the end means the last frame."""
    rate = _rate(stream)
    for seeking in ((True, False) if at > 2 else (False,)):
        if seeking and not _seek(container, stream, origin, at - 1):
            continue
        if not seeking and at > 2:
            _seek(container, stream, origin, 0)
        chosen = None
        for time, frame in _timed(container, stream, origin):
            if time > at + EPSILON:
                break
            chosen = time, frame
        else:
            if chosen is not None and at > chosen[0] + 1 / rate + EPSILON:
                raise ValueError('at=%.3f s is past the end of %s (%.3f s)'
                                 % (at, path.name, chosen[0] + 1 / rate))
        if chosen is not None:
            return chosen
        # A seek past `at` decodes again from the start; a first frame after `at` stands in for it.
    _seek(container, stream, origin, 0)
    return next(_timed(container, stream, origin), None)


def _last(container, stream, origin):
    duration = _stream_seconds(stream, container)
    chosen = None
    # Seek near the end by the header, then decode to the real end: a wrong duration only costs time.
    if duration and duration > 3 and _seek(container, stream, origin, Fraction(duration) - 3):
        for chosen in _timed(container, stream, origin):
            pass
    if chosen is None:
        _seek(container, stream, origin, 0)
        for chosen in _timed(container, stream, origin):
            pass
    if chosen is None:
        raise ValueError('The video contains no frames')
    return chosen


def _timed(container, stream, origin):
    rate = _rate(stream)
    previous = None
    for frame in container.decode(stream):
        if frame.pts is not None:
            time = (Fraction(frame.pts) - origin) * stream.time_base
        else:
            time = Fraction(0) if previous is None else previous + 1 / rate
        previous = time
        yield time, frame


def _seek(container, stream, origin, seconds):
    import av
    try:
        container.seek(int(origin + max(Fraction(0), seconds) / stream.time_base), stream=stream, backward=True)
        return True
    except av.error.FFmpegError:
        return False


def _origin(stream):
    return Fraction(stream.start_time or 0)


def _rate(stream):
    rate = stream.average_rate or stream.guessed_rate or stream.base_rate
    rate = Fraction(rate) if rate else Fraction(FPS)
    return rate if 1 <= rate <= 240 else Fraction(FPS)


def _rotation(frame):
    try:
        return round(frame.rotation or 0) % 360
    except (AttributeError, ValueError):
        return 0


def _upright(image, rotation):
    from PIL import Image
    turns = round(rotation / 90) % 4
    return image.transpose((None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180,
                            Image.Transpose.ROTATE_270)[turns]) if turns else image


def _stream_seconds(stream, container):
    if stream is not None and stream.duration and stream.time_base:
        return float(stream.duration * stream.time_base)
    return container.duration / 1e6 if container.duration else None


def _video_stream(container):
    import av
    import av.stream
    attached = getattr(getattr(av.stream, 'Disposition', None), 'attached_pic', 0)
    for stream in container.streams.video:
        if not (attached and stream.disposition & attached):
            return stream  # Cover art in audio files is not a video.
    return None


def _decodable(container, path):
    stream = _video_stream(container)
    if stream is None:
        raise ValueError('%s has no video stream' % path.name)
    return stream


@contextmanager
def _reading(path):
    import av
    try:
        try:
            container = av.open(str(path), metadata_errors='ignore')
        except TypeError:  # PyAV 19 dropped the option
            container = av.open(str(path))
        with container:
            yield container
    except av.error.FFmpegError as error:
        raise ValueError('Cannot read %s: %s' % (path.name, error)) from None


def saved_geometry(path, geometry):
    """The report's geometry with the length the saved video really has.

    A continued clip's report also counts the frames it took over from the clip before it.
    """
    try:
        info = inspect(path)
    except Exception:  # noqa: BLE001 - the report's own numbers stand when the file cannot be read here
        return geometry
    if not info.get('frames_exact') or info['frames'] == geometry.get('frames'):
        return geometry
    fps = geometry.get('fps') or info.get('fps')
    return dict(geometry, frames=info['frames'], **(dict(seconds=info['frames'] / fps) if fps else {}))


def _file(path, kind=None):
    if not isinstance(path, (str, Path)) or not str(path):
        raise ValueError('A media file path is required')
    path = Path(path)
    if not path.is_file():
        raise ValueError('No such media file: %s' % path.name)
    if kind and media_kind_of(path) != kind:
        raise ValueError('%s is not a %s file' % (path.name, kind))
    return path


def _seconds(value, name):
    if (isinstance(value, bool) or not isinstance(value, (int, float, Fraction))
            or not math.isfinite(value) or value < 0):
        raise ValueError('%s must be a number of seconds, 0 or more' % name)
    return Fraction(value)


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('%s must be an integer from %d to %d' % (name, low, high))
    return value


def _save(image, out, format, **options):
    from ..file_ops import publish
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_name('.%s-%s.partial' % (out.name, uuid.uuid4().hex[:8]))
    try:
        image.save(temporary, format, **options)
        publish(temporary, out)
    finally:
        temporary.unlink(missing_ok=True)
