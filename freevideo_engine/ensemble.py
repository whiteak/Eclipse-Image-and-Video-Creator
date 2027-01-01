"""Ensemble shot (fork addition): two or more cast characters in one shot with both faces held.

The setup that first got two faces over the 0.72 bar (28 Nov 2026, door shot: Scarlett 0.85, James 0.73), run in
Eclipse's own ComfyUI with its native MiniMax H3 nodes:
- the H3 hybrid model: FL2VA weights with the Ref2VA adaLN projections of blocks 25-49 (build_hybrid makes it from the
  two official pruned int8 files, byte for byte, in seconds);
- each cast card's face photo, second photo (identity anchor) and outfit still as reference pictures;
- the opening picture pinned as frame 0 (MiniMaxH3AddGuide);
- dark pixels of the opening and outfit pictures cleared of colour cast first (a plum cast in the source blacks came
  out as a purple dress).
Character LoRAs are not used: in two-person shots they pull the picture off the opening frame and blend faces.
"""
import json
import re
import shutil
import struct
from pathlib import Path

HYBRID = 'minimax_h3_hybrid_fl2va_ref2va_b25-49_int8_convrot.safetensors'
FL2VA = 'minimax_h3_fl2va_pruned_int8_convrot.safetensors'
REF2VA = 'minimax_h3_ref2va_pruned_int8_convrot.safetensors'
ENCODER = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'
VIDEO_VAE = 'minimax_h3_video_vae_fp16.safetensors'
AUDIO_VAE = 'minimax_h3_audio_vae_fp32.safetensors'
TURBO = 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'
# LightX2V Turbo Fusion 8-step (MiniMax H3 Community Licence, as H3). 8 Dec 2026 PC test, one 5 s cast shot: 2.4x faster
# than 20 steps with faces as good (AuraFace mean 0.794 vs 0.771). Used for drafts when it is in models/loras; its adaLN
# layers do not load on the int8 files (attention/MLP do), which still rendered clean. Euler, video shift 12, audio 3.
FUSION = 'minimax_h3_ref2v_turbo_fusion_8step_v1.0_comfyui.safetensors'
MAX_REFERENCES = 9          # the H3 reference node takes up to nine pictures
MAX_VOICES = 3      # voice clips one shot carries (the model limit, as the director uses)
HYBRID_BLOCKS = range(25, 50)


def build_hybrid(folder):
    """Writes HYBRID beside FL2VA and REF2VA in `folder`: a copy of FL2VA with 50 tensors overwritten from REF2VA
    (same names, shapes and dtypes, so the safetensors header is unchanged). Returns the path."""
    folder = Path(folder)
    out = folder / HYBRID
    if out.is_file():
        return out

    def header(path):
        with open(path, 'rb') as stream:
            size = struct.unpack('<Q', stream.read(8))[0]
            return json.loads(stream.read(size)), 8 + size
    take = re.compile(r'blocks\.(\d+)\.adaln_proj\.linear\.(weight|bias)$')
    fl, ref = folder / FL2VA, folder / REF2VA
    ha, base_a = header(fl)
    hb, base_b = header(ref)
    keys = [k for k in ha if k != '__metadata__' and (m := take.match(k)) and int(m.group(1)) in HYBRID_BLOCKS]
    if len(keys) != 2 * len(HYBRID_BLOCKS) or any(ha[k]['dtype'] != hb[k]['dtype'] or ha[k]['shape'] != hb[k]['shape'] for k in keys):
        raise ValueError('The two H3 files do not have matching adaLN layers.')
    part = out.with_name(out.name + '.part')
    shutil.copyfile(fl, part)
    with open(ref, 'rb') as src, open(part, 'r+b') as dst:
        for k in keys:
            (a0, a1), (b0, b1) = ha[k]['data_offsets'], hb[k]['data_offsets']
            src.seek(base_b + b0)
            dst.seek(base_a + a0)
            dst.write(src.read(b1 - b0))
    part.replace(out)
    return out


def neutral_blacks(source, target):
    """Copies a picture with the colour taken out of its dark pixels (value under 60, easing back to full colour by
    110), so skin and lights keep their colour and black clothes stay black."""
    import numpy as np
    from PIL import Image
    hsv = np.array(Image.open(source).convert('RGB').convert('HSV')).astype(np.float32)
    keep = np.clip((hsv[..., 2] - 60) / 50, 0, 1)
    hsv[..., 1] *= .25 + .75 * keep
    Image.fromarray(hsv.astype(np.uint8), 'HSV').convert('RGB').save(target)
    return target


