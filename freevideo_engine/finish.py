"""Brand finisher (fork addition, plan step 4.1): a take finished with a brand preset, inside Eclipse.

A preset is a folder under <input>/eclipse-brands/<name>/ with brand.json and its files:
  {"card": "card.png",                      full-frame RGBA end card, faded and risen in
   "logo": {"frames": ["f00.png", ...], "frame_seconds": 0.12, "x": 300, "y": 1090, "width": 480, "mask": "mask.png"},   optional
   "music": "music.flac", "music_start": 6.0, optional
   "saturation": 0.82, "sharpen": 0.6, "grain": 5,  the look (Style D: unsharp 0.6, grain 5)
   "skin_reference": 120.5, "skin_ratio": 0.83,      optional (plan 4.2): saturation chosen per take so the skin inside
                                                     face boxes lands at reference x ratio (HSV S 0-255, measured on
                                                     the launch film with skin_level); "saturation" is the fallback
   "neutral_skin": {"white_balance": 0.55, "skin_saturation": 0.815, "skin_shift": 3.75},   optional: partial white
                                                     balance from the non-skin mid-tones, the orange skin band
                                                     desaturated and nudged off orange (7 Sins pick, 29 Nov 2026)
   "compliance": "18+ only. Made with AI.",  optional line under the card
   "loudness": -14,
   "layers": [{"file": "tagline.png", "delay": 0.4}, ...],   optional: parts of the card as full-card pictures that
                                                     fade and rise in one after another over "card"; a logo may
                                                     carry "delay" too
   "outro": {"after": 1.8, "fade": 1.0, "hold": 4.0},   optional (true for these defaults): once the card is in, the
                                                     picture fades to black and the film ends on the card alone
   "shapes": [{"card": "card-wide.png", "logo": {..., "base": 1920}, "layers": [...], "outro": {...}}, ...]}   optional: the end card drawn again for
                                                     other picture shapes (wide, square). Each entry replaces "card"
                                                     and "logo" (no "logo": that shape has none); the finisher takes
                                                     the card whose shape is nearest the film's (card_for). A logo's
                                                     x, y and width are given on a card "base" pixels wide (1080).
The card starts 0.3 s after the last spoken word (so it never covers speech; the last frame is held when needed), else
2.5 s before the end. Music is
ducked under the voice, faded out over the last 2.5 s, and the mix is brought to the preset loudness.
"""
import json
from fractions import Fraction
import math
from pathlib import Path

CARD_DIM = .35       # the picture under the card darkens to 65 %
FADE = .6            # card and logo fade in over this long
RISE = 40            # the card rises this many pixels into place
DUCK, MUSIC = .22, .5
TAIL = 2.5
AFTER_SPEECH = .3
OUTRO_CLEAR = 1.   # seconds after the last heard word before an outro may fade the film's sound


def brand(input_root, name):
    folder = (Path(input_root) / 'eclipse-brands' / name).resolve()
    if not folder.is_relative_to((Path(input_root) / 'eclipse-brands').resolve()) or not (folder / 'brand.json').is_file():
        raise ValueError('Unknown brand preset: %s' % name)
    return folder, json.loads((folder / 'brand.json').read_text(encoding='utf-8'))


SKIN_LIMITS = (.6, 1.25)   # never grade a take further than this to reach the skin target
SKIN_FACE_PX = 80


def skin_patches(video, samples):
    """The middle of every face box of 80 px or more (where skin is, not hair or background), one frame per sample."""
    import av
    wanted = {}
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        for sample in samples:
            boxes = [f['box'] for f in sample['faces'] if f['box'][3] - f['box'][1] >= SKIN_FACE_PX]
            if boxes:
                wanted[round(sample['t'] * fps)] = boxes
        patches = []
        for index, frame in enumerate(container.decode(stream)):
            if index in wanted:
                image = frame.to_ndarray(format='rgb24')
                for x0, y0, x1, y1 in wanted[index]:
                    w, h = (x1 - x0) // 4, (y1 - y0) // 4
                    patch = image[max(0, int(y0 + h)):int(y1 - h), max(0, int(x0 + w)):int(x1 - w)]
                    if patch.size:
                        patches.append(patch)
    return patches


