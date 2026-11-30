"""Effects on a finished take (fork addition): clean-up passes that run on LTX 2.5 with Lightricks' IC-LoRAs.

The picture of the take is the guide of an IC-LoRA (refine details, restore, unblur, remove compression), so the
shot, the movement and the faces stay where they were and only the look changes. The take's own sound is kept as is.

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
LORA_SUBFOLDER = ('LTX', '2.5')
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
}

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


def graph(base, lora, text, video, start, length, width, height, prefix, seed=SEED):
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
    g.update(encode('neg', ''))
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


def cut(source, out, start, length):
    """Frames start..start+length of a take as their own nearly lossless clip, so ComfyUI loads one piece, not the
    whole take, for each pass."""
    import av
    with av.open(str(source)) as reader, av.open(str(out), 'w', format='mp4') as writer:
        stream = reader.streams.video[0]
        rate = stream.average_rate or 24
        picture = writer.add_stream('libx264', rate=rate)
        picture.width, picture.height, picture.pix_fmt = stream.codec_context.width, stream.codec_context.height, 'yuv420p'
        picture.options = {'crf': '8', 'preset': 'fast'}
        index = 0
        for number, frame in enumerate(reader.decode(stream)):
            if number < start:
                continue
            if number >= start + length:
                break
            image = frame.reformat(format='yuv420p')
            image.pts, image.time_base = index, Fraction(1) / Fraction(rate)
            index += 1
            for packet in picture.encode(image):
                writer.mux(packet)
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


def join(parts, rows, source, out, width, height):
    """The pieces at the take's own size, seams cross-faded (blend_plan), with the take's sound and saved tags copied
    as is. `parts` lists each piece's file, in the order of `rows` (start, length)."""
    import av
    import numpy as np
    from .comfy_metadata import _copy_stream
    out = Path(out)
    total = rows[-1][0] + rows[-1][1]
    plan = blend_plan(rows, total)
    temporary = out.with_name('.effect-%s.mp4' % uuid.uuid4().hex)
    loaded = {}

    def frames(k):
        if k not in loaded:
            for old in [key for key in loaded if key < k - 1]:
                del loaded[old]
            with av.open(str(parts[k])) as piece:
                loaded[k] = [f.to_ndarray(width=width, height=height, format='rgb24')
                             for f in piece.decode(piece.streams.video[0])]
            if len(loaded[k]) < rows[k][1]:
                raise EffectError('A piece of the effect came back short (%d of %d frames)' % (len(loaded[k]), rows[k][1]))
        return loaded[k]
    try:
        with av.open(str(source)) as reader, av.open(str(temporary), 'w', format='mp4',
                                                     options={'movflags': 'use_metadata_tags+faststart'}) as writer:
            for key, value in reader.metadata.items():   # the take's graph rides along, so Another take still works
                writer.metadata[key] = value
            rate = reader.streams.video[0].average_rate or 24
            picture = writer.add_stream('libx264', rate=rate)
            picture.width, picture.height, picture.pix_fmt = width, height, 'yuv420p'
            picture.options = {'crf': '16', 'preset': 'medium'}
            sound_in = next(iter(reader.streams.audio), None)
            sound_out = _copy_stream(writer, sound_in) if sound_in is not None else None
            for index, mix in enumerate(plan):
                if len(mix) == 1:
                    array = frames(mix[0][0])[mix[0][1]]
                else:
                    array = sum(frames(k)[i].astype(np.float32) * w for k, i, w in mix)
                    array = np.clip(array + .5, 0, 255).astype(np.uint8)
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
          wait=4 * 3600, poll=3.):
    """Runs one effect on a saved take and puts the result in its place. Returns the take's new Report Card."""
    from .report_card import take_folder, build, FILE
    if effect not in EFFECTS:
        raise EffectError('Unknown effect')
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
    w, h = size(width, height)
    plan = pieces(frames, w, h)
    run = uuid.uuid4().hex[:10]
    staging = Path(input_root) / 'eclipse-effects'
    staging.mkdir(parents=True, exist_ok=True)
    made, staged = [], []
    try:
        update(phase='rendering', pieces=len(plan), done=0)
        for number, (start, length) in enumerate(plan):
            name = '%s-%02d.mp4' % (run, number)
            staged.append(cut(source, staging / name, start, length))
            g = graph(base, lora, EFFECTS[effect]['text'], 'eclipse-effects/' + name, 0, length, w, h,
                      'eclipse-effects/%s-%02d-out' % (run, number))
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
        join(made, plan, source, result, width, height)
        if not original.is_file():
            (folder / 'video.mp4').replace(original)
        result.replace(folder / 'video.mp4')
        (folder / STATE).write_text(json.dumps(dict(effect=effect, label=EFFECTS[effect]['label'], at=time.time())),
                                    encoding='utf-8')
    finally:
        for path in staged:
            Path(path).unlink(missing_ok=True)
        for path in made:
            Path(path).unlink(missing_ok=True)
    report = build(output_root, input_root, identity)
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
    original.replace(folder / 'video.mp4')
    (folder / STATE).unlink(missing_ok=True)
    report = build(output_root, input_root, identity)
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
                              installed=bool(find_lora(listing, key)),
                              page='https://huggingface.co/' + row['repo']) for key, row in EFFECTS.items()])


def download(effect, lora_root):
    """Fetches an effect's add-on into loras/LTX/2.5. The repos are gated: the Hugging Face account signed in on this
    computer must have accepted the licence on the add-on's page."""
    from huggingface_hub import hf_hub_download
    from huggingface_hub.utils import GatedRepoError, RepositoryNotFoundError
    row = EFFECTS[effect]
    target = Path(lora_root).joinpath(*LORA_SUBFOLDER)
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
            from .report_card import take_folder
            take_folder(folder_paths.get_output_directory(), identity)
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        url = 'http://127.0.0.1:%d' % server.port

        def work(set_):
            report = apply(url, folder_paths.get_output_directory(), folder_paths.get_input_directory(), identity,
                           effect, listing, set_)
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
