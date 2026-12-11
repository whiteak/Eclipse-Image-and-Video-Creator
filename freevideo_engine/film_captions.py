"""Word-by-word captions drawn on a finished film (9 Dec 2026): most social video is watched muted.

Opt-in. A film asks for them with screenplay "caption_style" (or a brand turns them on with brand.json "captions":
{"style": ...}); every film made before stays as it was. The words are timed by the speech checker; when the film's
script is known its own wording is used (spelling, names, "Seven Sins Entertainment"), placed on the heard times.

Styles (all a few words at a time, low in the frame, above where phone apps put their buttons):
  highlight  the words in white, the word being said in the brand's colour with a small lift
  box        capitals, the word being said on a rounded block of the brand's colour
  single     one word at a time, large capitals, each popping in

brand.json may carry {"captions": {"style": "box", "accent": "#ff3fa4", "gradient": ["#fb3d96", "#9713a2"],
"font": "MyFont.ttf", "upper": false}} (gradient: the said word in highlight style lettered in it, left to right):
accent defaults to the strongest colour of the brand's card and logo, font to Eclipse's own sans (SIL OFL, free for
commercial use; a brand font must be one the brand may use in videos it sells).
"""
from difflib import SequenceMatcher
from functools import lru_cache
import re
import threading
from pathlib import Path

STYLES = ('highlight', 'box', 'single')
FONT = Path(__file__).resolve().parents[1] / 'web' / 'fonts' / 'FreeVideoSansSC-Bold.woff2'
FALLBACK_ACCENT = (255, 214, 10)
CHUNK_WORDS, CHUNK_GAP, HOLD = 3, .5, .35
LEAD = .04          # a chunk shows this long before its first word is heard
POP = .12           # the said word's lift eases in over this long
_STRIP = re.compile(r'^[^\w\'’]+|[^\w\'’?!]+$')


def style_of(preset, asked=None):
    """The caption style for a film: the screenplay's (asked: a style name, or "off"/False to have none), else the
    brand's own; None for no captions."""
    if asked is False or asked == 'off':
        return None
    if asked in STYLES:
        return asked
    if asked is True:
        own = ((preset or {}).get('captions') or {}).get('style') if isinstance((preset or {}).get('captions'), dict) else None
        return own if own in STYLES else STYLES[0]
    own = (preset or {}).get('captions')
    if isinstance(own, dict) and own.get('style') in STYLES:
        return own['style']
    return None


def _norm(text):
    return re.sub(r'[^a-z0-9]', '', str(text).lower().replace('’', "'"))


def script_words(lines):
    """The script's spoken words in order, from its lines ("Booked. I'll take care of the rest.")."""
    words = []
    for line in lines or ():
        if isinstance(line, str):
            words += [w for w in line.split() if _norm(w)]
    return words


