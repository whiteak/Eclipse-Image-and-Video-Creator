"""Kandinsky Video SR 2.0: the default upscaler for the 4K size and for a film's larger master copy (8 Dec 2026).

Kandinsky 6.0 Video Super-Resolution 2.0 (kandinskylab, MIT weights), run by the ComfyUI-KandinskySR custom nodes
(PedroMarinhoDev, GPL-3.0 like ComfyUI; they need ComfyUI 0.44 or newer). It is a video model, so skin, eyes and hair
stay natural where the small frame-wise model (frame_upscale, Real-ESRGAN) draws hard outlines. Measured on the
RTX 5080 16 GB (8 Dec 2026): an 8 s 1344x768 close-up to 2688x1536 in 292 s at 8.8 GB peak (int8 DiT, stitch latent);
the same clip took 24 s with Real-ESRGAN. Face likeness (AuraFace) was the same for both.

The nodes run in this ComfyUI process; Eclipse calls their classes directly, no graph. The model doubles the picture
(x2, or x4 for a small source), then the frames are scaled to the exact target size with Lanczos and
written with the source's own sound copied packet for packet, as frame_upscale does.

When the nodes or their model files are missing, ComfyUI is too old, or the card runs out of memory, RelayVSR
(relay_upscale, ComfyUI's own video upscaler) takes over, and when it cannot run either, frame_upscale, so a 4K upscale
never fails only because a video model is not there. FREEVIDEO_UPSCALER=relayvsr or realesrgan chooses one on purpose.
"""
import logging
import math
import os
import sys
import tempfile
import time
from pathlib import Path

MODEL = 'kandinsky-vsr-2.0'
LOADER, UPSCALER = 'KandinskyVideoSRLoader', 'KandinskyVideoSRUpscale'
# The file prefixes the nodes list (their models/ subfolders are kandinsky-sr/).
FILES = dict(dit=('diffusion_models', 'kandinsky6_vsr'), kvae=('vae', 'kandinsky_kvae'),
             upscaler_x2=('latent_upscale_models', 'kandinsky6_sr_latent_upscaler_x2'),
             upscaler_x4=('latent_upscale_models', 'kandinsky6_sr_latent_upscaler_x4'))
SEED = 42            # the reference's default
WINDOW_FRAMES = 361  # 15 s at 24 fps; longer clips run in windows that share 9 frames
# The node plans its whole-frame decode for the card less 3 GiB, tuned on a 24 GB RTX 4090. On a 16 GB card that also
# drives the display the decode ran out of memory (8 Dec 2026); 6 GiB of headroom fits at 8.8 GB peak.
SMALL_CARD_BYTES = 20 * 2**30
SMALL_CARD_HEADROOM = 6 * 2**30
# Seconds per output megapixel-frame on the RTX 5080 (292 s for 192 frames of 2688x1536), for the time left.
SECONDS_PER_MEGAPIXEL_FRAME = 292 / (192 * 2688 * 1536 / 1e6)


class Unavailable(RuntimeError):
    """Kandinsky cannot run here; the reason is the message. The caller uses frame_upscale instead."""


def chosen(environ=None):
    """'kandinsky' (default), 'relayvsr' or 'realesrgan', from FREEVIDEO_UPSCALER."""
    value = ((os.environ if environ is None else environ).get('FREEVIDEO_UPSCALER') or '').strip().lower()
    if value in ('realesrgan', 'real-esrgan', 'esrgan', 'small', 'fast'):
        return 'realesrgan'
    return 'relayvsr' if value in ('relayvsr', 'relay-vsr', 'relay') else 'kandinsky'


def scale_for(width, height, target_width, target_height):
    """The node's scale: x2 (the tested route: 1344x768 -> 2688x1536, then Lanczos to 4K) unless the target is more
    than three times the source's long side, then x4 (a small source such as 960x540 to 4K)."""
    need = max(target_width, target_height) / max(width, height)
    return '2x' if need <= 3.0 else '4x'


