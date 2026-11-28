"""Shimmer check (fork addition, plan 6.6): fine detail that crawls or boils from frame to frame where the picture
itself is still, the usual fault of an upscaled (4K) master. Pairs of neighbouring frames are compared twice a second
on a middle crop at full size: of the fine detail in still areas, how much changed between the two frames.
"""
import numpy as np

CROP = 768            # pixels, a square from the middle of the frame, at full size (shimmer is a full-size fault)
STILL = 1.5           # grey levels: smoothed picture that moved less than this counts as still
EVERY = .5            # seconds between measured pairs


def pair_score(a, b):
    """Share of fine detail (0..2) that changed between two grey frames, in the areas where the picture is still."""
    from scipy.ndimage import gaussian_filter
    la, lb = gaussian_filter(a, 3), gaussian_filter(b, 3)
    ha, hb = a - gaussian_filter(a, 1.2), b - gaussian_filter(b, 1.2)
    still = np.abs(la - lb) < STILL
    if still.mean() < .05:
        return None                                   # nothing in the crop is still: camera or subject moving
    detail = (np.abs(ha) + np.abs(hb))[still].mean() / 2
    if detail < .5:
        return None                                   # a flat area (sky, wall): no detail to judge
    return float(np.abs(ha - hb)[still].mean() / detail)


def measure(video):
    """[(seconds, score)] twice a second through the video."""
    import av
    scores, last = [], None
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        step = max(1, round(EVERY * fps))
        for index, frame in enumerate(container.decode(stream)):
            if index % step not in (0, 1):
                continue
            grey = frame.to_ndarray(format='gray').astype(np.float32)
            h, w = grey.shape
            size = min(CROP, h, w)
            grey = grey[(h - size) // 2:(h + size) // 2, (w - size) // 2:(w + size) // 2]
            if index % step == 1 and last is not None:
                score = pair_score(last, grey)
                if score is not None:
                    scores.append((round(index / fps, 2), score))
            last = grey
    return scores