def skin_level(patches, saturation=1.):
    """Mean HSV saturation (0-255) of the skin patches after the look's saturation step."""
    import numpy as np
    if not patches:
        return 0.
    pixels = np.concatenate([p.reshape(-1, 3) for p in patches]).astype(np.float32)
    grey = pixels @ np.array([.299, .587, .114], np.float32)
    pixels = (grey[:, None] + (pixels - grey[:, None]) * saturation).clip(0, 255)
    top = pixels.max(axis=1)
    return float(np.mean(np.where(top > 0, (top - pixels.min(axis=1)) / np.maximum(top, 1e-6), 0)) * 255)


def skin_match(patches, target):
    """The saturation that brings the skin to `target`, within SKIN_LIMITS; None without skin to measure."""
    if not patches or skin_level(patches) <= 0:
        return None
    k = 1.
    for _ in range(4):   # HSV saturation is not quite linear in the look's chroma scale; a few steps settle it
        k = min(max(k * target / max(skin_level(patches, k), 1e-6), SKIN_LIMITS[0]), SKIN_LIMITS[1])
    return k


def take_saturation(video, preset):
    """Saturation for this take: matched on skin when the preset has a skin reference, else its fixed value."""
    fixed = float(preset.get('saturation', 1))
    if not preset.get('skin_reference'):
        return fixed
    from .report_card import Unavailable, run_faces
    try:
        samples = run_faces(video, [])['samples']
    except (Unavailable, OSError, ValueError):
        return fixed
    matched = skin_match(skin_patches(video, samples), float(preset['skin_reference']) * float(preset.get('skin_ratio', 1)))
    return fixed if matched is None else matched


OUTRO = dict(after=1.8, fade=1., hold=4.)   # an outro's defaults: the card is in, the picture fades, the card stays


def outro_of(preset):
    """The preset's outro as {after, fade, hold} seconds, or None: with one, the picture under the end card fades to
    black once the card is in and the film ends on the card alone for `hold` seconds."""
    value = preset.get('outro')
    if value is True:
        value = {}
    if not isinstance(value, dict):
        return None
    found = {}
    for key, default in OUTRO.items():
        number = value.get(key, default)
        found[key] = float(number) if isinstance(number, (int, float)) and not isinstance(number, bool) and 0 <= number <= 30 else default
    return found


def card_timing(words, duration, outro=None):
    """(card start, finished length): the card 0.3 s after the last spoken word (2.5 s before the end without speech),
    and the take's last frame held when the card needs more room than the take has left. With an outro the film runs
    on until the picture has faded and the card has been held."""
    start = words[-1]['end'] + AFTER_SPEECH if words else duration - TAIL
    if outro:
        # The outro fades the film's own sound with its picture, so it must not begin while someone may still be
        # speaking: the last word's heard end can be early by a few tenths of a second, and with no speech check
        # nothing says where speech ends. The fade waits OUTRO_CLEAR after the last heard word, or for the end of the
        # film when no words were heard, and never starts past the film's end.
        clear = min(duration, words[-1]['end'] + OUTRO_CLEAR) if words else duration
        start = max(start, clear - outro['after'])
        return start, max(duration, start + outro['after'] + outro['fade'] + outro['hold'])
    return start, max(duration, start + TAIL)


def look(frame, saturation, sharpen, grain, rng):
    """Saturation, unsharp mask and fresh grain on one RGB uint8 frame (the locked Style D look)."""
    import numpy as np
    from PIL import Image, ImageFilter
    image = frame.astype(np.float32)
    grey = image @ np.array([.299, .587, .114], np.float32)
    image = grey[..., None] + (image - grey[..., None]) * saturation
    image = np.asarray(Image.fromarray(image.clip(0, 255).astype(np.uint8)).filter(
        ImageFilter.UnsharpMask(radius=2, percent=int(sharpen * 100), threshold=0)), np.float32)
    if grain:
        # `rng` may be the frame's grain already drawn (finish draws it in frame order, then works on frames side by side).
        image += (rng if isinstance(rng, np.ndarray) else rng.normal(0, grain, image.shape[:2]))[..., None]
    return image.clip(0, 255).astype(np.uint8)


