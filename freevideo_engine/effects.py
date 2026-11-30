"""Effects on a finished take (fork addition): passes that run on LTX 2.5 with Lightricks' IC-LoRAs.

The picture of the take is the guide of an IC-LoRA, so the shot and the movement stay where they were and only what
the effect changes moves. Clean-up (refine details, unblur, remove compression, restore) runs at the take's own size;
scene changes (remove people, day to night, relight, expand frame) run at the size the add-ons were trained at (short
side 544) and are scaled back up. Relight draws the light-direction ball its model card asks for into the corner of
every frame; expand frame pads the picture with the green key (#66FF00) the in/outpainting add-on was trained on and
pastes the original picture back over the centre after. The take's own sound is kept as is.

The graph is the single-stage distilled video-to-video recipe that EasyComfee (MIT, (c) 2026 Eduardo Philipy
Bombilio, github.com/sintetizacom/easycomfee) sends to ComfyUI, after Lightricks' LTX-2.5_V2V_ICLoRA example, moved
onto core ComfyUI nodes (LoraLoaderModelOnly, GetICLoRAParameters, LTXVAddGuide) so no extra node pack is needed.

A take longer than one pass allows is done in pieces of 8n+1 frames; a piece never holds more frame area than the
size measured on a 16 GB card (960x544 at 121 frames), so a 1344x768 take goes 57 frames at a time. Neighbouring
pieces share 8 frames and the seam is cross-faded over them (a hard cut between passes jumped about 5x a normal
frame-to-frame change on the first test). The first original of the take stays beside
it as video.before-effect.mp4; every effect starts from that original, and Undo puts it back.
"""
import json
import threading
import time
import uuid
from fractions import Fraction
from pathlib import Path

ORIGINAL = 'video.before-effect.mp4'
STATE = 'effect.json'
# One piece holds at most this much frame area: what EasyComfee measured at 14.8-15.6 GiB peak on a 16 GB card.
AREA_BUDGET = 960 * 544 * 121
MAX_PIECE = 193          # 8 s at 24 fps, the longest piece measured
MIN_PIECE = 17
OVERLAP = 8           # frames two neighbouring pieces share; the seam is cross-faded over them
SIGMAS = '1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0'
SEED = 42

# id: label, what it does, the LoRA file and its Hugging Face repo (gated: accept the licence once), size in bytes,
# and the prompt the model card or EasyComfee's tests use.
EFFECTS = {
    'refine': dict(label='Refine details', zh='细化细节',
                   tip='For soft or upscaled footage. On a take that is already sharp it can smooth faces, so check the likeness after.',
                   file='ltx-2.5-22b-ic-lora-refine-details-1.0.safetensors',
                   repo='Lightricks/LTX-2.5-22b-IC-LoRA-Refine-Details', bytes=1308787534,
                   text='sharp photographic detail, crisp textures, natural grain, high resolution footage'),
    'unblur': dict(label='Unblur', zh='去模糊', tip='Brings back sharpness in blurred footage.',
                   file='ltx-2.5-22b-ic-lora-deblur-0.9.safetensors',
                   repo='Lightricks/LTX-2.5-22b-IC-LoRA-Deblur', bytes=906080571, text=''),
    'decompress': dict(label='Remove compression', zh='去压缩痕迹',
                       tip='Removes the blocks of heavily compressed video without inventing objects.',
                       file='ltx-2.5-22b-ic-lora-decompression-0.9.safetensors',
                       repo='Lightricks/LTX-2.5-22b-IC-LoRA-Decompression', bytes=906080571, text=''),
    'restore': dict(label='Restore (creative)', zh='修复（创意）',
                    tip='For very poor footage. It invents detail and can change small things in the scene.',
                    file='ltx-2.5-22b-ic-lora-restore-1.0.safetensors',
                    repo='Lightricks/LTX-2.5-22b-IC-LoRA-Restore', bytes=1711643914, text=''),
    'people': dict(label='Remove people', zh='去掉行人', group='scene', short=544,
                   tip='Takes out everyone who moves through the shot, the main person too, plus vehicles, and rebuilds '
                       'the place behind them. For empty establishing shots and backgrounds.',
                   file='ltx-2.5-22b-ic-lora-clean-plate-1.0.safetensors',
                   repo='Lightricks/LTX-2.5-22b-IC-LoRA-Clean-Plate', bytes=327318439,
                   text='The same place, empty, no people, no vehicles'),
    'night': dict(label='Day to night', zh='白天变夜晚', group='scene', short=544,
                  tip='The same shot at night: dark sky, street lights and windows lit.',
                  file='ltx-2.5-22b-ic-lora-day-to-night-0.9.safetensors',
                  repo='Lightricks/LTX-2.5-22b-IC-LoRA-Day-To-Night', bytes=327318440,
                  text='The same scene at night, streetlights and lit windows, dark sky'),
    # Hidden from the menu until it is tested on an outdoor take: on the first (indoor) tests the light barely changed
    # and the ball's grey pad came back in the last frames of a piece.
    'relight': dict(label='Relight', zh='重新布光', group='scene', short=544, prep='relight', version='2.3', hidden=True,
                    tip='Beta, outdoor shots only: changes the kind of light and where it comes from. Indoors it barely '
                        'changes anything.',
                    file='ltx-2.3-22b-ic-lora-relight-1.0.safetensors',
                    repo='Lightricks/LTX-2.3-22b-IC-LoRA-Relight', bytes=327309305, text=''),
    'expand': dict(label='Expand frame', zh='扩展画面', group='scene', prep='expand', version='2.3',
                   tip='Changes the shape of the shot by making up what is past the edges; the original stays in '
                       'the middle. A description is optional.',
                   file='ltx-2.3-22b-ic-lora-in-outpainting-0.9.safetensors',
                   repo='Lightricks/LTX-2.3-22b-IC-LoRA-In-Outpainting', bytes=1308778338, text='',
                   negative='pc game, console game, video game, cartoon, childish, ugly'),
}
# Relight: the kinds of light and the directions its model card lists (EasyComfee's tested lists).
LIGHTS = ['hard directional sunlight', 'hard high-angle sunlight', 'hard low-angle sunlight', 'soft diffused daylight',
          'soft warm afternoon light', 'cool soft daylight', 'dim overcast light', 'strong backlight with rim light',
          'soft hazy backlight', 'warm golden low front sun', 'warm golden low side sun', 'frontal sunlight']