def neutral_copy(input_root, name):
    """The input name of a neutral-black copy of an input picture (neutral_blacks), made once under
    input/freevideo/ensemble/ and named by the picture's content."""
    import hashlib
    input_root = Path(input_root)
    source = (input_root / name).resolve()
    if not source.is_relative_to(input_root.resolve()) or not source.is_file():
        raise ValueError('Picture not found in the input folder: %s' % name)
    folder = input_root / 'freevideo' / 'ensemble'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ('neutral-%s.png' % hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    if not target.is_file():
        neutral_blacks(source, target)
    return target.relative_to(input_root).as_posix()


def card_pictures(card, link=None):
    """(face, second photo, outfit still) input names of a character card; any may be None."""
    by_label = {}
    for image in card.get('images') or ():
        name = ((image or {}).get('media') or {}).get('file')
        if isinstance(name, str):
            by_label.setdefault(image.get('label'), name)
    frames = (link or {}).get('first_frames') or {}
    outfit = frames.get('waist') or frames.get('default') or by_label.get('front')
    return by_label.get('face') or by_label.get('front'), by_label.get('other'), outfit


def card_voice(card):
    """The input name of a character card's voice clip (a 2-15 s WAV), or None."""
    name = (((card.get('voice') or {}).get('clip')) or {}).get('file')
    return name if isinstance(name, str) else None


MAX_PEOPLE = 4      # 1 opening + 4 faces fit the nine pictures with room for seconds; three hold faces best
TRAITS = 200        # characters of a card's description written after the name


def traits(card):
    """The card's description, trimmed to about TRAITS characters at a sentence or comma boundary; '' when it has none.
    H3 Ref2V guides (stable-diffusion-art.com, malcolmrey) and the Films path agree: a name plus a picture alone often
    gives a generic or swapped face, the written traits help hold it (11 Dec 2026)."""
    text = re.sub(r'\s+', ' ', str(card.get('description') or '')).strip().rstrip('.')
    if len(text) <= TRAITS:
        return text
    cut = text[:TRAITS]
    for mark in ('. ', ', ', '; '):
        if mark in cut:
            return cut[:cut.rfind(mark)].rstrip(' .,;')
    return cut[:cut.rfind(' ')].rstrip(' .,;') if ' ' in cut else cut


def picture_plan(cards, links, opening):
    """(pictures, roles, outfit_only): the reference pictures in order, each card's {face, second, outfit} picture
    numbers (outfit may equal face), and the names that are outfit stills only (never a face).

    Filled in passes, every face before any second photo, every second before any outfit: filling person by person ran
    out of the nine slots, so a third person lost their outfit and a fourth crashed with no face at all (11 Dec 2026).
    Duplicates go within a card first, so a second photo that is the face file is never labelled as a second face."""
    wanted = []
    for card in cards:
        face, second, outfit = card_pictures(card, links.get(card['id']))
        if face is None:
            raise ValueError('%s has no face or front photo on the card.' % card['name'])
        wanted.append(dict(face=face, second=second if second != face else None,
                           outfit=outfit if outfit != face else None, doubles=outfit == face))
    pictures = [opening]
    for role in ('face', 'second', 'outfit'):
        for want in wanted:
            name = want[role]
            if name and name not in pictures and len(pictures) < MAX_REFERENCES:
                pictures.append(name)
    roles = []
    for want in wanted:
        number = {role: pictures.index(want[role]) + 1 for role in ('face', 'second', 'outfit')
                  if want[role] and want[role] in pictures}
        if 'face' not in number:
            raise ValueError('Too many pictures for one shot.')
        if want['doubles']:
            number['outfit'] = number['face']
        roles.append(number)
    faces = {want['face'] for want in wanted} | {want['second'] for want in wanted if want['second']}
    outfit_only = {want['outfit'] for want in wanted if want['outfit'] and want['outfit'] not in faces}
    return pictures, roles, outfit_only


def plan(cards, links, opening, voices=False, text=''):
    """The reference pictures in order (opening first) and the subject definitions that name them; with `voices`,
    each card's voice clip is named as <Audio N> (plan 6.4; card_voice gives the files, in the same order). `text`, the
    user's prompt, may place a named person on the left or right of the frame."""
    from .agent.screen import side_of
    pictures, roles, _ = picture_plan(cards, links, opening)
    lines, heard = [], 0
    for number, (card, role) in enumerate(zip(cards, roles), 1):
        words = '<Subject %d> is %s' % (number, card['name'])
        if traits(card):
            words += ' (%s)' % traits(card)
        words += ': face <Picture %d>' % role['face']
        if 'second' in role:
            words += ' and <Picture %d>' % role['second']
        if 'outfit' in role:
            words += ', outfit exactly as in <Picture %d>' % role['outfit']
        side = side_of(text, card['name'], [c['name'] for c in cards]) if text else None
        if side:
            words += ', on the %s of the frame' % side
        if voices and card_voice(card) and heard < MAX_VOICES:
            heard += 1
            words += ', voice <Audio %d>' % heard
        lines.append(words + '.')
    head = ('subject_definitions: ' + ' '.join(lines) + ' <Picture 1> is the first frame of [Shot 1]: the video starts '
            'exactly on <Picture 1>, with the same framing, set, light, clothes and faces, and everyone moves on from where '
            'they stand in it.\n\n')
    return pictures, head


HEADERS = re.compile(r'^(summary|retention_analysis|detailed_description):', re.M)


LAYOUTS = ('standard', 'short')


def sections(cards, text, voices=False, layout='standard'):
    """The user's plain prompt laid out as the Films path lays out a reference prompt (summary, retention_analysis,
    detailed_description), with names as <Subject N>; the same wording as Films (drama.kept_line / voice_line). Text that
    already has these headers is the user's own layout and is kept as written. The 'short' layout leaves the summary out
    and says less about each person: a community method for H3 (Ryko) to compare with the standard one."""
    from .agent.drama import kept_line, summary_of, voice_line
    from .scene_text import tag_names
    if not text.strip() or HEADERS.search(text):
        return text
    body = tag_names(text, [card['name'] for card in cards])
    opening = re.sub(r'^\[Shot 1\]\s*', '', body.strip().split('\n')[0])
    first = re.split(r'(?<=[.!?])\s', summary_of(opening), maxsplit=1)[0]
    short = layout == 'short'
    lines = ['<Subject %d> (appears in all shots): fully_preserved - face, hair and clothes.' % number if short
             else kept_line(number) for number in range(1, len(cards) + 1)]
    heard = 0
    for number, card in enumerate(cards, 1):
        if voices and card_voice(card) and heard < MAX_VOICES:
            heard += 1
            lines.append(voice_line(heard, number))
    return (('' if short else 'summary: ' + first + '\n\n') + 'retention_analysis:\n' + '\n'.join(lines) +
            '\n\ndetailed_description:\n' + body.strip())


def build_package():
    """Makes the ensemble package beside Eclipse's prepared model once (hybrid_cache): FL2VA and Ref2VA from ComfyUI's
    diffusion_models folder supply the modulation."""
    import folder_paths
    from .comfy_bridge import installation
    from .hybrid_cache import ensure
    _, machine = installation()
    fl, ref = folder_paths.get_full_path('diffusion_models', FL2VA), folder_paths.get_full_path('diffusion_models', REF2VA)
    if not fl or not ref:
        raise ValueError('Put %s and %s in ComfyUI models/diffusion_models first.' % (FL2VA, REF2VA))
    return ensure(machine['python'], machine['cache'], fl, ref)


def frames_for(seconds):
    frames = max(5, round(seconds * 24))
    return frames + (5 - frames % 17) % 17   # H3 takes 17n + 5 frames


def graph(prompt, pictures, width, height, seconds, seed, *, steps=20, turbo=False, fusion=False, prefix='ensemble/shot'):
    """The ComfyUI API prompt for one ensemble shot. `pictures` are input names, the opening picture first. `turbo` is
    a draft: the Turbo Fusion LoRA at 8 steps when `fusion`, else the older 4-step turbo LoRA."""
    fusion = bool(turbo and fusion)
    model = ['shift', 0] if fusion else ['turbo', 0] if turbo else ['unet', 0]
    g = {
        'unet': dict(class_type='UNETLoader', inputs=dict(unet_name=HYBRID, weight_dtype='default')),
        'clip': dict(class_type='CLIPLoader', inputs=dict(clip_name=ENCODER, type='minimax', device='default')),
        'vae': dict(class_type='VAELoader', inputs=dict(vae_name=VIDEO_VAE)),
        'avae': dict(class_type='VAELoader', inputs=dict(vae_name=AUDIO_VAE)),
        'noise': dict(class_type='RandomNoise', inputs=dict(noise_seed=seed)),
        'sampler': dict(class_type='KSamplerSelect', inputs=dict(sampler_name='euler' if fusion else 'res_multistep')),
        'sched': dict(class_type='BasicScheduler', inputs=dict(model=model, scheduler='simple',
                                                               steps=8 if fusion else 4 if turbo else steps, denoise=1.)),
        'anchor': dict(class_type='MiniMaxH3AddGuide', inputs=dict(positive=['ref', 0], latent=['ref', 1], frame_idx=0, vae=['vae', 0], image=['img0', 0])),
        'guider': dict(class_type='BasicGuider', inputs=dict(model=model, conditioning=['anchor', 0])),
        'sample': dict(class_type='SamplerCustomAdvanced', inputs=dict(noise=['noise', 0], guider=['guider', 0], sampler=['sampler', 0],
                                                                        sigmas=['sched', 0], latent_image=['ref', 1])),
        'dec': dict(class_type='VAEDecode', inputs=dict(samples=['sample', 0], vae=['vae', 0])),
        'adec': dict(class_type='VAEDecodeAudio', inputs=dict(samples=['sample', 0], vae=['avae', 0])),
        'video': dict(class_type='CreateVideo', inputs=dict(images=['dec', 0], audio=['adec', 0], fps=24)),
        'save': dict(class_type='SaveVideo', inputs=dict(video=['video', 0], filename_prefix=prefix, format='auto', codec='auto')),
    }
    if turbo:
        g['turbo'] = dict(class_type='LoraLoaderModelOnly', inputs=dict(model=['unet', 0], lora_name=FUSION if fusion else TURBO,
                                                                       strength_model=1.))
    if fusion:
        g['shift'] = dict(class_type='MiniMaxH3SigmaShift', inputs=dict(model=['turbo', 0], shift_video=12., shift_audio=3.))
    ref = {'clip': ['clip', 0], 'vae': ['vae', 0], 'audio_vae': ['avae', 0], 'prompt': prompt, 'width': width, 'height': height,
           'length': frames_for(seconds), 'ref_image_size': 'match'}
    for i, name in enumerate(pictures):
        g['img%d' % i] = dict(class_type='LoadImage', inputs=dict(image=name))
        ref['ref_images.ref_image_%d' % i] = ['img%d' % i, 0]
    g['ref'] = dict(class_type='MiniMaxH3ReferenceToVideo', inputs=ref)
    return g


def prepare(output_root, input_root, card_ids, opening, text, voices=False, seconds=10., interaction=None, layout='standard'):
    """(reference picture names, full prompt, cards) for the cards (ids, in order) and the opening picture (an input
    name). Speech, timed lines and an interaction's beats (plan 6.2, between the first two people) are put in H3's
    notation first (scene_text): added after the finished prompt, the beats came after the music section and their times
    were never converted. The opening picture and outfit stills are replaced by neutral-black copies under input/freevideo/ensemble/."""
    input_root = Path(input_root)
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    cards = []
    for identity in card_ids:
        card = json.loads((store / (identity + '.json')).read_text(encoding='utf-8'))['card']
        if card.get('kind') != 'character':
            raise ValueError('%s is not a character card.' % card.get('name'))
        cards.append(card)
    if len(cards) < 2:
        raise ValueError('An ensemble shot needs at least two character cards.')
    if len(cards) > MAX_PEOPLE:
        raise ValueError('An Ensemble shot holds up to four people; three is the most reliable.')
    from .lora_studio.cast_loras import read_links
    links = read_links(input_root)
    pictures, head = plan(cards, links, opening, voices, text)
    # Only the opening picture and outfit-only stills get neutral blacks: a face picture doubling as the outfit (no LoRA
    # frames, front photo only) was swapped for its neutral copy before (11 Dec 2026).
    outfits = picture_plan(cards, links, opening)[2]
    for i, name in enumerate(pictures):
        if i == 0 or name in outfits:
            pictures[i] = neutral_copy(input_root, name)
        elif not (input_root / name).resolve().is_relative_to(input_root.resolve()) or not (input_root / name).is_file():
            raise ValueError('Picture not found in the input folder: %s' % name)
    from .scene_text import scene
    names = [card['name'] for card in cards]
    beats = ''
    if interaction:
        from .interactions import beats as interaction_beats
        beats = interaction_beats(interaction, names[0], names[1], seconds)
    return pictures, head + sections(cards, scene(text, names, seconds, beats), voices, layout), cards


class Runs:
    """Ensemble shots of this server session, by id, each on its own thread (ComfyUI's queue runs them in order)."""

    def __init__(self):
        import threading
        self.lock, self.runs = threading.Lock(), {}

    def start(self, url, output_root, input_root, body):
        import threading
        import uuid
        identity = uuid.uuid4().hex[:12]
        state = dict(id=identity, phase='queued', video=None, report=None, error=None)
        with self.lock:
            self.runs[identity] = state
        threading.Thread(target=self._run, args=(state, url, output_root, input_root, body), name='eclipse-ensemble', daemon=True).start()
        return dict(state)

    def get(self, identity):
        with self.lock:
            state = self.runs.get(identity)
            return None if state is None else dict(state)

    def _run(self, state, url, output_root, input_root, body):
        from .activity import track
        try:
            with track('ensemble', 'Ensemble shot · ' + str(body.get('prompt') or '')[:80]):
                state.update(takes(url, output_root, input_root, body, state['id'], lambda **v: state.update(v)))
        except Exception as error:  # noqa: BLE001 - shown on the run, never raised into the server
            state.update(phase='failed', error=str(error) or type(error).__name__)


def takes(url, output_root, input_root, body, identity, update=lambda **v: None):
    """Several seeds of one ensemble shot (body 'takes', 1-4), best first by their Report Cards: not every seed holds
    both faces (door shot: two of three did), so a few takes and the best kept is the reliable way."""
    from .report_card import score
    count, seed = int(body.get('takes', 1)), int(body.get('seed', 111))
    done = []
    for number in range(count):
        update(take_number=number + 1, takes_planned=count)
        result = run(url, output_root, input_root, dict(body, seed=seed + 1000 * number), '%s-%d' % (identity, number), update)
        done.append(result)
        update(results=[dict(take=r.get('take'), video=r['video'], passed=r['report']['passed'],
                             faces=[f.get('median') for f in r['report']['faces']]) for r in done])
    done.sort(key=lambda r: score(r['report']), reverse=True)
    best = done[0]
    return dict(best, results=[dict(take=r.get('take'), video=r['video'], passed=r['report']['passed'],
                                    faces=[f.get('median') for f in r['report']['faces']]) for r in done])


def has_fusion():
    """Whether the Turbo Fusion LoRA is in this ComfyUI's loras folder."""
    try:
        import folder_paths
        return bool(folder_paths.get_full_path('loras', FUSION))
    except Exception:
        return False


def engine_graph(prompt, pictures, width, height, seconds, seed, camera=None, voices=()):
    """The fast path: Eclipse's own video node on the ensemble package (hybrid_cache), opening picture as frame one;
    `camera` is a camera path guide clip (camera_paths.guide) given as a depth-only reference."""
    rows = [dict(file=pictures[0], role='first', enabled=True)] + [dict(file=name, role='reference', enabled=True) for name in pictures]
    rows += [dict(file=name, role='reference', enabled=True) for name in voices]   # <Audio 1..> in plan's order
    if camera:
        rows.append(dict(file=camera, role='reference', enabled=True, depth=True))
    return {'media': dict(class_type='FreeVideoMedia', inputs=dict(assets=json.dumps(rows))),
            'video': dict(class_type='FreeVideoGenerate', inputs=dict(text=prompt, width=width, height=height, seconds=seconds,
                                                                     seed=seed, media=['media', 0], model='ensemble'))}


def run(url, output_root, input_root, body, identity, update=lambda **v: None, wait=4 * 3600):
    """Queues one ensemble shot on this ComfyUI and waits. The fast path (default) runs Eclipse's engine and saves a normal
    take in Creations; engine 'comfy' runs ComfyUI's own H3 nodes and saves under output/ensemble/<id>/."""
    import time
    import urllib.request
    from datetime import datetime
    fast = body.get('engine', 'fast') == 'fast'
    # Voices only on the fast path (Eclipse's engine takes voice clips; the ComfyUI graph here carries pictures only).
    pictures, prompt, cards = prepare(output_root, input_root, body['cards'], body['opening'], body['prompt'], voices=fast,
                                      seconds=float(body.get('seconds', 10)), interaction=body.get('interaction'),
                                      layout=body.get('layout', 'standard'))
    width, height = int(body.get('width', 832)), int(body.get('height', 1472))
    seconds, seed = float(body.get('seconds', 10)), int(body.get('seed', 111))
    folder = Path(output_root) / 'ensemble' / ('%s-%s' % (datetime.now().strftime('%Y%m%d-%H%M%S'), identity))
    if fast:
        update(phase='preparing')
        build_package()
        camera = None
        if body.get('camera'):
            from .camera_paths import guide, guide_info
            camera = guide(input_root, pictures[0], body['camera'], seconds, width, height)
            if guide_info(input_root, camera).get('depth_source') != 'model':
                update(camera_note='Depth model not downloaded, so the camera move is flatter.')
        heard = [card_voice(c) for c in cards if card_voice(c)][:MAX_VOICES]
        g = engine_graph(prompt, pictures, width, height, seconds, seed, camera, heard)
        library = Path(output_root) / 'FreeVideo'
        before = set(library.glob('*/*/video.mp4'))
    else:
        g = graph(prompt, pictures, width, height, seconds, seed, turbo=body.get('quality', 'full') == 'draft', fusion=has_fusion(),
                  prefix='ensemble/%s/video' % folder.name)

    def call(method, path, payload=None):
        request = urllib.request.Request(url + path, method=method, data=None if payload is None else json.dumps(payload).encode(),
                                         headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read() or b'{}')
    prompt_id = call('POST', '/prompt', dict(prompt=g))['prompt_id']
    update(phase='rendering', prompt_id=prompt_id)
    deadline = time.monotonic() + wait
    while prompt_id not in (history := call('GET', '/history/' + prompt_id)):
        if time.monotonic() > deadline:
            raise TimeoutError('the shot took longer than %d hours' % (wait // 3600))
        time.sleep(5)
    status = history[prompt_id].get('status', {})
    if status.get('status_str') != 'success':
        raise RuntimeError('ComfyUI stopped the shot: %s' % json.dumps(status.get('messages', ''))[-400:])
    if fast:
        made = sorted(set(library.glob('*/*/video.mp4')) - before, key=lambda p: p.stat().st_mtime)
        if not made:
            raise RuntimeError('The shot finished but no take was saved.')
        take = '%s/%s' % (made[-1].parent.parent.name, made[-1].parent.name)
        update(phase='checking', video=str(made[-1]), take=take)
        from .report_card import build, trim_opening
        build(output_root, input_root, take, [c['id'] for c in cards])
        # Ensemble takes open with a two-frame blend into the shot: cut it (the original stays beside the take).
        return dict(phase='complete', video=str(made[-1]), take=take, report=trim_opening(output_root, input_root, take))
    made = sorted(folder.glob('video*.mp4'))
    if not made:
        raise RuntimeError('The shot finished but no video was saved.')
    video = folder / 'video.mp4'
    made[-1].replace(video)
    (folder / 'prompt.txt').write_text(prompt, encoding='utf-8')
    (folder / 'media.json').write_text(json.dumps(dict(references=[dict(cast=c['id']) for c in cards])), encoding='utf-8')
    update(phase='checking', video=str(video))
    from .report_card import check
    report = check(output_root, input_root, folder, video, [c['id'] for c in cards])
    return dict(phase='complete', video=str(video), report=report)


def register():
    from aiohttp import web
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_ensemble', None) is not None:
        return
    runs = server._freevideo_ensemble = Runs()

    @server.routes.post('/freevideo/ensemble')
    async def start(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            if (not isinstance(body, dict) or not isinstance(body.get('prompt'), str) or not body['prompt'].strip()
                    or not isinstance(body.get('opening'), str) or not isinstance(body.get('cards'), list)
                    or not all(isinstance(c, str) and re.fullmatch(r'[0-9a-z]{6,32}', c) for c in body['cards'])):
                raise ValueError('prompt, opening (an input picture) and cards (card ids) are needed')
            if body.get('quality', 'full') not in ('full', 'draft') or body.get('engine', 'fast') not in ('fast', 'comfy'):
                raise ValueError('quality is full or draft; engine is fast or comfy')
            if body.get('layout', 'standard') not in LAYOUTS:
                raise ValueError('layout is standard or short')
            if type(body.get('seed', 111)) is not int or not 0 <= body.get('seed', 111) < 2 ** 53:
                raise ValueError('seed is a whole number, 0 or more')
            if type(body.get('takes', 1)) is not int or not 1 <= body.get('takes', 1) <= 4:
                raise ValueError('takes is 1 to 4')
            state = runs.start('http://127.0.0.1:%d' % server.port, folder_paths.get_output_directory(),
                               folder_paths.get_input_directory(), body)
        except (ValueError, TypeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        return web.json_response(state)

    @server.routes.get('/freevideo/ensemble')
    async def status(request):
        state = runs.get(request.query.get('id'))
        if state is None:
            raise web.HTTPNotFound(text='Unknown ensemble shot')
        return web.json_response(state, headers={'Cache-Control': 'no-store'})