def estimate_seconds(frames, target_width, target_height, scale_name, width, height):
    """Rough time on a 16 GB card, from the 8 Dec 2026 measurement (it scales with the model's output size)."""
    factor = {'2x': 2.0, '4x': 4.0}[scale_name]
    return frames * (width * factor) * (height * factor) / 1e6 * SECONDS_PER_MEGAPIXEL_FRAME


def _nodes():
    try:
        import nodes
    except ImportError as error:
        raise Unavailable('not running inside ComfyUI') from error
    mapping = getattr(nodes, 'NODE_CLASS_MAPPINGS', {})
    if LOADER not in mapping or UPSCALER not in mapping:
        raise Unavailable('the ComfyUI-KandinskySR nodes are not loaded (they need ComfyUI 0.44 or newer)')
    return mapping[LOADER], mapping[UPSCALER]


def _pick(names, preferred):
    """int8 first (2 GB, close to bf16, fits a 16 GB card beside the KVAE), then bf16, then anything listed."""
    for ending in preferred:
        for name in names:
            if name.endswith(ending):
                return name
    return names[0] if names else None


def model_files():
    """The files the loader will use, as the node lists them; Unavailable when one is missing."""
    try:
        import folder_paths
    except ImportError as error:
        raise Unavailable('not running inside ComfyUI') from error
    chosen_files = {}
    for key, (folder, prefix) in FILES.items():
        try:
            names = [n for n in folder_paths.get_filename_list(folder) if os.path.basename(n).startswith(prefix)]
        except Exception:   # a folder ComfyUI does not know (older version)
            names = []
        preferred = ('_int8_convrot.safetensors', '_bf16.safetensors') if key == 'dit' else ('_bf16.safetensors',)
        name = _pick(sorted(names), preferred)
        if not name:
            raise Unavailable('model file missing: models/%s/kandinsky-sr/%s*' % (folder, prefix))
        chosen_files[key] = name
    return chosen_files


def available():
    """None when Kandinsky can run here, else the reason it cannot."""
    try:
        _nodes()
        model_files()
    except Unavailable as error:
        return str(error)
    return None


def _first(output):
    """The first value of a node's io.NodeOutput (its attribute name changed across ComfyUI versions)."""
    for attribute in ('result', 'args'):
        value = getattr(output, attribute, None)
        if isinstance(value, (tuple, list)) and value:
            return value[0]
    if isinstance(output, (tuple, list)) and output:
        return output[0]
    raise RuntimeError('Kandinsky node returned nothing')


def _video_path(video):
    for attribute in ('_VideoFromFile__file', 'file', 'path'):
        value = getattr(video, attribute, None)
        if isinstance(value, (str, os.PathLike)):
            return Path(value)
    get = getattr(video, 'get_stream_source', None)
    if get:
        value = get()
        if isinstance(value, (str, os.PathLike)):
            return Path(value)
    raise RuntimeError('Kandinsky output video has no file path')


def _headroom(upscale_class):
    """Give the KVAE decode more headroom on a small card (see SMALL_CARD_HEADROOM); returns an undo."""
    package = upscale_class.__module__.rsplit('.', 1)[0]
    kvae = sys.modules.get(package + '.kvae')
    if kvae is None or not hasattr(kvae, 'CANVAS_HEADROOM'):
        return lambda: None
    try:
        import comfy.model_management as mm
        total = mm.get_total_memory(mm.get_torch_device())
    except Exception:
        return lambda: None
    before = kvae.CANVAS_HEADROOM
    if total <= SMALL_CARD_BYTES and before < SMALL_CARD_HEADROOM:
        kvae.CANVAS_HEADROOM = SMALL_CARD_HEADROOM

    def undo():
        kvae.CANVAS_HEADROOM = before
    return undo


def _free_models():
    try:
        import comfy.model_management as mm
        mm.unload_all_models()
        mm.soft_empty_cache()
    except Exception as error:   # pragma: no cover - best effort
        logging.warning('[Eclipse] Kandinsky upscale: could not free the GPU: %s', error)


