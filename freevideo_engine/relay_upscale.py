"""RelayVSR: the second choice for the 4K size and a film's master copy, after Kandinsky Video SR 2.0 (8 Dec 2026).

RelayVSR is ComfyUI's own video upscaler (core nodes since ComfyUI 0.47: RelayVSRConditioning, VSRDecode, a Wan-based
model sampled in 1 step at cfg 1). Only every 15th frame goes through the model; the Flash decoder restores the rest
from the low-quality frames. Measured on the RTX 5080 16 GB (8 Dec 2026): an 8 s 1344x768 close-up doubled in 34 s at
10.5 GB, faces as natural as Kandinsky's and as close to the cast card (AuraFace), skin a little warmer.

The nodes run in this ComfyUI process. The video goes through in chunks of CHUNK_FRAMES that share their last frame
(a keyframe), so memory stays the same for a 5 s take or a 60 s film master; each chunk is scaled to the exact
target size with Lanczos and written straight away, the source's sound copied as Kandinsky's path does.
"""
import logging
import math
import os
import time
from pathlib import Path

MODEL = 'relayvsr-x2'
CONDITIONING, DECODE = 'RelayVSRConditioning', 'VSRDecode'
FILES = dict(unet=('diffusion_models', 'relayvsr_'), vae=('vae', 'relayvsr_flash_vae'))
SEED = 42
KEYFRAME_INTERVAL = 15
CHUNK_FRAMES = 8 * KEYFRAME_INTERVAL + 1   # 121 frames (5 s): keyframes at 0, 15 ... 120; the next chunk starts at 120
# Seconds per output megapixel-frame on the RTX 5080 (34 s for 192 frames of 2688x1536).
SECONDS_PER_MEGAPIXEL_FRAME = 34 / (192 * 2688 * 1536 / 1e6)


class Unavailable(RuntimeError):
    """RelayVSR cannot run here; the reason is the message."""


def _nodes():
    try:
        import nodes
    except ImportError as error:
        raise Unavailable('not running inside ComfyUI') from error
    mapping = getattr(nodes, 'NODE_CLASS_MAPPINGS', {})
    missing = [name for name in (CONDITIONING, DECODE, 'UNETLoader', 'VAELoader', 'KSampler') if name not in mapping]
    if missing:
        raise Unavailable('the RelayVSR nodes are not in this ComfyUI (they need ComfyUI 0.47 or newer)')
    return mapping


def model_files():
    try:
        import folder_paths
    except ImportError as error:
        raise Unavailable('not running inside ComfyUI') from error
    chosen = {}
    for key, (folder, prefix) in FILES.items():
        try:
            names = sorted(n for n in folder_paths.get_filename_list(folder) if os.path.basename(n).startswith(prefix))
        except Exception:
            names = []
        if key == 'unet':
            names = [n for n in names if 'flash_vae' not in n]
            names.sort(key=lambda n: not n.endswith('_int8_convrot.safetensors'))   # int8 first: the tested file
        if not names:
            raise Unavailable('model file missing: models/%s/%s*' % (folder, prefix))
        chosen[key] = names[0]
    return chosen


def available():
    """None when RelayVSR can run here, else the reason it cannot."""
    try:
        _nodes()
        model_files()
    except Unavailable as error:
        return str(error)
    return None


def chunks(frames, size=CHUNK_FRAMES):
    """(start, end) frame ranges, end exclusive, each sharing its first frame with the previous chunk's last."""
    ranges, start = [], 0
    while True:
        end = min(frames, start + size)
        ranges.append((start, end))
        if end >= frames:
            return ranges
        start = end - 1


def estimate_seconds(frames, width, height):
    return frames * width * 2 * height * 2 / 1e6 * SECONDS_PER_MEGAPIXEL_FRAME


def _first(output):
    for attribute in ('result', 'args'):
        value = getattr(output, attribute, None)
        if isinstance(value, (tuple, list)) and value:
            return value
    if isinstance(output, (tuple, list)) and output:
        return output
    raise RuntimeError('RelayVSR node returned nothing')


def upscale(source, target, width, height, *, progress=None, release_models=None, interrupted=None):
    """Write target: source upscaled by RelayVSR to width x height, its sound copied. Returns a summary like
    Kandinsky's. Raises Unavailable when it cannot run here; other errors (out of memory too) pass through."""
    mapping = _nodes()
    files = model_files()
    import av
    import numpy as np
    import torch
    from . import frame_upscale
    from .kandinsky_upscale import write_frames, _free_models
    video = frame_upscale.inspect(source, max(width, height))
    total = video['frames']
    estimate = estimate_seconds(total, video['width'], video['height'])
    label = 'Upscaling with RelayVSR (about %d min)' % max(1, math.ceil(estimate / 60))
    started = time.monotonic()

    def send(done):
        if progress:
            progress(dict(done=done, total=total, unit='frames', label=label))

    if release_models:
        release_models()
    send(0)
    try:
        torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass
    model = _first(mapping['UNETLoader']().load_unet(files['unet'], 'default'))[0]
    vae = _first(mapping['VAELoader']().load_vae(files['vae']))[0]
    conditioning, decode, sampler = mapping[CONDITIONING], mapping[DECODE], mapping['KSampler']()

    def upscaled():
        done = 0
        with av.open(str(source)) as reader:
            decoded = reader.decode(reader.streams.video[0])
            carry = None
            for start, end in chunks(total):
                if interrupted:
                    interrupted()
                pictures = [] if carry is None else [carry]
                while len(pictures) < end - start:
                    pictures.append(next(decoded).to_ndarray(format='rgb24'))
                carry = pictures[-1]
                images = torch.from_numpy(np.stack(pictures)).float() / 255.0
                positive, latent = _first(conditioning.execute(model, images))[:2]
                samples = _first(sampler.sample(model, SEED, 1, 1.0, 'euler', 'simple', positive, positive, latent))[0]
                out = _first(decode.execute(vae, samples, images, 1.0))[0]
                out = (out.clamp(0, 1) * 255).round().to(torch.uint8).cpu().numpy()
                for index in range(1 if start else 0, len(out)):   # a later chunk's first frame was already written
                    yield av.VideoFrame.from_ndarray(np.ascontiguousarray(out[index]), format='rgb24')
                done = end
                send(min(done, total - 1))
                del images, positive, latent, samples, out

    try:
        frames = write_frames(upscaled(), source, target, width, height, total)
    finally:
        del model, vae
        _free_models()
    peak = None
    try:
        if torch.cuda.is_available():
            peak = torch.cuda.max_memory_reserved()
    except Exception:
        pass
    logging.info('[Eclipse] RelayVSR: %d frames %dx%d -> %dx%d in %.1f s', frames, video['width'], video['height'],
                 width, height, time.monotonic() - started)
    return dict(frames=frames, width=width, height=height, seconds=round(time.monotonic() - started, 2),
                model=MODEL, unet=files['unet'], vae=files['vae'], scale='2x', chunk_frames=CHUNK_FRAMES, seed=SEED,
                sound=video['sound'], torch_peak_reserved_bytes=peak)