DIRECTIONS = {'the front': 0, 'the front-right': 45, 'the right': 90, 'the back-right': 135, 'behind': 180,
              'the back-left': 225, 'the left': 270, 'the front-left': 315}
_SUN_HEIGHT = {'hard high-angle sunlight': 70, 'hard low-angle sunlight': 18, 'warm golden low front sun': 15,
               'warm golden low side sun': 15}
# Expand frame: the new shapes. The pass is small enough that a take up to about 5.5 s is one piece: pieces invent
# their own sides, and cross-fading two different sides showed as ghosted furniture. The original is pasted back at
# its own size after, so only the made-up sides come from this size.
SHAPES = {'16:9': (896, 512), '9:16': (512, 896), '1:1': (704, 704)}
GREEN = (102, 255, 0)

# The base model's files, found by name in ComfyUI's model folders. Each row: folder, words every candidate holds
# (lower case), words none may hold.
BASE = {
    # The distilled transformer: the graph's eight sigmas are the distilled schedule, so the dev build is never picked.
    'unet': (('diffusion_models', 'unet'), ('ltx', '2.5', 'distilled'), ('lora', 'upscal', 'vae', 'gguf', '.dev.')),
    'clip': (('text_encoders', 'clip'), ('gemma',), ('e2b',)),
    'vae_video': (('vae',), ('ltx', '2.5', 'video'), ()),
    'vae_audio': (('vae',), ('ltx', '2.5', 'audio'), ()),
}
NODES = ('GetICLoRAParameters', 'LTXVAddGuide', 'LTXVConcatAVLatent', 'LTXVEmptyLatentAudio',
         'LTXVSeparateAVLatent', 'LTXVCropGuides', 'ManualSigmas', 'LoadVideo', 'GetVideoComponents', 'SaveVideo')


class EffectError(ValueError):
    pass


def _norm(name):
    return name.replace('\\', '/').lower().replace('_', '.').replace('-', '.')


def pick(names, need, avoid):
    """The best file for a base part: every needed word, none avoided; the int8 build is preferred (what was
    measured on 16 GB), then the shortest name."""
    found = [n for n in names if all(w in _norm(n) for w in need) and not any(w in _norm(n) for w in avoid)]
    found.sort(key=lambda n: ('int8' not in n.lower(), 'fp8' not in n.lower(), len(n), n))
    return found[0] if found else None


def find_base(listing):
    """{part: file name as ComfyUI lists it} for the base model, from `listing(folder) -> names`; missing parts are None."""
    parts = {}
    for part, (folders, need, avoid) in BASE.items():
        names = []
        for folder in folders:
            try:
                names += list(listing(folder))
            except Exception:  # noqa: BLE001 - a folder ComfyUI does not know
                continue
        parts[part] = pick(names, need, avoid)
    return parts


def find_lora(listing, effect):
    target = EFFECTS[effect]['file'].lower()
    try:
        names = list(listing('loras'))
    except Exception:  # noqa: BLE001
        return None
    return next((n for n in names if n.replace('\\', '/').rsplit('/', 1)[-1].lower() == target), None)