def is_out_of_memory(error):
    text = '%s %s' % (type(error).__name__, error)
    return 'OutOfMemory' in text or 'out of memory' in text.lower()


def upscale(source, target, width, height, *, progress=None, release_models=None, interrupted=None):
    """Write target: source upscaled by Kandinsky to width x height, its sound copied. Returns a summary like
    frame_upscale's. Raises Unavailable when it cannot run here; other errors (out of memory too) pass through."""
    loader, upscaler = _nodes()
    files = model_files()
    from . import frame_upscale
    video = frame_upscale.inspect(source, max(width, height))
    scale_name = scale_for(video['width'], video['height'], width, height)
    estimate = estimate_seconds(video['frames'], width, height, scale_name, video['width'], video['height'])
    started = time.monotonic()

    def send(done, total, unit='frames', label=None):
        if progress:
            progress(dict(done=done, total=total, unit=unit,
                          label=label or 'Upscaling with Kandinsky (about %d min)' % max(1, math.ceil(estimate / 60))))

    if release_models:
        release_models()
    import comfy.utils
    from comfy_api.latest import InputImpl
    previous_hook = getattr(comfy.utils, 'PROGRESS_BAR_HOOK', None)

    def hook(value, total, *args, **kwargs):
        if interrupted:
            interrupted()
        # The node counts tile steps; shown as frames done so the bridge's time-left keeps working.
        if total:
            send(min(video['frames'] - 1, int(video['frames'] * value / total)), video['frames'])
        if previous_hook:
            previous_hook(value, total, *args, **kwargs)

    undo = _headroom(upscaler)
    comfy.utils.set_progress_bar_global_hook(hook)
    send(0, video['frames'])
    models = model_output = None
    try:
        models = _first(loader.execute(files['dit'], files['kvae'], files['upscaler_x2'], files['upscaler_x4']))
        model_output = upscaler.execute(models, scale_name, SEED, stitch='latent', kernels='fast',
                                        window_frames=WINDOW_FRAMES,
                                        video=InputImpl.VideoFromFile(str(Path(source).resolve())))
        made = _video_path(_first(model_output))
    finally:
        comfy.utils.set_progress_bar_global_hook(previous_hook)
        undo()
        del models, model_output
        _free_models()
    peak = None
    try:
        import torch
        if torch.cuda.is_available():
            peak = torch.cuda.max_memory_reserved()
    except Exception:
        pass
    try:
        frames = resize(made, source, target, dict(video, size=(width, height)))
    finally:
        try:
            made.unlink()
        except OSError:
            pass
    return dict(frames=frames, width=width, height=height, seconds=round(time.monotonic() - started, 2),
                model=MODEL, dit=files['dit'], scale=scale_name, stitch='latent', seed=SEED,
                sound=video['sound'], torch_peak_reserved_bytes=peak)


def resize(made, source, target, video):
    """Frames of made scaled to video['size'] with Lanczos into target (libx264 CRF 18, as frame_upscale), the
    sound packets copied from source unchanged."""
    import av
    width, height = video['size']
    with av.open(str(made)) as reader:
        return write_frames(reader.decode(reader.streams.video[0]), source, target, width, height, video['frames'])


