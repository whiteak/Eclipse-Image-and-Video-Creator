"""Animated end card reveals and the app line (9 Dec 2026), drawn by finish.compose.

A brand's card is one picture, so its parts are found by looking at it: the rows that hold lettering or a mark
(bands) come in one after another, over the card's backdrop with those rows filled in from the rows around them.
Any brand's card works this way without being cut into layers by hand.

Reveals (brand.json "reveal", or screenplay "end_card_motion"; "fade" is the original fade and rise, the default):
  sweep  the logo comes into focus as it settles from slightly larger, the lines of the card follow one after
         another, then one soft band of light passes over the logo and lettering
  wipe   the logo is uncovered left to right behind a bright edge of light, then the lines follow

"app_line" (brand.json or screenplay; text such as "Download the app"): a small rounded button under the card's
lines, in the brand's colour, last to arrive.
"""
import math
from pathlib import Path

REVEALS = ('fade', 'sweep', 'wipe')
STAGGER, BAND_FADE, BAND_RISE = .14, .5, 28
SWEEP_SECONDS, SWEEP_WIDTH, SWEEP_SLANT = 1.1, .09, .35


def reveal_of(preset, asked=None):
    """The reveal for a film: the screenplay's when it names one, else the brand's, else "fade"."""
    for value in (asked, (preset or {}).get('reveal')):
        if value in REVEALS:
            return value
    return 'fade'


def app_line_of(preset, asked=None):
    """The app line's text: the screenplay's ("" for none), else the brand's; None for no line."""
    value = asked if isinstance(asked, str) else (preset or {}).get('app_line')
    if isinstance(value, dict):
        value = value.get('text')
    value = ' '.join(str(value or '').split())[:60]
    return value or None


def _ease(x):
    x = min(1., max(0., x))
    return 1 - (1 - x) ** 3


def bands(card):
    """(bands, backdrop, ink) of a full-frame RGBA card array: the [y0, y1) rows holding lettering or a mark, the card
    with those rows filled in from the rows just above and below (its backdrop alone), and where the lettering is
    (0-1, for the light to catch)."""
    import numpy as np
    from PIL import Image, ImageFilter
    h, w = card.shape[:2]
    alpha = card[..., 3].astype(np.float32) / 255
    lum = (card[..., :3].astype(np.float32) @ np.array([.299, .587, .114], np.float32)) * alpha
    soft = np.asarray(Image.fromarray(lum.clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(max(2, h * .02))), np.float32)
    ink = np.clip((np.abs(lum - soft) - 10) / 40, 0, 1)
    rows = (ink > .3).sum(1) > max(2, w * .0015)
    found, y = [], 0
    while y < h:
        if not rows[y]:
            y += 1
            continue
        top = y
        while y < h and rows[y]:
            y += 1
        found.append([top, y])
    merged = []
    for top, bottom in found:
        if merged and top - merged[-1][1] < h * .012:
            merged[-1][1] = bottom
        else:
            merged.append([top, bottom])
    pad = max(2, round(h * .006))
    kept = [(max(0, a - pad), min(h, b + pad)) for a, b in merged if b - a >= h * .004]
    backdrop = card.astype(np.float32).copy()
    for a, b in kept:
        above = backdrop[max(0, a - 1)]
        below = card[min(h - 1, b)].astype(np.float32)
        steps = np.linspace(0, 1, b - a, dtype=np.float32)[:, None, None]
        backdrop[a:b] = above[None] * (1 - steps) + below[None] * steps
    return kept, backdrop, ink


def _premultiplied(rgba):
    import numpy as np
    out = rgba.astype(np.float32).copy()
    out[..., :3] *= out[..., 3:4] / 255
    return out