def neutral_skin(frame, white_balance, skin_saturation, skin_shift):
    """One RGB uint8 frame with more neutral skin: the white balance moved part of the way to grey, measured on the
    mid-tones that are not skin (the scene, not the faces); then the skin band (hue 5-45 degrees) takes less saturation
    and a little yellow out. Levels tried on 29 Nov 2026: light .25/.92/1.5, medium .45/.85/3, strong .65/.78/4.5
    (strong tips pink); Jason picked halfway between medium and strong."""
    import numpy as np
    x = frame.astype(np.float32) / 255
    weights = np.array([.299, .587, .114], np.float32)
    top, low = x.max(-1), x.min(-1)
    lum = x @ weights
    sat = (top - low) / np.maximum(top, 1e-6)
    span = np.maximum(top - low, 1e-6)
    r, g, b = x[..., 0], x[..., 1], x[..., 2]
    hue = np.where(top == r, ((g - b) / span) % 6, np.where(top == g, (b - r) / span + 2, (r - g) / span + 4)) * 60
    skin = (hue > 5) & (hue < 45) & (sat > .15) & (sat < .75) & (lum > .2) & (lum < .9)
    pick = ~skin & (lum > .15) & (lum < .8)
    if pick.sum() > 1000:
        mean = x[pick].mean(0)
        x = x * (1 + white_balance * (mean.mean() / np.maximum(mean, 1e-6) - 1))
    weight = np.clip(1 - np.abs(hue - 25) / 25, 0, 1) * skin
    grey = (x @ weights)[..., None]
    x = grey + (x - grey) * (1 - weight[..., None] * (1 - skin_saturation))
    x[..., 1] -= weight * skin_shift / 255
    x[..., 2] += weight * skin_shift / 510
    return (x.clip(0, 1) * 255).astype(np.uint8)


def _risen(layer, show):
    """(layer moved down by what is left of its rise, its fade 0-1, the rise in pixels) `show` seconds after it began."""
    import numpy as np
    rise = int(max(0., RISE - show * 70))
    if not rise:
        return layer, min(1., show / FADE), 0
    moved = np.zeros_like(layer)
    moved[:layer.shape[0] - rise] = layer[rise:]
    return moved, min(1., show / FADE), rise


def compose(frame, t, start, card, logo, logo_mask, layers=(), logo_delay=0., outro=None, motion=None):
    """The end card over one finished frame at time t (seconds). `layers` are (RGBA picture, delay in seconds) drawn
    over the card one after another, each fading and rising in on its own; `logo_delay` holds the logo back likewise.
    `motion` (card_motion.Motion): an animated reveal in place of the fade and rise, and the app line."""
    import numpy as np
    if t < start:
        return frame
    image = frame.astype(np.float32) * (1 - CARD_DIM * min(1., (t - start) / FADE))
    if outro and t > start + outro['after']:   # the picture goes to black under the card, which stays
        gone = min(1., (t - start - outro['after']) / outro['fade']) if outro['fade'] else 1.
        image *= 1 - gone * gone * (3 - 2 * gone)
    show = t - start - .15
    if show > 0 and motion is not None and motion.style != 'fade':
        return motion.draw(image, show).clip(0, 255).astype(np.uint8)
    if show > 0:
        layer, alpha, rise = _risen(card, show)
        a = layer[..., 3:4].astype(np.float32) / 255 * alpha
        image = image * (1 - a) + layer[..., :3].astype(np.float32) * a
        for picture, delay in layers:
            if show > delay:
                layer, fade, _ = _risen(picture, show - delay)
                a = layer[..., 3:4].astype(np.float32) / 255 * fade
                image = image * (1 - a) + layer[..., :3].astype(np.float32) * a
        if logo is not None and show > logo_delay:
            show -= logo_delay
            alpha, rise = min(1., show / FADE), int(max(0., RISE - show * 70))
            frames, seconds, x, y = logo
            art = frames[int(show / seconds) % len(frames)].astype(np.float32)
            glow = np.zeros_like(image)
            h, w = min(art.shape[0], glow.shape[0] - y - rise), min(art.shape[1], glow.shape[1] - x)
            glow[y + rise:y + rise + h, x:x + w] = art[:h, :w]
            if logo_mask is not None:
                glow *= logo_mask[..., None]
            glow *= alpha
            image = 255 - (255 - image) * (255 - glow) / 255     # screen blend, as the app draws its logo
        if motion is not None:
            image = motion.extras(image, t - start - .15)
    return image.clip(0, 255).astype(np.uint8)