def with_script(heard, lines):
    """The heard words [{text, start, end}] in the script's own wording where the two agree: matched words take the
    script's spelling; a script word the hearing missed is placed between its neighbours; words heard but not in the
    script (an ad-lib) stay as heard. Without lines, or when under half the words match, the heard words as they are."""
    written = script_words(lines)
    if not written or not heard:
        return list(heard or ())
    said = [w for w in heard if _norm(w.get('text'))]
    matcher = SequenceMatcher(None, [_norm(w['text']) for w in said], [_norm(w) for w in written], autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    if matched < len(written) / 2:
        return list(heard)
    out = []
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == 'equal':
            out += [dict(said[a0 + k], text=written[b0 + k]) for k in range(a1 - a0)]
        elif tag == 'replace':
            # Heard as something else ("7" for "Seven", "sins" for "Sins"): the script's words share the heard span.
            start, end = said[a0]['start'], said[a1 - 1]['end']
            step = (end - start) / (b1 - b0)
            out += [dict(text=written[b0 + k], start=start + k * step, end=start + (k + 1) * step) for k in range(b1 - b0)]
        elif tag == 'delete':
            out += said[a0:a1]
        else:   # insert: the hearing missed it; squeezed in just after the word before
            at = out[-1]['end'] if out else (said[a0]['start'] if a0 < len(said) else 0.)
            out += [dict(text=written[b0 + k], start=at + k * .01, end=at + (k + 1) * .01) for k in range(b1 - b0)]
    return out


def chunks(words, style, until=None):
    """[(start, end, [(text, start, end), ...])]: the words grouped as they will be shown; nothing from `until` on."""
    rows, current = [], []
    size = 1 if style == 'single' else CHUNK_WORDS
    for word in words:
        text = _STRIP.sub('', str(word.get('text') or '').strip())
        if not text or (until is not None and word['start'] >= until):
            continue
        if current and (len(current) >= size or word['start'] - current[-1][2] > CHUNK_GAP
                        or str(current[-1][3]).rstrip().endswith(('.', '?', '!', ','))):
            rows.append(current)
            current = []
        current.append((text, float(word['start']), float(word['end']), word.get('text')))
    if current:
        rows.append(current)
    shown = []
    for i, row in enumerate(rows):
        start = max(0., row[0][1] - LEAD)
        end = row[-1][2] + HOLD
        if i + 1 < len(rows):
            end = min(end, max(row[-1][2], rows[i + 1][0][1] - LEAD))
        if until is not None:
            end = min(end, until)
        if end > start:
            shown.append((start, end, [(text, a, b) for text, a, b, _ in row]))
    return shown


def accent_of(folder, preset):
    """The brand's colour for the said word: captions.accent ("#rrggbb"), else the most common strong colour of its
    card and logo, else a warm yellow."""
    own = (preset.get('captions') or {}).get('accent') if isinstance(preset.get('captions'), dict) else None
    if isinstance(own, str) and re.fullmatch(r'#?[0-9a-fA-F]{6}', own.strip()):
        value = own.strip().lstrip('#')
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    import numpy as np
    from PIL import Image
    names = [preset.get('card')] + list(((preset.get('logo') or {}).get('frames') or [])[:1])
    pixels = []
    for name in names:
        try:
            image = Image.open(Path(folder) / name).convert('RGBA')
        except (OSError, TypeError, ValueError):
            continue
        image.thumbnail((240, 240))
        data = np.asarray(image, np.float32).reshape(-1, 4)
        pixels.append(data[data[:, 3] > 128, :3])
    if not pixels:
        return FALLBACK_ACCENT
    rgb = np.concatenate(pixels) / 255
    top, low = rgb.max(1), rgb.min(1)
    strong = (top > .55) & ((top - low) / np.maximum(top, 1e-6) > .45)
    if strong.sum() < 20:
        return FALLBACK_ACCENT
    picked = rgb[strong]
    r, g, b = picked.T
    span = np.maximum(picked.max(1) - picked.min(1), 1e-6)
    mx = picked.max(1)
    hue = np.where(mx == r, ((g - b) / span) % 6, np.where(mx == g, (b - r) / span + 2, (r - g) / span + 4)) * 60
    counts = np.bincount((hue // 15).astype(int) % 24, minlength=24)
    best = int(counts.argmax())
    group = picked[(hue // 15).astype(int) % 24 == best]
    colour = np.median(group, axis=0)
    colour = colour / max(colour.max(), 1e-6)   # as bright as the colour goes, so it reads over any picture
    return tuple(int(round(v * 255)) for v in colour)


def gradient_of(preset):
    """The brand's caption gradient as RGB stops (captions.gradient: ["#fb3d96", "#9713a2"], 2 to 4 colours), else []."""
    own = preset.get('captions') if isinstance(preset.get('captions'), dict) else {}
    stops = own.get('gradient')
    if not isinstance(stops, list) or not 2 <= len(stops) <= 4:
        return []
    found = []
    for stop in stops:
        if not isinstance(stop, str) or not re.fullmatch(r'#?[0-9a-fA-F]{6}', stop.strip()):
            return []
        value = stop.strip().lstrip('#')
        found.append(tuple(int(value[i:i + 2], 16) for i in (0, 2, 4)))
    return found


@lru_cache(maxsize=8)
def _font(path, size):
    from PIL import ImageFont
    return ImageFont.truetype(str(path), size)


class Captions:
    """Draws the captions on finished frames: over(frame, t) for an RGB uint8 frame at t seconds. Safe to call from
    several threads at once (word pictures are made once and kept)."""

    def __init__(self, words, width, height, style, accent=FALLBACK_ACCENT, font=None, upper=None, until=None, gradient=None,
                 screens=()):
        self.style, self.width, self.height = style, width, height
        # (start, end) seconds where an app screen's phone sits in the middle of the frame: captions move clear of it.
        self.screens = [(float(a), float(b)) for a, b in screens or ()]
        self.accent = tuple(accent)
        self.gradient = [tuple(c) for c in gradient or ()]
        self.upper = style in ('box', 'single') if upper is None else bool(upper)
        self.rows = chunks(words, style, until)
        tall = height > width * 1.2
        side = min(width, height)
        self.size = max(16, round(side * (.105 if style == 'single' else .068 if tall else .062)))
        # Low in the frame but clear of the buttons phone apps lay over the bottom of a tall video.
        self.base_y = round(height * (.70 if tall else .80 if width > height * 1.2 else .74))
        self.font_path = str(font) if font and Path(font).is_file() else str(FONT)
        self._sprites, self._lock = {}, threading.Lock()
        self._layouts = [self._layout(row[2]) for row in self.rows]
        # Beside the phone (phone_frame: ~.86 of the height, about a quarter of a wide frame across, centred): a wide
        # film puts the words in the free band left of it; a tall one under it, where only ~a tenth of the height is free.
        # shortcut: assumes phone_frame's centred flat phone sizes, update if the phone layout changes.
        aside = (self.width * .19, self.width * .30, self.base_y) if not tall else (self.width / 2, self.width * .86, round(height * .945))
        self._asides = [self._layout(row[2], *aside) for row in self.rows] if self.screens else self._layouts

    def _text(self, text):
        return text.upper() if self.upper else text

    def _layout(self, row, centre=None, limit=None, base_y=None):
        """The words of one chunk placed on one or two lines centred on `centre`: [(text, start, end, x, y)]."""
        font = _font(self.font_path, self.size)
        space = self.size * (.36 if self.style == 'box' else .32)
        widths = [font.getlength(self._text(text)) for text, _, _ in row]
        centre = self.width / 2 if centre is None else centre
        limit = self.width * .86 if limit is None else limit
        base_y = self.base_y if base_y is None else base_y
        lines, current, used = [], [], 0.
        for index, w in enumerate(widths):
            if current and used + space + w > limit:
                lines.append(current)
                current, used = [], 0.
            used += (space if current else 0) + w
            current.append(index)
        if current:
            lines.append(current)
        line_height = round(self.size * 1.28)
        top = base_y - (len(lines) - 1) * line_height
        placed = []
        for n, line in enumerate(lines):
            total = sum(widths[i] for i in line) + space * (len(line) - 1)
            x = centre - total / 2
            for i in line:
                text, a, b = row[i]
                placed.append((text, a, b, round(x), top + n * line_height))
                x += widths[i] + space
        return placed

    def _sprite(self, text, said, scale):
        """(RGBA array, x offset, y offset) of one word: white or the accent, a soft shadow and a thin dark edge so it
        reads on any picture; in box style the said word sits on a rounded block of the accent."""
        key = (text, said, scale)
        found = self._sprites.get(key)
        if found is not None:
            return found
        import numpy as np
        from PIL import Image, ImageDraw, ImageFilter
        size = max(8, round(self.size * scale))
        font = _font(self.font_path, size)
        shown = self._text(text)
        left, top, right, bottom = font.getbbox(shown)
        pad = round(size * .45)
        w, h = int(right - left + pad * 2), int(size * 1.25 + pad * 2)
        canvas = Image.new('RGBA', (w, h))
        origin = (pad - left, pad + (size * 1.25 - size) / 2 - size * .08)
        fill = (255, 255, 255, 255)
        if said and self.style == 'highlight':
            fill = self.accent + (255,)
        if said and self.style == 'box':
            block = Image.new('RGBA', (w, h))
            ImageDraw.Draw(block).rounded_rectangle(
                (pad * .45, pad * .55, w - pad * .45, h - pad * .55), radius=round(size * .22), fill=self.accent + (255,))
            canvas.alpha_composite(block)
            ink = (255, 255, 255, 255) if sum(self.accent) < 560 else (16, 16, 16, 255)
            ImageDraw.Draw(canvas).text(origin, shown, font=font, fill=ink)
        else:
            shadow = Image.new('RGBA', (w, h))
            ImageDraw.Draw(shadow).text((origin[0], origin[1] + size * .05), shown, font=font, fill=(0, 0, 0, 170),
                                        stroke_width=max(1, round(size * .07)), stroke_fill=(0, 0, 0, 170))
            canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(size * .09)))
            ImageDraw.Draw(canvas).text(origin, shown, font=font, fill=fill,
                                        stroke_width=max(1, round(size * .025)), stroke_fill=(0, 0, 0, 140))
            if said and self.style == 'highlight' and len(self.gradient) > 1:
                # The brand's gradient across the said word, left to right, as its app and card letter their headlines.
                ink = Image.new('L', (w, h))
                ImageDraw.Draw(ink).text(origin, shown, font=font, fill=255)
                stops = np.array(self.gradient, np.float32)
                spot = np.linspace(0, len(stops) - 1, max(1, int(right - left)))
                colours = np.array([np.interp(spot, np.arange(len(stops)), stops[:, c]) for c in range(3)]).T
                row = np.empty((w, 3), np.float32)
                row[:pad] = colours[0]
                row[pad:pad + len(colours)] = colours[:w - pad]
                row[pad + len(colours):] = colours[-1]
                paint = np.concatenate([np.broadcast_to(row, (h, w, 3)), np.asarray(ink, np.float32)[..., None]], -1)
                canvas.alpha_composite(Image.fromarray(paint.clip(0, 255).astype(np.uint8), 'RGBA'))
        made = (np.asarray(canvas, np.float32) / 255, pad, pad)
        with self._lock:
            self._sprites[key] = made
        return made

    def over(self, frame, t):
        import numpy as np
        on_screen = any(a <= t < b for a, b in self.screens)
        for (start, end, _), placed in zip(self.rows, self._asides if on_screen else self._layouts):
            if not start <= t < end:
                continue
            image = frame.astype(np.float32)
            appear = min(1., (t - start) / .1)
            rise = round((1 - appear) * self.size * .18)
            for text, a, b, x, y in placed:
                said = a <= t < max(b, a + .12) or (self.style == 'single')
                scale = 1.
                if self.style == 'single':
                    grow = min(1., (t - a) / POP) if t >= a else 0.
                    scale = round(.82 + .18 * (1 - (1 - grow) ** 3), 2)
                elif said and self.style == 'highlight':
                    grow = min(1., (t - a) / POP)
                    scale = round(1 + .05 * (1 - (1 - grow) ** 3), 2)
                sprite, px, py = self._sprite(text, said, scale)
                # Centred on the word's unscaled place, so a lifted word grows about its middle.
                base_w = sprite.shape[1] if scale == 1 else self._sprite(text, said, 1.)[0].shape[1]
                sx = round(x - px - (sprite.shape[1] - base_w) / 2)
                sy = round(y - py - (sprite.shape[0] - self._sprite(text, said, 1.)[0].shape[0]) / 2) + rise
                x0, y0 = max(0, sx), max(0, sy)
                x1, y1 = min(self.width, sx + sprite.shape[1]), min(self.height, sy + sprite.shape[0])
                if x1 <= x0 or y1 <= y0:
                    continue
                part = sprite[y0 - sy:y1 - sy, x0 - sx:x1 - sx]
                alpha = part[..., 3:4] * appear
                region = image[y0:y1, x0:x1]
                image[y0:y1, x0:x1] = region * (1 - alpha) + part[..., :3] * 255 * alpha
            return image.clip(0, 255).astype(np.uint8)
        return frame