class Motion:
    """One end card's reveal and app line, prepared once per film and drawn on each frame from several threads."""

    def __init__(self, card, style='fade', logo=None, logo_mask=None, logo_delay=0., app_line=None, accent=(255, 255, 255),
                 font=None, compliance_top=None):
        import numpy as np
        self.style = style if style in REVEALS else 'fade'
        self.height, self.width = card.shape[:2]
        self.card = _premultiplied(card)
        self.rows, backdrop, self.ink = bands(card) if self.style != 'fade' or app_line else ([], card, None)
        self.backdrop = _premultiplied(backdrop)
        self.logo, self.logo_mask, self.logo_delay = logo, logo_mask, float(logo_delay or 0)
        self.accent = tuple(accent) if accent else (255, 255, 255)
        if self.style != 'fade':
            ys, xs = np.mgrid[0:self.height, 0:self.width].astype(np.float32)
            self.slant = xs + SWEEP_SLANT * ys
        # The lines start once the logo has begun to settle (straight away without a logo).
        self.lines_from = (self.logo_delay + (.8 if self.style == 'wipe' else .35)) if logo is not None else .1
        self.button = self._button(app_line, font, compliance_top) if app_line else None

    def _button(self, text, font, compliance_top):
        """(premultiplied RGBA, x, y, delay) of the app line drawn as a rounded button."""
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        from .film_captions import FONT
        size = max(12, round(min(self.width, self.height) * .028))
        face = ImageFont.truetype(str(font) if font and Path(font).is_file() else str(FONT), size)
        shown = text.upper()
        tracking = size * .12
        widths = [face.getlength(c) for c in shown]
        text_w = sum(widths) + tracking * (len(shown) - 1)
        pad_x, pad_y = size * 1.3, size * .75
        bw, bh = round(text_w + pad_x * 2), round(size + pad_y * 2)
        image = Image.new('RGBA', (bw + 8, bh + 8))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((4, 4, bw + 3, bh + 3), radius=bh // 2, fill=(0, 0, 0, 110),
                               outline=self.accent + (255,), width=max(2, round(size * .09)))
        x = 4 + pad_x
        top = 4 + (bh - size) / 2 - face.getbbox('H')[1] + (size - (face.getbbox('H')[3] - face.getbbox('H')[1])) / 2
        for c, cw in zip(shown, widths):
            draw.text((x, top), c, font=face, fill=(255, 255, 255, 255))
            x += cw + tracking
        if image.width > self.width * .9:   # a long line on a narrow frame: made smaller to fit
            fit = self.width * .9 / image.width
            image = image.resize((max(1, round(image.width * fit)), max(1, round(image.height * fit))), Image.LANCZOS)
        # Placed in the clear space under the card's lowest line of lettering, above its small print when it has some.
        limit = compliance_top if compliance_top is not None else self.height
        rows = [r for r in self.rows if r[1] <= limit]
        small = rows[-1] if rows and rows[-1][0] > self.height * .85 and rows[-1][1] - rows[-1][0] < self.height * .03 else None
        main = [r for r in rows if r is not small]
        floor = small[0] if small else limit
        ceiling = main[-1][1] if main else self.height * .6
        if floor - ceiling < image.height * 1.2 and main:
            ceiling = main[-1][1]   # tight: right under the last line, over the gap
        y = round((ceiling + floor) / 2 - image.height / 2) if floor - ceiling >= image.height * 1.2 \
            else round(ceiling + self.height * .01)
        y = min(max(0, y), self.height - image.height)
        delay = self.lines_from + STAGGER * len(main) + .3
        return _premultiplied(np.asarray(image)), (self.width - image.width) // 2, y, delay

    # -- drawing -----------------------------------------------------------------------------------------------------
    def _over(self, image, layer, alpha):
        """image (float RGB) with a premultiplied RGBA layer over it at `alpha`."""
        a = layer[..., 3:4] / 255 * alpha
        return image * (1 - a) + layer[..., :3] * alpha

    def _sweep_at(self, show):
        """Where the band of light is (its centre on the slanted axis) `show` seconds into the card, or None."""
        start = self.logo_delay + (.85 if self.style == 'sweep' else 0.) if self.logo is not None else .7
        x = (show - start) / SWEEP_SECONDS
        if not 0 <= x <= 1:
            return None
        span = self.width + SWEEP_SLANT * self.height
        reach = self.width * SWEEP_WIDTH * 2
        return -reach + _ease(x) * .15 * span + x * .85 * (span + 2 * reach)

    def _light(self, centre):
        import numpy as np
        return np.exp(-(((self.slant - centre) / (self.width * SWEEP_WIDTH)) ** 2))

    def draw(self, image, show):
        """The card, its lines, logo, light and app line over `image` (float RGB, already dimmed) `show` seconds after
        the card began."""
        import numpy as np
        if self.style == 'fade':
            return self.extras(image, show)
        layer = self.backdrop.copy()
        seen = np.zeros(self.height, np.float32)   # how far each row's lettering is in, so the light only finds what shows
        for i, (a, b) in enumerate(self.rows):
            x = show - self.lines_from - STAGGER * i
            if x <= 0:
                continue
            fade = min(1., x / BAND_FADE)
            seen[a:b] = fade
            rise = round(BAND_RISE * self.height / 1920 * (1 - _ease(x / .6)))
            part = self.card[a:b]
            if rise:
                part = np.concatenate([layer[a:a + rise], self.card[a:b - rise]])
            layer[a:b] = layer[a:b] * (1 - fade) + part * fade
        image = self._over(image, layer, min(1., show / .6))
        centre = self._sweep_at(show)
        if centre is not None and self.ink is not None:
            light = self._light(centre) * self.ink * seen[:, None] * .85
            image = image + (255 - image) * light[..., None]
        image = self._logo(image, show, centre)
        return self.extras(image, show)

    def _logo(self, image, show, centre):
        import numpy as np
        from PIL import Image, ImageFilter
        if self.logo is None or show <= self.logo_delay:
            return image
        s = show - self.logo_delay
        frames, seconds, x, y = self.logo
        art = frames[int(s / seconds) % len(frames)].astype(np.float32)
        h, w = min(art.shape[0], self.height - y), min(art.shape[1], self.width - x)
        if h <= 0 or w <= 0:
            return image
        glow = np.zeros((self.height, self.width, 3), np.float32)
        glow[y:y + h, x:x + w] = art[:h, :w]
        if self.logo_mask is not None:
            glow *= self.logo_mask[..., None]
        if self.style == 'sweep':
            alpha = min(1., s / .5)
            scale = 1 + .1 * (1 - _ease(s / 1.))
            blur = 10 * (1 - _ease(s / .6)) * self.height / 1920
            if scale > 1.001 or blur > .3:
                box = glow[y:y + h, x:x + w].clip(0, 255).astype(np.uint8)
                piece = Image.fromarray(box)
                if blur > .3:
                    piece = piece.filter(ImageFilter.GaussianBlur(blur))
                sw, sh = round(w * scale), round(h * scale)
                piece = np.asarray(piece.resize((sw, sh), Image.BILINEAR), np.float32)
                glow[y:y + h, x:x + w] = 0
                px, py = x + (w - sw) // 2, y + (h - sh) // 2
                x0, y0, x1, y1 = max(0, px), max(0, py), min(self.width, px + sw), min(self.height, py + sh)
                glow[y0:y1, x0:x1] = np.maximum(glow[y0:y1, x0:x1], piece[y0 - py:y1 - py, x0 - px:x1 - px])
            glow *= alpha
        else:   # wipe: uncovered left to right behind the edge of light
            if centre is not None:
                edge = self.width * SWEEP_WIDTH
                shown = np.clip((centre - self.slant) / edge + .5, 0, 1)
                glow *= shown[..., None]
            elif s < SWEEP_SECONDS:
                glow[:] = 0
        if centre is not None:
            lum = glow.mean(-1, keepdims=True) / 255
            glow = glow + (255 - glow) * (self._light(centre)[..., None] * np.clip(lum * 2.5, 0, 1) * .85)
        return 255 - (255 - image) * (255 - glow) / 255     # screen blend, as the app draws its logo

    def extras(self, image, show):
        if self.button is None:
            return image
        layer, x, y, delay = self.button
        s = show - delay
        if s <= 0:
            return image
        fade = min(1., s / .45)
        y += round(18 * self.height / 1920 * (1 - _ease(s / .6)))
        h, w = min(layer.shape[0], self.height - y), min(layer.shape[1], self.width - x)
        if h > 0 and w > 0:
            image[y:y + h, x:x + w] = self._over(image[y:y + h, x:x + w], layer[:h, :w], fade)
        return image