def write_frames(pictures, source, target, width, height, frames):
    """pictures (av.VideoFrame, any size) scaled to width x height with Lanczos into target, the sound packets copied
    from source unchanged. Shared by Kandinsky and RelayVSR; returns the frame count."""
    import av
    import numpy as np
    from fractions import Fraction
    from . import video_threads
    with av.open(str(source)) as sound_reader:
        sound = sound_reader.streams.audio[0] if sound_reader.streams.audio else None
        with av.open(str(target), 'w', format='mp4',
                     options={'movflags': 'use_metadata_tags+faststart', 'movie_timescale': '48000'}) as output:
            picture_stream = video_threads.pin(output.add_stream('libx264', rate=24))
            picture_stream.width, picture_stream.height, picture_stream.pix_fmt = width, height, 'yuv420p'
            picture_stream.options = {'crf': '18', 'preset': 'fast'}
            audio = output.add_stream_from_template(sound) if sound is not None else None
            packets = sound_reader.demux(sound) if sound is not None else iter(())
            pending = None

            def sound_until(seconds):
                nonlocal pending
                while True:
                    if pending is None:
                        pending = next(packets, None)
                        if pending is None:
                            return
                        if pending.dts is None:
                            pending = None
                            continue
                    if seconds is not None and float(pending.dts * pending.time_base) > seconds:
                        return
                    pending.stream = audio
                    output.mux(pending)
                    pending = None

            count = 0
            for decoded in pictures:
                if count >= frames:
                    break
                pixels = decoded.reformat(width=width, height=height, format='rgb24', interpolation='LANCZOS').to_ndarray()
                picture = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels), format='rgb24')
                picture.pts, picture.time_base = count, Fraction(1, 24)
                sound_until(count / 24)
                for packet in picture_stream.encode(picture):
                    output.mux(packet)
                count += 1
            for packet in picture_stream.encode(None):
                output.mux(packet)
            sound_until(None)
    if count != frames:
        raise ValueError('the upscaler returned %d frames for a %d-frame video' % (count, frames))
    return count


def _attempt(name, run, target):
    """Run one upscaler; None when it ran out of memory (target removed, GPU freed), so the next one is tried.
    Cancels and other errors pass through. Unavailable comes back as its reason too."""
    try:
        return run(), None
    except Exception as error:
        if type(error).__name__ == 'Unavailable':   # this module's or relay_upscale's
            return None, str(error)
        cancelled = isinstance(error, KeyboardInterrupt) or type(error).__name__ in (
            'InterruptProcessingException', 'CancelledError')
        Path(target).unlink(missing_ok=True)
        if cancelled or not is_out_of_memory(error):
            raise
        _free_models()
        return None, '%s ran out of graphics memory' % name


def upscale_or_fallback(source, target, width, height, *, fallback, progress=None, release_models=None, interrupted=None,
                        environ=None, cuda=True, prefer=None):
    """Kandinsky when chosen and available; else (or when it runs out of memory) RelayVSR; else fallback() —
    frame_upscale. Returns the summary; 'fallback_reason' says why Kandinsky was not used (both reasons when
    Real-ESRGAN was)."""
    from . import relay_upscale
    # prefer: 'relayvsr' for the quick 4K preview (8 Dec 2026), else FREEVIDEO_UPSCALER / Kandinsky.
    choice = prefer if prefer in ('kandinsky', 'relayvsr', 'realesrgan') else chosen(environ)
    kwargs = dict(progress=progress, release_models=release_models, interrupted=interrupted)
    reasons = []
    if not cuda:
        reasons.append('Kandinsky and RelayVSR need an NVIDIA card')
    elif choice == 'realesrgan':
        reasons.append('FREEVIDEO_UPSCALER=realesrgan')
    else:
        if choice == 'relayvsr':
            reasons.append('quick preview with RelayVSR' if prefer == 'relayvsr' else 'FREEVIDEO_UPSCALER=relayvsr')
        else:
            reason = available()
            if reason is None:
                result, reason = _attempt('Kandinsky', lambda: upscale(source, target, width, height, **kwargs),
                                          target)
                if result is not None:
                    return result
            reasons.append(reason)
        reason = relay_upscale.available()
        if reason is None:
            logging.info('[Eclipse] Upscaling with RelayVSR: %s', reasons[-1])
            result, reason = _attempt('RelayVSR', lambda: relay_upscale.upscale(source, target, width, height, **kwargs),
                                      target)
            if result is not None:
                return dict(result, fallback_reason=reasons[-1])
        reasons.append('RelayVSR: %s' % reason)
    reason = '; '.join(reasons)
    logging.info('[Eclipse] Upscaling with Real-ESRGAN: %s', reason)
    result = fallback()
    if isinstance(result, dict):
        result = dict(result, fallback_reason=reason)
    return result