def pieces(total, width, height):
    """(start, length) for each pass: lengths are 8n+1 frames inside the area budget, and each piece overlaps the one
    before by OVERLAP frames (more for a last piece laid to end on the last frame), so join() can cross-fade the seam
    instead of cutting from one pass to the next."""
    if type(total) is not int or total < MIN_PIECE:
        raise EffectError('The take is too short for an effect (it needs at least %d frames).' % MIN_PIECE)
    longest = min(MAX_PIECE, AREA_BUDGET // max(1, width * height))
    longest = (longest - 1) // 8 * 8 + 1
    if longest < MIN_PIECE:
        raise EffectError('The take is too large for one pass on this card (%dx%d).' % (width, height))
    whole = -(-(total - 1) // 8) * 8 + 1
    if whole <= longest:
        return [(0, whole)]   # one piece; cut() repeats the last frame to fill it and join() drops the extra
    longest = min(longest, (total - 1) // 8 * 8 + 1)
    overlap = OVERLAP if longest >= 3 * OVERLAP else 0
    rows, start = [(0, longest)], longest - overlap
    while rows[-1][0] + rows[-1][1] < total:
        if start + longest <= total:
            rows.append((start, longest))
            start += longest - overlap
            continue
        # The last piece ends on the last frame and starts after the previous piece did.
        room = total - rows[-1][0] - 1
        length = min(longest, max(MIN_PIECE, -(-(total - start - 1) // 8) * 8 + 1), (room - 1) // 8 * 8 + 1)
        rows.append((total - length, length))
    return rows


def size(width, height):
    """The pass size: the take's own, on the 32-pixel grid."""
    return max(32, width // 32 * 32), max(32, height // 32 * 32)


def pass_size(effect, width, height, options=None):
    """(pass width, pass height, output width, output height) for an effect on a take of this size."""
    row = EFFECTS[effect]
    if row.get('prep') == 'expand':
        w, h = SHAPES[(options or {}).get('shape')]
        return w, h, w, h
    if row.get('short'):
        scale = row['short'] / min(width, height)
        w, h = (max(32, round(n * scale / 32) * 32) for n in (width, height))
        return w, h, width, height
    return size(width, height) + (width, height)


HOLD_START = 3
MAX_SIDE = 3840


def ball_box(w):
    """Relight's ball: (side, margin from the top and right), scaled from the card's 143 px and 22 px at 1280 wide."""
    return max(48, round(143 * w / 1280)), max(8, round(22 * w / 1280))


def expanded_size(width, height, w, h, box):
    """Expand frame's output: the new shape at the size where the original keeps its own pixels (capped at
    MAX_SIDE), and the original's box in it."""
    # The side the original filled sets the scale, so it lands 1:1 (rounding the other side would shrink it).
    scale = height / box[3] if box[3] >= h else width / box[2]
    scale = min(scale, MAX_SIDE / max(w, h))
    out_w, out_h = round(w * scale / 2) * 2, round(h * scale / 2) * 2
    bw, bh = (width, height) if scale == (height / box[3] if box[3] >= h else width / box[2]) else \
        (round(box[2] * scale / 2) * 2, round(box[3] * scale / 2) * 2)
    bw, bh = min(bw, out_w), min(bh, out_h)
    return out_w, out_h, ((out_w - bw) // 2, (out_h - bh) // 2, bw, bh)


CAST = 'effect-cast.json'   # the cast the original take's Report Card scored; kept through every effect and undo


def previous_cards(output_root, folder):
    """The cast card ids the take's Report Card scored before its first effect, so its faces are still scored after
    an effect or an undo. Saved beside the take the first time it is read."""
    try:
        saved = json.loads((folder / CAST).read_text(encoding='utf-8'))
        if isinstance(saved, list):
            return saved
    except (OSError, ValueError):
        pass
    ids = _scored_cards(output_root, folder)
    if ids:
        try:
            (folder / CAST).write_text(json.dumps(ids), encoding='utf-8')
        except OSError:
            pass
    return ids


def _scored_cards(output_root, folder):
    try:
        from .report_card import FILE
        names = {face.get('name') for face in json.loads((folder / FILE).read_text(encoding='utf-8')).get('faces') or ()}
    except (OSError, ValueError, AttributeError, ImportError):
        return []
    ids = []
    for path in (Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast').glob('*.json'):
        try:
            card = json.loads(path.read_text(encoding='utf-8')).get('card') or {}
        except (OSError, ValueError, AttributeError):
            continue
        if card.get('kind') == 'character' and card.get('name') in names and card.get('id'):
            ids.append(card['id'])
    return ids


def fit_box(width, height, w, h):
    """Where a width x height picture sits, whole and centred, inside w x h: (x, y, box width, box height), even."""
    scale = min(w / width, h / height)
    bw, bh = min(w, round(width * scale / 2) * 2), min(h, round(height * scale / 2) * 2)
    return (w - bw) // 2, (h - bh) // 2, bw, bh


def light_ball(side, direction, light):
    """Relight's light-direction ball (its model card): a neutral grey square (RGB 173) with a matte sphere in its
    upper half, lit from the asked direction, its shadow on the opposite side. Ported from EasyComfee's relight.py."""
    import math
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    n = side * 4
    image = Image.new('RGB', (n, n), (173, 173, 173))
    azimuth, elevation = math.radians(DIRECTIONS[direction]), math.radians(_SUN_HEIGHT.get(light, 45))
    lx, ly, lz = math.sin(azimuth) * math.cos(elevation), math.sin(elevation), math.cos(azimuth) * math.cos(elevation)
    r, cx, cy = n / 6, n / 2, n * .36
    reach = r * (.6 + 1.6 * math.cos(elevation))
    sx, sy = cx - math.sin(azimuth) * reach, cy + r * .9 - math.cos(azimuth) * reach * .45
    shadow = Image.new('L', (n, n), 0)
    ImageDraw.Draw(shadow).ellipse((sx - r * 1.1, sy - r * .35, sx + r * 1.1, sy + r * .35), fill=120)
    image = Image.composite(Image.new('RGB', (n, n), (110, 110, 110)), image, shadow.filter(ImageFilter.GaussianBlur(r * .25)))
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    nx, ny = (xx - cx) / r, -(yy - cy) / r
    inside = nx ** 2 + ny ** 2 <= 1
    nz = np.sqrt(np.clip(1 - nx ** 2 - ny ** 2, 0, 1))
    shade = np.clip(nx * lx + ny * ly + nz * lz, 0, 1) * .85 + .12
    array = np.asarray(image).astype(np.float32)
    array[inside] = (shade[inside] * 235)[:, None]
    return np.asarray(Image.fromarray(array.clip(0, 255).astype(np.uint8)).resize((side, side), Image.LANCZOS))


def preparer(effect, width, height, w, h, options=None):
    """The change made to every staged frame (an RGB array already at w x h, or at the take's size for expand), or None."""
    import numpy as np
    prep = EFFECTS[effect].get('prep')
    if prep == 'relight':
        side, margin = ball_box(w)
        ball = light_ball(side, options['direction'], options['light'])

        def relight(array):
            array = array.copy()
            array[margin:margin + side, w - margin - side:w - margin] = ball
            return array
        return relight
    if prep == 'expand':
        x, y, bw, bh = fit_box(width, height, w, h)

        def expand(array):
            from PIL import Image
            canvas = np.empty((h, w, 3), np.uint8)
            canvas[:] = GREEN
            canvas[y:y + bh, x:x + bw] = np.asarray(Image.fromarray(array).resize((bw, bh), Image.LANCZOS))
            return canvas
        return expand
    return None


def prompt_text(effect, options=None, extra=''):
    row, options = EFFECTS[effect], options or {}
    if row.get('prep') == 'relight':
        text = 'relight the video to match the light-direction ball. %s from %s' % (options['light'], options['direction'])
    else:
        text = row['text']
    return ' '.join(part for part in ((extra or '').strip(), text) if part)


def check_options(effect, options):
    options = options if isinstance(options, dict) else {}
    prep = EFFECTS[effect].get('prep')
    if prep == 'relight' and (options.get('light') not in LIGHTS or options.get('direction') not in DIRECTIONS):
        raise EffectError('Pick the kind of light and where it comes from.')
    if prep == 'expand' and options.get('shape') not in SHAPES:
        raise EffectError('Pick the new shape: %s.' % ', '.join(SHAPES))
    extra = options.get('text') or ''
    if not isinstance(extra, str) or len(extra) > 400:
        raise EffectError('Keep the description under 400 characters.')
    return options


def graph(base, lora, text, video, start, length, width, height, prefix, seed=SEED, negative=''):
    """One pass as a ComfyUI API graph (see the module note)."""
    def encode(key, value):
        return {key: {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['clip', 0], 'text': value}}}
    g = {
        'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': base['unet'], 'weight_dtype': 'default'}},
        # Core ComfyUI's IC-LoRA path: the LoRA's own metadata (reference_downscale_factor) reaches the guide.
        'lora': {'class_type': 'LoraLoaderModelOnly',
                 'inputs': {'model': ['unet', 0], 'lora_name': lora, 'strength_model': 1.0}},
        'iclora': {'class_type': 'GetICLoRAParameters', 'inputs': {'iclora_model': ['lora', 0]}},
        'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': base['clip'], 'type': 'ltxv', 'device': 'default'}},
        'vae_v': {'class_type': 'VAELoader', 'inputs': {'vae_name': base['vae_video']}},
        'vae_a': {'class_type': 'VAELoader', 'inputs': {'vae_name': base['vae_audio']}},
        'load': {'class_type': 'LoadVideo', 'inputs': {'file': video}},
        'parts': {'class_type': 'GetVideoComponents', 'inputs': {'video': ['load', 0]}},
        'cut': {'class_type': 'ImageFromBatch', 'inputs': {'image': ['parts', 0], 'batch_index': start, 'length': length}},
        'fit': {'class_type': 'ResizeImageMaskNode', 'inputs': {
            'input': ['cut', 0], 'resize_type': 'scale dimensions', 'resize_type.width': width,
            'resize_type.height': height, 'resize_type.crop': 'center', 'scale_method': 'lanczos'}},
    }
    g.update(encode('pos', text))
    g.update(encode('neg', negative))
    g['cond'] = {'class_type': 'LTXVConditioning', 'inputs': {
        'positive': ['pos', 0], 'negative': ['neg', 0], 'frame_rate': ['parts', 2]}}
    g['empty'] = {'class_type': 'EmptyLTXVLatentVideo', 'inputs': {
        'width': width, 'height': height, 'length': length, 'batch_size': 1}}
    g['guide'] = {'class_type': 'LTXVAddGuide', 'inputs': {
        'positive': ['cond', 0], 'negative': ['cond', 1], 'vae': ['vae_v', 0], 'latent': ['empty', 0],
        'image': ['fit', 0], 'frame_idx': 0, 'strength': 1.0, 'iclora_parameters': ['iclora', 0]}}
    g['sound'] = {'class_type': 'LTXVEmptyLatentAudio', 'inputs': {
        'frames_number': length, 'frame_rate': ['parts', 2], 'batch_size': 1, 'audio_vae': ['vae_a', 0]}}
    g['av'] = {'class_type': 'LTXVConcatAVLatent', 'inputs': {'video_latent': ['guide', 2], 'audio_latent': ['sound', 0]}}
    g['guider'] = {'class_type': 'CFGGuider', 'inputs': {
        'model': ['lora', 0], 'positive': ['guide', 0], 'negative': ['guide', 1], 'cfg': 1}}
    g['noise'] = {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}}
    g['sampler'] = {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'euler_ancestral'}}
    g['sigmas'] = {'class_type': 'ManualSigmas', 'inputs': {'sigmas': SIGMAS}}
    g['sample'] = {'class_type': 'SamplerCustomAdvanced', 'inputs': {
        'noise': ['noise', 0], 'guider': ['guider', 0], 'sampler': ['sampler', 0], 'sigmas': ['sigmas', 0],
        'latent_image': ['av', 0]}}
    g['split'] = {'class_type': 'LTXVSeparateAVLatent', 'inputs': {'av_latent': ['sample', 0]}}
    g['crop'] = {'class_type': 'LTXVCropGuides', 'inputs': {
        'positive': ['guide', 0], 'negative': ['guide', 1], 'latent': ['split', 0]}}
    # The whole piece in one temporal tile: smaller tiles left the first frames of each tile soft (EasyComfee's test).
    g['decode'] = {'class_type': 'VAEDecodeTiled', 'inputs': {
        'samples': ['crop', 2], 'vae': ['vae_v', 0], 'tile_size': 512, 'overlap': 64,
        'temporal_size': 4096, 'temporal_overlap': 4}}
    g['video'] = {'class_type': 'CreateVideo', 'inputs': {
        'images': ['decode', 0], 'fps': ['parts', 2], 'bit_depth': 'auto', 'color_space': 'sRGB', 'codec': 'none'}}
    g['save'] = {'class_type': 'SaveVideo', 'inputs': {
        'video': ['video', 0], 'filename_prefix': prefix, 'format': 'auto', 'format.codec': 'auto', 'codec': 'auto'}}
    return g


def cut(source, out, start, length, size=None, prepare=None, scaled=True):
    """Frames start..start+length of a take as their own nearly lossless clip, so ComfyUI loads one piece, not the
    whole take, for each pass. Frames come out at `size` (lanczos). `prepare` changes each RGB array: one already at
    `size` when `scaled`, else one at the take's own size that it turns into `size` itself (expand frame)."""
    import av
    import numpy as np
    with av.open(str(source)) as reader, av.open(str(out), 'w', format='mp4') as writer:
        stream = reader.streams.video[0]
        rate = stream.average_rate or 24
        width, height = size or (stream.codec_context.width, stream.codec_context.height)
        picture = writer.add_stream('libx264', rate=rate)
        picture.width, picture.height, picture.pix_fmt = width, height, 'yuv420p'
        picture.options = {'crf': '8', 'preset': 'fast'}
        index, image = 0, None

        def write(image):
            nonlocal index
            image.pts, image.time_base = index, Fraction(1) / Fraction(rate)
            index += 1
            for packet in picture.encode(image):
                writer.mux(packet)
        for number, frame in enumerate(reader.decode(stream)):
            if number < start:
                continue
            if number >= start + length:
                break
            if prepare is not None:
                array = (frame.to_ndarray(width=width, height=height, format='rgb24', interpolation='LANCZOS') if scaled
                         else frame.to_ndarray(format='rgb24'))
                frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(prepare(array)), format='rgb24')
            image = frame.reformat(width=width, height=height, format='yuv420p', interpolation='LANCZOS')
            write(image)
        while image is not None and index < length and index >= 1:   # a padded last piece: hold the last frame
            last = av.VideoFrame.from_ndarray(image.to_ndarray(format='rgb24'), format='rgb24').reformat(format='yuv420p')
            write(last)
        for packet in picture.encode(None):
            writer.mux(packet)
    if index != length:
        raise EffectError('Could not read frames %d to %d of the take' % (start, start + length))
    return out


def probe(path):
    """(frames, width, height, fps) of a take's picture."""
    import av
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        rate = stream.average_rate or stream.guessed_rate or 24
        width, height = stream.codec_context.width, stream.codec_context.height
        frames = sum(1 for _ in container.decode(stream))
    return frames, width, height, Fraction(rate)


def blend_plan(rows, total):
    """For each output frame: [(piece, frame in piece, weight)], cross-fading linearly where two pieces overlap."""
    plan = []
    for f in range(total):
        holders = [(k, f - start) for k, (start, length) in enumerate(rows) if start <= f < start + length]
        if len(holders) == 1:
            plan.append([(holders[0][0], holders[0][1], 1.)])
            continue
        (a, fa), (b, fb) = holders[-2], holders[-1]
        first, second = rows[a], rows[b]
        width = first[0] + first[1] - second[0]          # the shared frames
        weight = (f - second[0] + 1) / (width + 1)
        plan.append([(a, fa, 1. - weight), (b, fb, weight)])
    return plan


def feather_mask(w, h, box, edge=6):
    """1 inside `box` (x, y, width, height) fading to 0 over `edge` pixels at its inner border, 0 outside."""
    import numpy as np
    x, y, bw, bh = box
    x, y = max(0, x), max(0, y)
    bw, bh = min(bw, w - x), min(bh, h - y)       # a box running past the frame is cut at its edge
    mask = np.zeros((h, w), np.float32)
    ys = np.minimum(np.arange(bh) + 1, np.arange(bh)[::-1] + 1)
    xs = np.minimum(np.arange(bw) + 1, np.arange(bw)[::-1] + 1)
    inner = np.minimum.outer(ys, xs).astype(np.float32)
    # a side that touches the frame's own edge needs no fade there
    if y == 0:
        inner[:edge] = np.maximum(inner[:edge], edge)
    if y + bh == h:
        inner[-edge:] = np.maximum(inner[-edge:], edge)
    if x == 0:
        inner[:, :edge] = np.maximum(inner[:, :edge], edge)
    if x + bw == w:
        inner[:, -edge:] = np.maximum(inner[:, -edge:], edge)
    mask[y:y + bh, x:x + bw] = np.clip(inner / edge, 0, 1)
    return mask[..., None]


def probe_count(path):
    import av
    with av.open(str(path)) as container:
        return sum(1 for _ in container.decode(container.streams.video[0]))


def join(parts, rows, source, out, width, height, under=None, hold=0):
    """The pieces at width x height, seams cross-faded (blend_plan), with the take's sound and saved tags copied
    as is. `parts` lists each piece's file, in the order of `rows` (start, length). `under` is (box, keep): the
    take's own picture, scaled into `box` (x, y, w, h), shows through inside `keep` (a box), its border feathered;
    expand frame keeps the original exact this way, relight hides its light ball. The first `hold` frames take the
    generated picture of frame `hold` (the first latent frames of an outpaint came out with a jump)."""
    import av
    import numpy as np
    from .comfy_metadata import _copy_stream
    out = Path(out)
    total = probe_count(source)
    plan = blend_plan(rows, total)
    temporary = out.with_name('.effect-%s.mp4' % uuid.uuid4().hex)
    loaded = {}

    def frames(k):
        if k not in loaded:
            for old in [key for key in loaded if key < k - 1]:
                del loaded[old]
            with av.open(str(parts[k])) as piece:
                loaded[k] = [f.to_ndarray(width=width, height=height, format='rgb24', interpolation='LANCZOS')
                             for f in piece.decode(piece.streams.video[0])]
            if len(loaded[k]) < rows[k][1]:
                raise EffectError('A piece of the effect came back short (%d of %d frames)' % (len(loaded[k]), rows[k][1]))
        return loaded[k]
    import contextlib
    try:
        with contextlib.ExitStack() as stack:
            reader = stack.enter_context(av.open(str(source)))
            writer = stack.enter_context(av.open(str(temporary), 'w', format='mp4',
                                                 options={'movflags': 'use_metadata_tags+faststart'}))
            for key, value in reader.metadata.items():   # the take's graph rides along, so Another take still works
                writer.metadata[key] = value
            rate = reader.streams.video[0].average_rate or 24
            picture = writer.add_stream('libx264', rate=rate)
            picture.width, picture.height, picture.pix_fmt = width, height, 'yuv420p'
            picture.options = {'crf': '16', 'preset': 'medium'}
            sound_in = next(iter(reader.streams.audio), None)
            sound_out = _copy_stream(writer, sound_in) if sound_in is not None else None
            originals, mask = None, None
            if under is not None:
                original_reader = stack.enter_context(av.open(str(source)))
                box, keep = under[:2]
                match = len(under) > 2 and under[2]
                originals = (f.to_ndarray(width=box[2], height=box[3], format='rgb24', interpolation='LANCZOS')
                             for f in original_reader.decode(original_reader.streams.video[0]))
                edge = max(6, min(keep[2], keep[3]) // 4) if match else 6
                mask = feather_mask(width, height, keep, edge=edge)
                ring = None
                if match:   # the generated picture just around the patch, where the original's colours are matched to it
                    grown = feather_mask(width, height, (max(0, keep[0] - edge), max(0, keep[1] - edge),
                                                         keep[2] + 2 * edge, keep[3] + 2 * edge), edge=1)[..., 0]
                    ring = (grown > 0) & (mask[..., 0] == 0)
            for index, mix in enumerate(plan):
                if index < hold < len(plan):
                    mix = plan[hold]
                if len(mix) == 1:
                    array = frames(mix[0][0])[mix[0][1]]
                else:
                    array = sum(frames(k)[i].astype(np.float32) * w for k, i, w in mix)
                    array = np.clip(array + .5, 0, 255).astype(np.uint8)
                if originals is not None:
                    x, y, bw, bh = box
                    picture_under = np.zeros_like(array)
                    picture_under[y:y + bh, x:x + bw] = next(originals)
                    if ring is not None and ring.any():
                        gain = (array[ring].astype(np.float32).mean(0) + 1) / (picture_under[ring].astype(np.float32).mean(0) + 1)
                        picture_under = np.clip(picture_under * np.clip(gain, .25, 4), 0, 255)
                    array = np.clip(array * (1 - mask) + picture_under * mask + .5, 0, 255).astype(np.uint8)
                image = av.VideoFrame.from_ndarray(np.ascontiguousarray(array), format='rgb24').reformat(format='yuv420p')
                image.pts, image.time_base = index, Fraction(1) / Fraction(rate)
                for packet in picture.encode(image):
                    writer.mux(packet)
            for packet in picture.encode(None):
                writer.mux(packet)
            if sound_out is not None:
                for packet in reader.demux(sound_in):
                    if packet.dts is None:
                        continue
                    packet.stream = sound_out
                    writer.mux(packet)
        temporary.replace(out)
    finally:
        temporary.unlink(missing_ok=True)
    return out


def _call(url, method, path, body=None, timeout=60):
    import urllib.request
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url + path, method=method, data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b'{}')


def missing_nodes(url):
    info = _call(url, 'GET', '/object_info')
    return [n for n in NODES if n not in info]


def _saved_video(history, output_root):
    """The file a finished prompt saved, from ComfyUI's history row. LoadVideo lists its input clip there too, so only
    rows saved to the output folder count, the Save node's first."""
    outputs = history.get('outputs') or {}
    for name in sorted(outputs, key=lambda n: n != 'save'):
        node = outputs[name]
        for key in ('images', 'videos', 'gifs', 'animated'):
            for row in node.get(key) or ():
                if (isinstance(row, dict) and row.get('type', 'output') == 'output'
                        and str(row.get('filename', '')).lower().endswith(('.mp4', '.webm', '.mov'))):
                    return Path(output_root) / (row.get('subfolder') or '') / row['filename']
    return None


def apply(url, output_root, input_root, identity, effect, listing, update=lambda **values: None,
          wait=4 * 3600, poll=3., options=None):
    """Runs one effect on a saved take and puts the result in its place. Returns the take's new Report Card.
    `options`: relight's light and direction, expand's shape, and an optional description (`text`)."""
    from .report_card import take_folder, build, FILE
    if effect not in EFFECTS:
        raise EffectError('Unknown effect')
    options = check_options(effect, options)
    base = find_base(listing)
    gone = [part for part, name in base.items() if not name]
    if gone:
        raise EffectError('LTX 2.5 is not fully installed (missing: %s).' % ', '.join(gone))
    lora = find_lora(listing, effect)
    if not lora:
        raise EffectError('Download the %s add-on first.' % EFFECTS[effect]['label'])
    lacking = missing_nodes(url)
    if lacking:
        raise EffectError('This ComfyUI is too old for effects (missing %s). Update ComfyUI.' % ', '.join(lacking))
    folder = take_folder(output_root, identity)
    original = folder / ORIGINAL
    source = original if original.is_file() else folder / 'video.mp4'
    if not source.is_file():
        raise EffectError('The take has no video')
    frames, width, height, _ = probe(source)
    w, h, out_w, out_h = pass_size(effect, width, height, options)
    prep = EFFECTS[effect].get('prep')
    expand = prep == 'expand'
    under, hold = None, 0
    if expand:
        box = fit_box(width, height, w, h)
        if box[2] >= w and box[3] >= h:
            raise EffectError('The take already has that shape.')
        out_w, out_h, box = expanded_size(width, height, w, h, box)
        under, hold = (box, box), HOLD_START
    elif prep == 'relight':
        side, margin = ball_box(w)
        scale_x, scale_y = out_w / w, out_h / h
        pad = 4
        keep = (int((w - margin - side - pad) * scale_x), int(max(0, margin - pad) * scale_y),
                int((side + 2 * pad) * scale_x) + 1, int((side + 2 * pad) * scale_y) + 1)
        under = ((0, 0, out_w, out_h), keep, True)
    cards = previous_cards(output_root, folder)
    prepare = preparer(effect, width, height, w, h, options)
    text = prompt_text(effect, options, options.get('text'))
    plan = pieces(frames, w, h)
    run = uuid.uuid4().hex[:10]
    staging = Path(input_root) / 'eclipse-effects'
    staging.mkdir(parents=True, exist_ok=True)
    made, staged = [], []
    try:
        update(phase='rendering', pieces=len(plan), done=0)
        for number, (start, length) in enumerate(plan):
            name = '%s-%02d.mp4' % (run, number)
            staged.append(cut(source, staging / name, start, length, (w, h), prepare, scaled=not expand))
            g = graph(base, lora, text, 'eclipse-effects/' + name, 0, length, w, h,
                      'eclipse-effects/%s-%02d-out' % (run, number), negative=EFFECTS[effect].get('negative', ''))
            prompt = _call(url, 'POST', '/prompt', dict(prompt=g)).get('prompt_id')
            if not prompt:
                raise EffectError('ComfyUI did not take the effect')
            deadline = time.monotonic() + wait
            while True:
                if time.monotonic() > deadline:
                    raise TimeoutError('The effect took longer than %d hours' % (wait // 3600))
                time.sleep(poll)
                history = _call(url, 'GET', '/history/' + prompt).get(prompt)
                if not history:
                    continue
                status = (history.get('status') or {}).get('status_str')
                if status and status != 'success':
                    raise EffectError('The effect stopped in ComfyUI (%s).' % status)
                path = _saved_video(history, output_root)
                if path is None:
                    if (history.get('status') or {}).get('completed'):
                        raise EffectError('The effect finished without a video')
                    continue
                made.append(path)
                break
            update(done=number + 1)
        update(phase='joining')
        result = folder / 'video.effect.mp4'
        join(made, plan, source, result, out_w, out_h, under=under, hold=hold)
        if not original.is_file():
            (folder / 'video.mp4').replace(original)
        result.replace(folder / 'video.mp4')
        (folder / STATE).write_text(json.dumps(dict(effect=effect, label=EFFECTS[effect]['label'], options=options,
                                                    at=time.time())), encoding='utf-8')
    finally:
        for path in staged:
            Path(path).unlink(missing_ok=True)
        for path in made:
            Path(path).unlink(missing_ok=True)
    report = build(output_root, input_root, identity, cards)
    report['effect'] = effect
    (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def undo(output_root, input_root, identity):
    """Puts the take's original back; returns its Report Card."""
    from .report_card import take_folder, build, FILE
    folder = take_folder(output_root, identity)
    original = folder / ORIGINAL
    if not original.is_file():
        raise EffectError('This take has no effect to undo')
    cards = previous_cards(output_root, folder)
    original.replace(folder / 'video.mp4')
    (folder / STATE).unlink(missing_ok=True)
    report = build(output_root, input_root, identity, cards)
    (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def applied(output_root, identity):
    from .report_card import take_folder
    try:
        path = take_folder(output_root, identity) / STATE
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
    except (OSError, ValueError):
        return None


def catalogue(listing):
    """What the Effects menu shows: each effect, whether its add-on is on disk, and whether LTX 2.5 is."""
    base = find_base(listing)
    return dict(base=all(base.values()), missing=[p for p, n in base.items() if not n],
                effects=[dict(id=key, label=row['label'], zh=row['zh'], tip=row['tip'], bytes=row['bytes'],
                              group=row.get('group', 'clean'), prep=row.get('prep'),
                              installed=bool(find_lora(listing, key)),
                              page='https://huggingface.co/' + row['repo'])
                         for key, row in EFFECTS.items() if not row.get('hidden')],
                lights=LIGHTS, directions=list(DIRECTIONS), shapes=list(SHAPES))


def download(effect, lora_root):
    """Fetches an effect's add-on into loras/LTX/2.5. The repos are gated: the Hugging Face account signed in on this
    computer must have accepted the licence on the add-on's page."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.utils import GatedRepoError, RepositoryNotFoundError
    row = EFFECTS[effect]
    target = Path(lora_root) / 'LTX' / row.get('version', '2.5')
    target.mkdir(parents=True, exist_ok=True)
    try:
        path = hf_hub_download(row['repo'], row['file'], local_dir=str(target))
    except (GatedRepoError, RepositoryNotFoundError) as error:
        raise EffectError('Hugging Face refused the download. Open https://huggingface.co/%s while signed in, press '
                          '"Agree and Access", then try again.' % row['repo']) from error
    return path


_runs, _runs_lock = {}, threading.Lock()
_busy = threading.Lock()


def _start(kind, identity, work):
    from .activity import track
    run = uuid.uuid4().hex[:12]
    state = dict(id=run, kind=kind, take=identity, phase='queued', error=None, report=None)
    with _runs_lock:
        _runs[run] = state

    def set_(**values):
        with _runs_lock:
            state.update(values)

    def go():
        try:
            with _busy, track('effect', work['text']):
                set_(**work['run'](set_))
        except Exception as error:  # noqa: BLE001 - shown on the run, never raised into the server
            set_(phase='failed', error=str(error) or type(error).__name__)
    threading.Thread(target=go, name='eclipse-effect', daemon=True).start()
    return dict(state)


def run_state(run):
    with _runs_lock:
        state = _runs.get(run)
        return None if state is None else json.loads(json.dumps(state))


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_effects', False):
        return
    server._freevideo_effects = True
    listing = folder_paths.get_filename_list

    def allowed(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/effects')
    async def effects_list(request):
        """The Effects menu, with the take's applied effect when ?take= is given; ?run= reads a running effect."""
        run = request.query.get('run')
        if run:
            state = run_state(run)
            if state is None:
                return web.json_response(dict(error='Unknown run'), status=404)
            return web.json_response(state, headers={'Cache-Control': 'no-store'})
        body = await asyncio.to_thread(catalogue, listing)
        take = request.query.get('take')
        if take:
            try:
                body['applied'] = applied(folder_paths.get_output_directory(), take)
            except (ValueError, TypeError):
                body['applied'] = None
        return web.json_response(body, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/effects')
    async def effects_apply(request):
        allowed(request)
        try:
            body = await request.json()
            effect, identity = body.get('effect'), body.get('id')
            if effect not in EFFECTS or not isinstance(identity, str):
                raise ValueError('Give a take id and a known effect')
            options = check_options(effect, body.get('options'))
            from .report_card import take_folder
            take_folder(folder_paths.get_output_directory(), identity)
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        url = 'http://127.0.0.1:%d' % server.port

        def work(set_):
            report = apply(url, folder_paths.get_output_directory(), folder_paths.get_input_directory(), identity,
                           effect, listing, set_, options=options)
            return dict(phase='complete', report=report)
        state = _start('apply', identity, dict(text='%s: %s' % (EFFECTS[effect]['label'], identity), run=work))
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/effects/download')
    async def effects_download(request):
        allowed(request)
        try:
            body = await request.json()
            effect = body.get('effect')
            if effect not in EFFECTS:
                raise ValueError('Unknown effect')
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        root = folder_paths.get_folder_paths('loras')[0]

        def work(set_):
            set_(phase='downloading')
            download(effect, root)
            return dict(phase='complete')
        state = _start('download', None, dict(text='Downloading %s' % EFFECTS[effect]['label'], run=work))
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/effects/undo')
    async def effects_undo(request):
        allowed(request)
        try:
            body = await request.json()
            report = await asyncio.to_thread(undo, folder_paths.get_output_directory(),
                                             folder_paths.get_input_directory(), body.get('id'))
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})
