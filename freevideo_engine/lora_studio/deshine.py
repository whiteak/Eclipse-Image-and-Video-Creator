"""Tone down oily skin shine in a training picture, on the CPU.

Picture models often draw skin with bright, colourless highlights on the forehead, nose, cheekbones and chest. A
LoRA trained on such pictures learns the shine, and no prompt word or strength takes it out of the videos later
(Scarlett v6c, 7 Dec 2026: 39 of 49 pictures shiny; redrawing from a shiny reference stayed shiny). Here the skin's
own smooth brightness is estimated, and only what stands above it on skin, and is paler than the skin around it,
is lowered and given back the skin's colour. Clothes, hair, eyes and the background are left as they are.
"""

SHINE_LIFT = 0.05      # brighter than the skin's smooth brightness by this much counts as shine (0..1 scale)


def _arrays(image):
    import numpy as np
    rgb = np.asarray(image.convert('RGB'), dtype=np.float32) / 255.0
    ycc = np.asarray(image.convert('RGB').convert('YCbCr'), dtype=np.float32)
    return rgb, ycc


def _blur(array, radius):
    from scipy.ndimage import gaussian_filter
    sigma = (radius, radius, 0) if array.ndim == 3 else radius
    return gaussian_filter(array, sigma, mode='nearest').astype('float32')


def _box(face, shape):
    """A face as the engine's face finder gives it ({'box': [left, top, right, bottom]}, or that list) as clipped
    (top, bottom, left, right)."""
    left, top, right, bottom = (int(round(float(v))) for v in list(face['box'] if isinstance(face, dict) else face)[:4])
    return max(0, top), min(shape[0], bottom), max(0, left), min(shape[1], right)


def _people(filled, faces):
    """The skin areas that belong to people: a face's own area and skin-coloured patches that don't reach the top
    edge of the picture or cover a quarter of it (a warm sky, a wall), and are big enough to be skin."""
    import numpy as np
    from scipy.ndimage import label
    marks, count = label(filled)
    keep = np.zeros(count + 1, dtype=bool)
    shape, total = filled.shape, filled.size
    touching = set(np.unique(marks[0, :]).tolist())
    faced = set()
    for top, bottom, left, right in (_box(face, shape) for face in faces or ()):
        faced |= set(np.unique(marks[top:bottom, left:right]).tolist())
    sizes = np.bincount(marks.ravel(), minlength=count + 1)
    for index in range(1, count + 1):
        keep[index] = index in faced or (sizes[index] >= total * 0.0004 and index not in touching and sizes[index] < total * 0.25)
    return keep[marks].astype(np.float32)


def _maps(image, faces=None):
    """Skin (widened over its own highlights), luma, the skin's smooth luma and paleness."""
    import numpy as np
    rgb, ycc = _arrays(image)
    luma, cb, cr = ycc[..., 0] / 255.0, ycc[..., 1], ycc[..., 2]
    core = (cr >= 135) & (cr <= 180) & (cb >= 80) & (cb <= 132) & (luma > 0.18)
    core = core.astype(np.float32)
    from scipy.ndimage import binary_closing, binary_fill_holes
    side = max(4.0, min(rgb.shape[:2]) * 0.006)
    # Highlights lose the skin's colour: the holes they leave in the skin, and its torn edges, are taken back in.
    step = max(2, int(side))
    closed = binary_closing(core > 0.5, iterations=step, border_value=0)
    filled = _people(binary_fill_holes(closed), faces)
    # Feathered inward only: nothing outside the skin (a pale wall beside a cheek) is ever touched.
    skin = np.clip(_blur(filled, side * 0.5) * 2.0 - 1.0, 0.0, 1.0) * filled
    base_radius = max(6.0, min(rgb.shape[:2]) * 0.012)
    level = lambda weights: _blur(luma * weights, base_radius) / np.maximum(_blur(weights, base_radius), 1e-3)
    first = level(core)
    # Shine pulls the first estimate up: skin brighter than it is left out, and the level taken again.
    kept = core * (luma < first + 0.06)
    base = level(kept)
    top, bottom = rgb.max(axis=-1), rgb.min(axis=-1)
    pale = np.clip((0.42 - (top - bottom) / np.maximum(top, 1e-3)) / 0.22, 0.0, 1.0)
    colour = _blur(rgb * kept[..., None], base_radius) / np.maximum(_blur(kept, base_radius), 1e-3)[..., None]
    return rgb, luma, base, skin, pale, colour


def shine_share(image, faces=None):
    """The share of skin that is shine: brighter than the skin around it by SHINE_LIFT and pale. Matte skin is
    near 0.02; shiny AI skin 0.10 or more."""
    import numpy as np
    _, luma, base, skin, pale, _ = _maps(image, faces)
    shine = ((luma - base) > SHINE_LIFT) & (pale > 0.3) & (luma > 0.45)
    weight = float(skin.sum())
    return round(float((shine * skin).sum()) / weight, 4) if weight > 50 else 0.0


def matte(image, strength=0.8, faces=None):
    """The picture with its skin shine lowered (a new Pillow image, same size). Brightness above the skin's own is
    lowered, and the spot takes the colour of the skin around it, since a shine is the light's colour, not skin's."""
    import numpy as np
    from PIL import Image
    rgb, luma, base, skin, pale, colour = _maps(image, faces)
    lift = np.clip(luma - base - 0.03, 0.0, None)
    weight = _blur(skin * np.clip(pale * 1.4, 0.0, 1.0), max(1.5, min(rgb.shape[:2]) * 0.002))
    excess = _blur(lift * weight, max(1.5, min(rgb.shape[:2]) * 0.002))
    target = luma - strength * excess
    # The skin's own colour at the new brightness.
    tint = colour * (target / np.maximum(colour @ np.array([0.299, 0.587, 0.114], dtype=np.float32), 1e-3))[..., None]
    shade = rgb * (target / np.maximum(luma, 1e-3))[..., None]
    mix = (np.clip(lift / 0.08, 0.0, 1.0) * weight)[..., None]
    out = shade * (1 - mix) + tint * mix
    return Image.fromarray((np.clip(out, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8), mode='RGB')