def even_music(music, rate, window=2., most=9.):
    """The music with its loud and quiet stretches brought toward its middle level (at most `most` dB either way, eased
    over a second): a composed score that went quiet for whole shots read as the music dropping out (6 Dec 2026)."""
    import numpy as np
    n = music.shape[1]
    hop = max(1, int(rate * .5))
    if n < hop * 4:
        return music
    mono = music.mean(axis=0)
    size = int(window * rate)
    centres = np.arange(0, n, hop)
    levels = np.array([np.sqrt(np.mean(mono[max(0, c - size // 2):c + size // 2] ** 2) + 1e-12) for c in centres])
    heard = levels > 10 ** (-60 / 20)   # silence at the start or end is left silent
    if not heard.any():
        return music
    target = np.median(levels[heard])
    gain_db = np.where(heard, np.clip(20 * np.log10(target / levels), -most, most), 0.)
    for _ in range(2):   # eased: no pumping from one half second to the next
        gain_db = np.convolve(np.pad(gain_db, 1, mode='edge'), np.ones(3) / 3, mode='valid')
    gain = np.interp(np.arange(n), centres, 10 ** (gain_db / 20)).astype(np.float32)
    return (music * gain).astype(np.float32)


def mix(voice, music, rate, words, duration, loudness, fade=None):
    """Voice with the music ducked under each spoken word (0.4 s either side), music faded out at the end, both
    brought to `loudness` LUFS. Planar float32 [2, n]."""
    import numpy as np
    from .audio_loudness import integrated
    n = int(duration * rate)
    out = np.zeros((2, n), np.float32)
    if fade:   # (from, to) seconds: the take's own sound goes out with its picture
        voice = np.array(voice, np.float32, copy=True)
        a, b = max(0, int(fade[0] * rate)), max(0, int(fade[1] * rate))
        if a < voice.shape[1]:
            stop = min(b, voice.shape[1])
            if stop > a:
                voice[:, a:stop] *= np.linspace(1, 1 - (stop - a) / max(1, b - a), stop - a, dtype=np.float32)
            voice[:, stop:] = 0
    out[:, :min(n, voice.shape[1])] += voice[:, :n] * 1.4
    if music is not None:
        music = even_music(music[:, :n], rate)
        level = np.full(n, MUSIC, np.float32)
        for word in words:
            level[max(0, int((word['start'] - .4) * rate)):int((word['end'] + .4) * rate)] = DUCK
        tail = int(TAIL * rate)
        level[-tail:] *= np.linspace(1, 0, tail, dtype=np.float32)
        fade = min(n, int(.5 * rate))
        level[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
        out[:, :min(n, music.shape[1])] += music[:, :n] * level[:min(n, music.shape[1])]
    from .audio_loudness import Limiter
    for _ in range(2):   # the limiter takes a little off the loud parts; a second pass lands on the target
        now = integrated(out, rate)
        if math.isfinite(now):
            out *= 10 ** ((loudness - now) / 20)
        limiter = Limiter(-1., rate)          # true peak under -1 dBTP, as the editor's export does
        out = np.concatenate([limiter.push(out), limiter.flush()], axis=1).astype(np.float32)
    return out


def read_audio(path, rate, start=0.):
    """Stereo float32 [2, n] at `rate` from any file, from `start` seconds."""
    import av
    import numpy as np
    pieces = []
    with av.open(str(path)) as container:
        stream = next((s for s in container.streams if s.type == 'audio'), None)
        if stream is None:
            return np.zeros((2, 0), np.float32)
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=rate)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                pieces.append(out.to_ndarray())
    data = np.concatenate(pieces, axis=1) if pieces else np.zeros((2, 0), np.float32)
    return data[:, int(start * rate):]


def _held(video, total):
    """`total` RGB frames of a video, one at a time; past its end the last frame is repeated."""
    import av
    last, given = None, 0
    with av.open(str(video)) as container:
        for frame in container.decode(container.streams.video[0]):
            if given == total:
                return
            last = frame.to_ndarray(format='rgb24')
            given += 1
            yield last
    while last is not None and given < total:
        given += 1
        yield last


MAX_RATE, BUFFER = '16M', '32M'   # finished-film bitrate cap (libx264 VBV)


def screen_spans(video):
    """(start, end) seconds of the app screens laid over a joined film, from the sequence manifest beside it
    (jobs_media writes video.json), so captions can keep clear of the phone; none when there is no manifest."""
    try:
        rows = json.loads(Path(video).with_suffix('.json').read_text(encoding='utf-8')).get('overlays') or []
        return [(float(r['start']), float(r['start']) + float(r['seconds'])) for r in rows
                if r.get('kind') == 'screen' and not r.get('skipped') and float(r.get('seconds') or 0) > 0]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def finish(video, out, folder, preset, words, seed=0, saturation=None, captions=None, reveal=None, app_line=None, lines=None):
    """Writes the finished take to `out`; returns (card start in seconds, saturation used).
    captions, reveal, app_line: the film's own choices (screenplay caption_style, end_card_motion, app_line) over the
    brand's; lines: the script's spoken lines, so the captions use its wording."""
    import av
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    rng = np.random.default_rng(seed)
    if saturation is None:
        saturation = take_saturation(video, preset)
    # Counted first and then read one frame at a time: a whole film held in memory at once (about 6 MB a frame at
    # 1080p, 9 GB a minute) stopped the finisher on anything much longer than a single take.
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        width, height = stream.width, stream.height
        count = sum(1 for _ in container.decode(stream))
    if not count:
        raise ValueError('The video has no frames.')
    # The card is scaled to fit inside the frame, never cropped (other shapes than the card's own keep its small print).
    preset = card_for(preset, folder, width, height)[0]
    outro = outro_of(preset)
    start, duration = card_timing(words, count / fps, outro)
    total = max(count, round(duration * fps))   # the last frame is held under the card when the take is shorter
    design = Image.open(folder / preset['card']).convert('RGBA')
    fit = min(width / design.width, height / design.height)
    cw, ch = round(design.width * fit), round(design.height * fit)
    ox, oy = (width - cw) // 2, (height - ch) // 2
    card = Image.new('RGBA', (width, height))
    card.paste(design.resize((cw, ch), Image.LANCZOS), (ox, oy))
    card = _to_edges(card, ox, oy, cw, ch)
    compliance_top = None
    if preset.get('compliance'):
        draw = ImageDraw.Draw(card)
        try:
            font = ImageFont.truetype('arial.ttf', max(14, height // 64))
        except OSError:
            try:   # no Arial (Linux, macOS): Eclipse's own sans rather than a tiny bitmap font
                from .film_captions import FONT
                font = ImageFont.truetype(str(FONT), max(14, height // 64))
            except OSError:
                font = ImageFont.load_default()
        text = preset['compliance']
        box = draw.textbbox((0, 0), text, font=font)
        compliance_top = height - box[3] - height // 40
        draw.text(((width - box[2]) // 2, compliance_top), text, font=font, fill=(255, 255, 255, 220))
    card = np.asarray(card)
    # Layers: parts of the card as full-card pictures that come in one after another ({"file", "delay" seconds}).
    layers = []
    for row in preset.get('layers') or ():
        if isinstance(row, dict) and isinstance(row.get('file'), str):
            placed = Image.new('RGBA', (width, height))
            placed.paste(Image.open(folder / row['file']).convert('RGBA').resize((cw, ch), Image.LANCZOS), (ox, oy))
            layers.append((np.asarray(placed), max(0., float(row.get('delay') or 0))))
    logo = mask = None
    if preset.get('logo'):
        spec = preset['logo']
        scale = fit * design.width / float(spec.get('base') or 1080)   # logo x/y are given on a 1080-wide card
        art = []
        for name in spec['frames']:
            frame = Image.open(folder / name).convert('RGB')
            # "width" is the logo's size on the 1080-wide card; the frames may be drawn larger than that (7 Sins' are 760
            # wide for a 480 spot, so unscaled the mask cut off the 7).
            w = spec.get('width', frame.width) * scale
            art.append(np.asarray(frame.resize((round(w), round(frame.height * w / frame.width)), Image.LANCZOS)))
        logo = (art, float(spec.get('frame_seconds', .12)), ox + round(spec.get('x', 0) * scale), oy + round(spec.get('y', 0) * scale))
        if spec.get('mask'):
            shaped = Image.new('L', (width, height))
            shaped.paste(Image.open(folder / spec['mask']).convert('L').resize((cw, ch)), (ox, oy))
            mask = np.asarray(shaped, np.float32) / 255
    from . import card_motion, film_captions
    style, line = card_motion.reveal_of(preset, reveal), card_motion.app_line_of(preset, app_line)
    caption_style = film_captions.style_of(preset, captions)
    accent = film_captions.accent_of(folder, preset) if (caption_style or line) else None
    own = preset.get('captions') if isinstance(preset.get('captions'), dict) else {}
    brand_font = folder / own['font'] if isinstance(own.get('font'), str) and (folder / own['font']).resolve().is_relative_to(folder.resolve()) else None
    drawn = card
    if style != 'fade' and layers:
        # A reveal finds the card's lines in one picture: a card whose lettering comes as layers (the 7 Sins wide card
        # keeps its headline, offer and "coming soon" in three) is put together first, or those lines would be lost.
        drawn = card.astype(np.float32)
        for picture, _ in layers:
            a = picture[..., 3:4].astype(np.float32) / 255
            rgb = drawn[..., :3] * drawn[..., 3:4] / 255 * (1 - a) + picture[..., :3] * a
            alpha = drawn[..., 3:4] / 255 * (1 - a) + a
            drawn = np.concatenate([rgb / np.maximum(alpha, 1e-6), alpha * 255], -1)
        drawn = drawn.clip(0, 255).astype(np.uint8)
    motion = card_motion.Motion(drawn, style, logo, mask, float((preset.get('logo') or {}).get('delay') or 0), line, accent,
                                brand_font, compliance_top) if (style != 'fade' or line) else None
    subtitles = film_captions.Captions(film_captions.with_script(words, lines), width, height, caption_style, accent,
                                       brand_font, own.get('upper'), until=start,
                                       gradient=film_captions.gradient_of(preset),
                                       screens=screen_spans(video)) if caption_style and words else None
    rate = 48000
    voice = read_audio(video, rate)
    music = read_audio(folder / preset['music'], rate, float(preset.get('music_start', 0))) if preset.get('music') else None
    audio = mix(voice, music, rate, words, duration, float(preset.get('loudness', -14)),
                (start + outro['after'], start + outro['after'] + outro['fade']) if outro else None)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    neutral = preset.get('neutral_skin') if isinstance(preset.get('neutral_skin'), dict) else None
    part = out.with_name(out.stem + '.part.mp4')
    with av.open(str(part), 'w') as container:
        vs = container.add_stream('libx264', rate=round(fps))
        vs.width, vs.height, vs.pix_fmt = width, height, 'yuv420p'
        # The film's last save. The grain made CRF alone reach ~35 Mbit/s (179 MB for a 41 s promo, 6 Dec 2026); the cap
        # keeps it a sensible file without visible change, and platforms re-encode anyway.
        vs.options = {'crf': '17', 'preset': 'medium', 'maxrate': MAX_RATE, 'bufsize': BUFFER}
        aus = container.add_stream('aac', rate=rate)
        aus.layout = 'stereo'
        grain = float(preset.get('grain', 0))

        def one(index, frame, noise):
            if neutral:
                frame = neutral_skin(frame, float(neutral.get('white_balance', 0)), float(neutral.get('skin_saturation', 1)),
                                     float(neutral.get('skin_shift', 0)))
            frame = look(frame, saturation, float(preset.get('sharpen', 0)), grain, noise if grain else rng)
            if subtitles is not None:   # after the look, so no grain or sharpening lands on the lettering
                frame = subtitles.over(frame, index / fps)
            return compose(frame, index / fps, start, card, logo, mask, layers,
                           float((preset.get('logo') or {}).get('delay') or 0), outro, motion)

        # Frames are worked on several at a time and written in order: one at a time a 35 s film took about five
        # minutes, long enough to look stuck. The grain is drawn here, in frame order, so the picture is the same as before.
        import os
        from collections import deque
        from concurrent.futures import ThreadPoolExecutor
        workers = max(1, min(8, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(workers) as pool:
            waiting = deque()

            def write(result):
                for packet in vs.encode(av.VideoFrame.from_ndarray(result, format='rgb24')):
                    container.mux(packet)
            for index, frame in enumerate(_held(video, total)):
                noise = rng.normal(0, grain, frame.shape[:2]) if grain else None
                waiting.append(pool.submit(one, index, frame, noise))
                if len(waiting) >= workers * 2:
                    write(waiting.popleft().result())
            while waiting:
                write(waiting.popleft().result())
        for packet in vs.encode():
            container.mux(packet)
        step = 1024
        for begin in range(0, audio.shape[1], step):
            chunk = av.AudioFrame.from_ndarray(np.ascontiguousarray(audio[:, begin:begin + step]), format='fltp', layout='stereo')
            # Timed from sample 0: without a time the encoder's priming frame (1,024 samples, 21 ms) is written as
            # sound, and the whole track plays that much late against the picture.
            chunk.sample_rate, chunk.pts, chunk.time_base = rate, begin, Fraction(1, rate)
            for packet in aus.encode(chunk):
                container.mux(packet)
        for packet in aus.encode():
            container.mux(packet)
    part.replace(out)
    return start, saturation


def _shape(folder, name):
    """Width over height of a card picture, or None when it cannot be read."""
    from PIL import Image
    try:
        with Image.open(Path(folder) / name) as image:
            return image.width / image.height
    except (OSError, TypeError, ValueError, ZeroDivisionError):
        return None


def card_for(preset, folder, width, height):
    """(preset, miss): the preset with the end card nearest the picture's shape put in place of "card" and "logo"
    (the preset's own card is one of the candidates), and how far that card's shape is from the picture's (0 the same
    shape, log 2 of the ratio: 1.66 for a 9:16 card on a 16:9 film)."""
    wanted = width / height
    rows = [dict(card=preset.get('card'), logo=preset.get('logo'))]
    rows += [row for row in preset.get('shapes') or () if isinstance(row, dict) and isinstance(row.get('card'), str)]
    best, miss = None, None
    for row in rows:
        ratio = _shape(folder, row['card']) if isinstance(row.get('card'), str) else None
        if ratio is None:
            continue
        away = abs(math.log2(ratio / wanted))
        if miss is None or away < miss - 1e-9:
            best, miss = row, away
    if best is None or best is rows[0]:
        return preset, miss
    chosen = {key: value for key, value in preset.items() if key not in ('logo', 'layers', 'outro')}
    if best.get('outro'):
        chosen['outro'] = best['outro']
    chosen['card'] = best['card']
    if best.get('layers'):
        chosen['layers'] = best['layers']
    if best.get('logo'):
        chosen['logo'] = best['logo']
    return chosen, miss


CARD_MISS = .5   # an end card this far (log 2) from the film's shape is shown clearly smaller: 4:5 on 9:16 is 0.51


def card_fits(input_root, name, aspect):
    """False when the brand has no end card near a film of `aspect` ("16:9"), so the card will be shown shrunk; True
    when one fits or it cannot be told."""
    try:
        w, h = (int(part) for part in str(aspect).split(':'))
        folder, preset = brand(input_root, name)
        miss = card_for(preset, folder, w, h)[1]
    except Exception:  # noqa: BLE001 - unknown is not a warning
        return True
    return miss is None or miss < CARD_MISS


EDGE_FILL = .06   # of the frame: a card this close to the picture's shape has its edges drawn out to fill the frame


def _to_edges(card, ox, oy, cw, ch):
    """A card that almost fills the frame (a 16:9 card on a 1344x768 picture leaves a few pixels) has its outer rows
    and columns repeated to the frame's edges, so its backdrop does not stop in a visible line. A card far from the
    picture's shape is left as placed."""
    import numpy as np
    from PIL import Image
    width, height = card.size
    if (ox == 0 and oy == 0 and cw == width and ch == height) or ox > EDGE_FILL * width or oy > EDGE_FILL * height:
        return card
    pixels = np.array(card)
    pixels[:oy] = pixels[oy:oy + 1]
    pixels[oy + ch:] = pixels[oy + ch - 1:oy + ch]
    pixels[:, :ox] = pixels[:, ox:ox + 1]
    pixels[:, ox + cw:] = pixels[:, ox + cw - 1:ox + cw]
    return Image.fromarray(pixels, 'RGBA')


def brands(input_root):
    root = Path(input_root) / 'eclipse-brands'
    found = []
    for path in sorted(root.glob('*/brand.json')) if root.is_dir() else ():
        try:
            # The picture that stands for the brand on a surface (Pin a graphic): its logo frame, else its end card.
            logo = next((f'eclipse-brands/{path.parent.name}/{n}' for n in ('f00.png', 'logo.png', 'card.png') if (path.parent / n).is_file()), None)
            found.append(dict(id=path.parent.name, name=json.loads(path.read_text(encoding='utf-8')).get('name') or path.parent.name, logo=logo))
        except (OSError, ValueError):
            continue
    return found


MUSIC_TYPES = ('.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg')
MAX_UPLOAD = 200 * 1024 * 1024


def make_brand(input_root, name, card, wide=None, music=None, music_ext='', line='', look=True):
    """A new brand preset made in the page: an end card picture (any shape; scaled to fit), an optional second card
    for the other shape, optional music and an optional small line under the card. The look is Eclipse's usual one
    (clean and modern: saturation 1, no sharpen, no grain) unless look is False. Returns its {id, name}."""
    import io
    import re
    from PIL import Image
    name = ' '.join(str(name or '').split())[:60]
    if not name:
        raise ValueError('Give the brand a name')
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'brand'
    root = Path(input_root) / 'eclipse-brands'
    folder, number = root / slug, 2
    while folder.exists():
        folder, number = root / ('%s-%d' % (slug, number)), number + 1

    def picture(data, label):
        if not data or len(data) > MAX_UPLOAD:
            raise ValueError('Choose the %s picture' % label)
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as error:
            raise ValueError('The %s is not a picture Eclipse can read' % label) from error
        if min(image.size) < 64:
            raise ValueError('The %s picture is too small' % label)
        return image.convert('RGBA')

    first = picture(card, 'end card')
    second = picture(wide, 'second end card') if wide else None
    ext = str(music_ext or '').lower()
    if music and (ext not in MUSIC_TYPES or len(music) > MAX_UPLOAD):
        raise ValueError('The music must be an MP3, WAV, FLAC, M4A, AAC or OGG file')
    preset = dict(name=name, card='card.png', loudness=-14, outro=True)
    if look:
        preset.update(saturation=1.0, sharpen=0, grain=0)
    line = ' '.join(str(line or '').split())[:120]
    if line:
        preset['compliance'] = line
    folder.mkdir(parents=True)
    first.save(folder / 'card.png')
    if second is not None:
        second.save(folder / 'card-2.png')
        preset['shapes'] = [dict(card='card-2.png')]
    if music:
        (folder / ('music' + ext)).write_bytes(music)
        preset['music'] = 'music' + ext
    (folder / 'brand.json').write_text(json.dumps(preset, indent=2), encoding='utf-8')
    return dict(id=folder.name, name=name)


def remove_brand(input_root, name):
    """Moves a brand preset out of the list into <input>/eclipse-brands-removed/ (kept, so it can be put back by hand)."""
    import time
    folder, _ = brand(input_root, name)
    away = Path(input_root) / 'eclipse-brands-removed'
    away.mkdir(parents=True, exist_ok=True)
    target = away / ('%s-%s' % (folder.name, time.strftime('%Y%m%d-%H%M%S')))
    folder.rename(target)
    return dict(id=folder.name, kept=str(target))


def finish_take(output_root, input_root, identity, name, music=None, **choices):
    """Finishes a saved take with a brand preset into <output>/finished/; returns the file and the card start.
    music: a sound file (such as the film's own score) played under the film in place of the preset's music.
    choices: captions, reveal, app_line, lines (see finish)."""
    from .activity import track
    with track('finish', 'Brand finish · ' + str(identity)):
        return _finish_take(output_root, input_root, identity, name, music, **choices)


def _finish_take(output_root, input_root, identity, name, music=None, **choices):
    from .report_card import take_folder, speech
    from .subtitle_ears import decode_mono
    folder, preset = brand(input_root, name)
    if music:
        preset = dict(preset, music=str(Path(music).resolve()), music_start=0)
    video = take_folder(output_root, identity) / 'video.mp4'
    try:
        words = speech.heard_words(decode_mono(video))
    except Exception:   # no speech checker or no sound: the card goes 2.5 s before the end
        words = []
    out = Path(output_root) / 'finished' / ('%s-%s-%s.mp4' % (identity.replace('/', '-'), name, words and 'speech' or 'quiet'))
    start, saturation = finish(video, out, folder, preset, words, **choices)
    return dict(video=str(out), card_start=round(start, 2), saturation=round(saturation, 3),
                words=' '.join(w['text'] for w in words))


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_finish', False):
        return
    server._freevideo_finish = True

    @server.routes.get('/freevideo/brands')
    async def list_brands(request):
        return web.json_response(await asyncio.to_thread(brands, folder_paths.get_input_directory()), headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/brands')
    async def make_brand_route(request):
        # A brand made from the Finish and share card: multipart with name, card, wide (optional), music (optional), line.
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        fields, files = {}, {}
        try:
            reader = await request.multipart()
            async for part in reader:
                if part.filename is not None:
                    data = await part.read(decode=False)
                    if len(data) > MAX_UPLOAD:
                        raise ValueError('That file is too large')
                    files[part.name] = (data, Path(part.filename).suffix)
                else:
                    fields[part.name] = (await part.text())[:500]
            result = await asyncio.to_thread(
                make_brand, folder_paths.get_input_directory(), fields.get('name'), (files.get('card') or (None,))[0],
                (files.get('wide') or (None,))[0], (files.get('music') or (None,))[0], (files.get('music') or (None, ''))[1],
                fields.get('line', ''), fields.get('look', '1') != '0')
        except ValueError as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error='Could not save the brand: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/brands/remove')
    async def remove_brand_route(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            result = await asyncio.to_thread(remove_brand, folder_paths.get_input_directory(), str(body.get('id') or ''))
        except (ValueError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error='Could not remove the brand: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/finish')
    async def finish_route(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            result = await asyncio.to_thread(finish_take, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('id'), body.get('brand'))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except OSError as error:
            return web.json_response(dict(error='Could not finish the take: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
