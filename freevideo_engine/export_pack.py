"""Export pack (fork addition, plan step 4.4): one finished video in the social shapes, framed on the faces.

9:16 1080x1920, 4:5 1080x1350, 1:1 1080x1080 and 16:9 1920x1080. A shape narrower than the source is cropped around
the faces (their centre each second, smoothed, and kept inside the frame); a slightly wider shape (at least 55 % of the
height kept, e.g. 4:5 and 1:1 from 9:16) is cropped top and bottom with the faces in the upper third; a much wider shape
keeps the whole picture over a blurred, darkened copy of itself. Sound is brought to -14 LUFS (social platforms) with a -1 dBTP ceiling.
"""
from pathlib import Path

SHAPES = {'9x16': (1080, 1920), '4x5': (1080, 1350), '1x1': (1080, 1080), '16x9': (1920, 1080)}
LOUDNESS = -14.
KEEP_HEIGHT = .55


def face_centres(video, fps, count, width, height):
    """The (x, y) point (pixels) to frame on for every frame: the faces' centre each second, smoothed; the middle and
    the upper third when no faces are seen."""
    import numpy as np
    from .report_card import Unavailable, run_faces
    try:
        samples = run_faces(video, [])['samples']
    except (Unavailable, OSError, ValueError):
        samples = []
    times, xs, ys = [], [], []
    for sample in samples:
        boxes = [f['box'] for f in sample['faces'] if f['box'][3] - f['box'][1] >= 40]
        if boxes:
            times.append(sample['t'])
            xs.append((min(b[0] for b in boxes) + max(b[2] for b in boxes)) / 2)   # keep everyone in
            ys.append((min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2)
    if not xs:
        return np.full(count, width / 2), np.full(count, height / 3)
    kernel = np.ones(int(fps)) / int(fps)                                            # one second of smoothing
    pad = (len(kernel) // 2, len(kernel) - 1 - len(kernel) // 2)
    return tuple(np.convolve(np.pad(np.interp(np.arange(count) / fps, times, v), pad, mode='edge'), kernel, 'valid')
                 for v in (xs, ys))


def shape(frame, size, centre, face_y=None):
    """One RGB frame in the target size: cropped around `centre` (x) when the target is narrower, cropped top and
    bottom with `face_y` in the upper third when a little wider, else fitted over blur."""
    import numpy as np
    from PIL import Image, ImageFilter
    image = Image.fromarray(frame)
    tw, th = size
    sw, sh = image.size
    if tw / th <= sw / sh:
        cw = round(sh * tw / th)
        left = int(min(max(centre - cw / 2, 0), sw - cw))
        return np.asarray(image.crop((left, 0, left + cw, sh)).resize(size, Image.LANCZOS))
    ch = round(sw * th / tw)
    if ch >= sh * KEEP_HEIGHT:
        top = int(min(max((sh / 3 if face_y is None else face_y) - ch / 3, 0), sh - ch))
        return np.asarray(image.crop((0, top, sw, top + ch)).resize(size, Image.LANCZOS))
    back = image.resize((tw, round(sh * tw / sw)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(40))
    top = (back.height - th) // 2
    canvas = back.crop((0, top, tw, top + th)).point(lambda v: v * .45)
    fitted = image.resize((round(sw * th / sh), th), Image.LANCZOS)
    canvas.paste(fitted, ((tw - fitted.width) // 2, 0))
    return np.asarray(canvas)


def export(video, folder, shapes=tuple(SHAPES), stem=None):
    """Writes <folder>/<stem>-<shape>.mp4 for each shape (stem: the video's own name); returns the paths. Frames are read
    one at a time for each shape: a whole film held in memory (about 3 MB a frame) ran out of memory on long films."""
    import av
    import numpy as np
    from .finish import mix, read_audio
    video, folder = Path(video), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        width, height = stream.codec_context.width, stream.codec_context.height
        count = sum(1 for _ in container.decode(stream))
    if not count:
        raise ValueError('The video has no frames.')
    centres, heights = face_centres(video, fps, count, width, height)
    rate = 48000
    voice = read_audio(video, rate)
    audio = mix(voice, None, rate, [], voice.shape[1] / rate, LOUDNESS) if voice.shape[1] else voice
    written = []
    for name in shapes:
        size = SHAPES[name]
        out = folder / ('%s-%s.mp4' % (stem or video.stem, name))
        part = out.with_name(out.stem + '.part.mp4')
        with av.open(str(part), 'w') as container, av.open(str(video)) as reader:
            vs = container.add_stream('libx264', rate=round(fps))
            vs.width, vs.height, vs.pix_fmt = size[0], size[1], 'yuv420p'
            vs.options = {'crf': '18', 'preset': 'medium', 'maxrate': '16M', 'bufsize': '32M'}   # see finish.MAX_RATE
            aus = container.add_stream('aac', rate=rate) if audio.shape[1] else None
            if aus is not None:
                aus.layout = 'stereo'
            for index, decoded in enumerate(reader.decode(reader.streams.video[0])):
                if index >= count:
                    break
                frame = decoded.to_ndarray(format='rgb24')
                for packet in vs.encode(av.VideoFrame.from_ndarray(shape(frame, size, centres[index], heights[index]), format='rgb24')):
                    container.mux(packet)
            for packet in vs.encode():
                container.mux(packet)
            if aus is not None:
                for begin in range(0, audio.shape[1], 1024):
                    chunk = av.AudioFrame.from_ndarray(np.ascontiguousarray(audio[:, begin:begin + 1024]), format='fltp', layout='stereo')
                    chunk.sample_rate, chunk.pts = rate, begin
                    for packet in aus.encode(chunk):
                        container.mux(packet)
                for packet in aus.encode():
                    container.mux(packet)
        part.replace(out)
        written.append(str(out))
    return written


CUE_WORDS, CUE_SECONDS, CUE_GAP = 7, 3.2, .6


def cues(words):
    """Caption cues from heard words [{text, start, end}]: at most CUE_WORDS words and CUE_SECONDS long, a new cue after a
    pause of CUE_GAP or after a full stop. Returns [(start, end, text)]."""
    rows, current = [], []
    for word in words:
        text = str(word.get('text') or '').strip()
        if not text:
            continue
        if current and (len(current) >= CUE_WORDS or word['start'] - current[-1]['end'] > CUE_GAP
                        or word['end'] - current[0]['start'] > CUE_SECONDS or current[-1]['text'].endswith(('.', '?', '!'))):
            rows.append(current)
            current = []
        current.append(dict(word, text=text))
    if current:
        rows.append(current)
    return [(row[0]['start'], row[-1]['end'], ' '.join(w['text'] for w in row)) for row in rows]


def srt(rows):
    def stamp(seconds):
        ms = max(0, round(seconds * 1000))
        return '%02d:%02d:%02d,%03d' % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)
    return ''.join('%d\n%s --> %s\n%s\n\n' % (i, stamp(a), stamp(b), text) for i, (a, b, text) in enumerate(rows, 1))


def extras(video, folder, stem, words):
    """The captions (<stem>.srt, from the heard words) and a thumbnail (<stem>-thumbnail.jpg: the sharpest frame of the
    film's first half, past its opening). Returns the paths written; either is left out when it cannot be made."""
    folder = Path(folder)
    written = []
    rows = cues(words or [])
    if rows:
        path = folder / ('%s.srt' % stem)
        path.write_text(srt(rows), encoding='utf-8')
        written.append(str(path))
    try:
        import tempfile
        from PIL import Image
        from .agent.media import sharpest_frames
        with tempfile.TemporaryDirectory() as scratch:
            png = Path(scratch) / 'frame.png'
            found = sharpest_frames(video, [png, Path(scratch) / 'late.png'], edge=.15)
            if found and found[0]:
                path = folder / ('%s-thumbnail.jpg' % stem)
                Image.open(png).convert('RGB').save(path, 'JPEG', quality=92)
                written.append(str(path))
    except Exception:   # noqa: BLE001 - the videos are the pack; a thumbnail is extra
        pass
    return written


def export_take(output_root, input_root, identity, brand=None, choices=None):
    """The pack for a saved take in <output>/finished/pack/; with a brand preset each shape is finished with it
    (look, end card fitted to the shape, music and loudness). choices: the film's captions, reveal, app_line and
    lines (finish.finish), so every shape matches the finished film."""
    from .activity import track
    with track('export', 'Export sizes · ' + identity) as progress:
        return _export_take(output_root, input_root, identity, brand, progress, choices or {})


def pack_choices(body):
    """The captions and end card choices of a pack request, checked: unknown values are left out."""
    from .card_motion import REVEALS
    from .film_captions import STYLES
    found = {}
    if body.get('captions') in STYLES + ('off',):
        found['captions'] = body['captions']
    if body.get('reveal') in REVEALS:
        found['reveal'] = body['reveal']
    if isinstance(body.get('app_line'), str):
        found['app_line'] = body['app_line'][:60]
    lines = body.get('lines')
    if isinstance(lines, list) and found.get('captions') not in (None, 'off'):
        found['lines'] = [line[:2000] for line in lines[:200] if isinstance(line, str)]
    return found


def _export_take(output_root, input_root, identity, brand, progress, choices):
    import shutil
    import tempfile
    from .report_card import take_folder
    video = take_folder(output_root, identity) / 'video.mp4'
    pack = Path(output_root) / 'finished' / 'pack'
    stem = identity.replace('/', '-')
    from .report_card import speech
    from .subtitle_ears import decode_mono
    try:
        words = speech.heard_words(decode_mono(video))
    except Exception:   # no speech checker or no sound: no captions, and the card goes 2.5 s before the end
        words = []
    pack.mkdir(parents=True, exist_ok=True)
    more = extras(video, pack, stem, words)
    if not brand:
        return dict(videos=export(video, pack, stem=stem), files=more)
    from .finish import brand as load_brand, finish, take_saturation
    folder, preset = load_brand(input_root, brand)
    saturation = take_saturation(video, preset)   # measured once on the take, the same grade for every shape
    raw = Path(tempfile.mkdtemp(prefix='eclipse-pack-'))
    try:
        videos = []
        shaped_all = export(video, raw, stem=stem)
        progress(.4)
        for index, shaped in enumerate(shaped_all):
            out = pack / Path(shaped).name.replace(stem, '%s-%s' % (stem, brand), 1)
            finish(shaped, out, folder, preset, words, saturation=saturation, **choices)
            videos.append(str(out))
            progress(.4 + .6 * (index + 1) / len(shaped_all))
        return dict(videos=videos, files=more)
    finally:
        shutil.rmtree(raw, ignore_errors=True)


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_export_pack', False):
        return
    server._freevideo_export_pack = True

    @server.routes.post('/freevideo/export-pack')
    async def export_route(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            result = await asyncio.to_thread(export_take, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('id'), body.get('brand') or None, pack_choices(body))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except OSError as error:
            return web.json_response(dict(error='Could not export: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
