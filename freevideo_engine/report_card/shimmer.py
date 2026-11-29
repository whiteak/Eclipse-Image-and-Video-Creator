"""Shimmer check (fork addition, plan 6.6): fine detail that crawls or boils from frame to frame where the picture
itself is still, the usual fault of an upscaled (4K) master.

Twice a second a pair of neighbouring frames is compared on a middle crop: of the mid-sized detail (a band between
two blurs, so film grain at pixel size counts little) in the still areas, how much changed between the two frames.
The score depends on picture size and content, so an upscale is judged against its own source at the source's size:
what the upscale added. Calibrated on 29 Nov 2026: Eclipse's 4K upscale of a take added 0.003 (median; 0.015 worst);
detail boiling by 1 grey level added 0.12, 2 levels 0.2, 4 levels 0.35.
"""
import numpy as np

CROP = 768            # a square from the middle of the frame
STILL = 1.5           # grey levels: smoothed picture that moved less than this counts as still
EVERY = .5            # seconds between measured pairs
ADDED = .08           # an upscale adding more than this over its source shimmers
STRONG = .2


def pair_score(a, b):
    """Share of mid-sized detail that changed between two grey frames in their still areas, or None (no still detail)."""
    from scipy.ndimage import gaussian_filter
    la, lb = gaussian_filter(a, 4), gaussian_filter(b, 4)
    ha, hb = gaussian_filter(a, 1.5) - la, gaussian_filter(b, 1.5) - lb
    still = np.abs(la - lb) < STILL
    if still.mean() < .05:
        return None                                   # nothing in the crop is still: camera or subject moving
    detail = (np.abs(ha) + np.abs(hb))[still].mean() / 2
    if detail < .5:
        return None                                   # a flat area (sky, wall): no detail to judge
    return float(np.abs(ha - hb)[still].mean() / detail)


def measure(video, size=None):
    """({seconds: score} twice a second, (width, height)); `size` scales the frames first (to compare with a source)."""
    import av
    from PIL import Image
    scores, last = {}, None
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        shape = (stream.width, stream.height)
        step = max(2, round(EVERY * fps))
        for index, frame in enumerate(container.decode(stream)):
            if index % step not in (0, 1):
                continue
            image = frame.to_image().convert('L')
            if size and image.size != tuple(size):
                image = image.resize(tuple(size), Image.BOX)
            grey = np.asarray(image, np.float32)
            h, w = grey.shape
            crop = min(CROP, h, w)
            grey = grey[(h - crop) // 2:(h + crop) // 2, (w - crop) // 2:(w + crop) // 2]
            if index % step == 1 and last is not None:
                score = pair_score(last, grey)
                if score is not None:
                    scores[round(index / fps, 1)] = score
            last = grey
    return scores, shape


def added(master, source):
    """{seconds: what the upscale added to the source's shimmer}, both measured at the source's size."""
    base, size = measure(source)
    upscaled, _ = measure(master, size)
    return {t: round(upscaled[t] - base[t], 3) for t in sorted(set(base) & set(upscaled))}


def flags(extra):
    """Report Card flags for seconds where an upscale shimmers."""
    bad = [t for t, value in extra.items() if value > ADDED]
    if not bad:
        return []
    worst = max(extra.values())
    return [dict(check='shimmer', t=bad[0], passed=False,
                 text='Shimmer: fine detail crawls in %d of %d checked moments (from %.1f s), %s. Upscale again, or keep '
                      'the original size.' % (len(bad), len(extra), bad[0], 'strongly' if worst > STRONG else 'slightly'))]
