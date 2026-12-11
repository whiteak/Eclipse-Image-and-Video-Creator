"""Sound effects matched to a video (fork addition, 11 Dec 2026): the Sound Studio's "Match a video".

H3 writes each take's sound with its picture, but small actions (a cup set down, a door, footsteps) often have no sound
or one that misses the frame, and the studio's MOSS sound effects come from words only, so they can't land on a foot.
HunyuanVideo-Foley (Tencent) watches the clip and times the sound to it: 48 kHz, up to 15 s a run.

Licence, read from the model's LICENSE and NOTICE files on 11 Dec 2026: Tencent Hunyuan Community License. It covers the
world except the EU, the UK and South Korea (Jason sells in Australia only), allows commercial use (a separate licence only
above 100 million monthly users), and "Tencent claims no rights in Outputs You generate". Its use policy asks that
machine-made content posted publicly is marked as machine-made, and outputs must not train other AI models. Helpers:
Synchformer (MIT), SigLIP2 and CLAP (Apache 2.0). Nothing is fetched until Jason accepts that licence on the set-up card.

Like the studio's sound effects, it runs in a Python of its own (foley_worker.py), one job at a time, never beside a
render. Results are studio effects (output/freevideo-sound/sfx-<id>/sound.mp4, sound.json kind 'foley') with the clip
beside them as video.mp4: its own sound kept, the effects under it.

Jason (11 Dec 2026) chose this tab first; the film option waits until he has heard it on the PC.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import sound_studio
from .sound_studio import Busy, Effects, Setup as _StudioSetup, _last_line, wav_to_mp4  # noqa: F401 - Busy for routes

MODEL_REPO = 'tencent/HunyuanVideo-Foley'
# Only the XXL model's files: the XL (lighter) model is newer than the code below, which loads XXL only.
MODEL_FILES = ['hunyuanvideo_foley.pth', 'synchformer_state_dict.pth', 'vae_128d_48k.pth', 'config.yaml', 'LICENSE', 'NOTICE']
HELPERS = ['google/siglip2-base-patch16-512', 'laion/larger_clap_general']
# The model's code is Tencent's own Hugging Face demo (its package folder only, no demo videos). The fetch writes the
# revision it got into code/revision.txt; the demo has not changed since 4 Sep 2025.
CODE_REPO = 'tencent/HunyuanVideo-Foley'
CODE_FILES = ['hunyuanvideo_foley/**', 'LICENSE']
TORCH_INDEX = sound_studio.TORCH_INDEX          # CUDA 12.8 PyTorch for the RTX 5080
TORCH = ['torch', 'torchvision', 'torchaudio']
# What the demo's code imports, without its web page, linters and data tools. SigLIP2 is in transformers since 4.51
# (the demo pinned a preview branch of 4.49). audiotools comes from git as upstream does: its PyPI release pins an old
# protobuf with no wheel for new Pythons.
PACKAGES = ['numpy', 'scipy', 'diffusers>=0.32,<1', 'timm', 'accelerate', 'transformers>=4.51,<5', 'sentencepiece',
            'huggingface_hub', 'descript-audiotools @ git+https://github.com/descriptinc/audiotools', 'pillow', 'av',
            'einops', 'pyyaml', 'omegaconf', 'easydict', 'loguru', 'tqdm', 'setuptools']
SETUP_BYTES = 30 * 2**30      # about 14 GB of model files and a PyTorch of its own
DONE = '.eclipse-complete'    # written last: a half-finished download never reads as ready
LICENCE = 'licence.json'
LICENCE_NAME = 'tencent-hunyuan-community'
LICENCE_URL = 'https://huggingface.co/tencent/HunyuanVideo-Foley/blob/main/LICENSE'
FETCH = r'''
import json, sys
from pathlib import Path
from huggingface_hub import HfApi, snapshot_download
home = Path(sys.argv[1])
snapshot_download(%r, local_dir=str(home / "models" / "HunyuanVideo-Foley"), allow_patterns=%r)
for repo in %r:
    snapshot_download(repo, cache_dir=str(home / "models" / "hub"))
info = HfApi().space_info(%r)
snapshot_download(%r, repo_type="space", revision=info.sha, local_dir=str(home / "code"), allow_patterns=%r)
(home / "code" / "revision.txt").write_text(info.sha, encoding="utf-8")
''' % (MODEL_REPO, MODEL_FILES, HELPERS, CODE_REPO, CODE_REPO, CODE_FILES)

MAX_SECONDS, MIN_SECONDS, MAX_TEXT = 15, 1, 300   # upstream: MAX_VIDEO_DURATION_SECONDS 15, MIN 1
STEPS, GUIDANCE = 50, 4.5                         # upstream defaults
NEGATIVE = 'speech, talking, voices, music, singing, noisy, harsh'   # the take's own voices stay the voices
# 11 Dec 2026 (spec 13): the effects go under the take's own sound, then the whole is brought back to the take's own
# loudness. -6 dB is for a shot without lines; a film shot with lines will want about -14 dB.
UNDER_DB = -6.
CEILING_DB = -1.
RATE = 48000


def home():
    return Path(os.environ.get('ECLIPSE_HOME') or Path.home() / '.eclipse') / 'foley'


def own_python():
    return home() / 'python' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def accepted():
    try:
        return json.loads((home() / LICENCE).read_text(encoding='utf-8')).get('licence') == LICENCE_NAME
    except (OSError, ValueError, AttributeError):
        return False


def accept():
    """Only the set-up card's "Accept Tencent's licence and set up" press calls this."""
    home().mkdir(parents=True, exist_ok=True)
    (home() / LICENCE).write_text(json.dumps(dict(licence=LICENCE_NAME, accepted=time.time())), encoding='utf-8')


def ready():
    return own_python().is_file() and (home() / DONE).is_file() and accepted()


class Setup(_StudioSetup):
    """A Python of its own, PyTorch for CUDA 12.8, the code's packages, then the model, helpers and code."""

    def state(self):
        with self.lock:
            return dict(self.value, ready=ready())

    def work(self):
        import sys
        if not accepted():
            return "Tencent's licence has not been accepted"
        python = own_python()
        if not ready():
            home().mkdir(parents=True, exist_ok=True)
            free = self.free(home())
            if free < SETUP_BYTES:
                return 'the drive has %.0f GB free and set-up needs about %d GB' % (free / 2**30, SETUP_BYTES // 2**30)
        if not python.is_file():
            wrong = self._step('environment', [sys.executable, '-m', 'venv', str(python.parent.parent)])
            if wrong:
                return 'this Python could not make an environment of its own (%s)' % wrong
        pip = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check']
        # PyTorch first from its CUDA index, then the rest: pip keeps the torch it has instead of a CPU one.
        wrong = (self._step('packages', pip + ['--index-url', TORCH_INDEX] + TORCH)
                 or self._step('packages', pip + PACKAGES))
        if wrong:
            return 'the packages could not be installed (%s)' % wrong
        wrong = self._step('model', [str(python), '-c', FETCH, str(home())])
        if wrong:
            return 'the model could not be fetched (%s)' % wrong
        (home() / DONE).write_text('', encoding='utf-8')
        return ''


def validate(body):
    """The page's request -> what the job runs: a saved video, where to start, how long, optional words."""
    from .comfy_library import _ID
    if not isinstance(body, dict) or set(body) - {'clip', 'text', 'start', 'seconds', 'seed'}:
        raise ValueError('Invalid request')
    clip = body.get('clip')
    if not isinstance(clip, str) or not _ID.fullmatch(clip):
        raise ValueError('Pick a video from the library')
    text = body.get('text', '')
    if not isinstance(text, str) or '\x00' in text:
        raise ValueError('Invalid description')
    text = ' '.join(text.split())
    if len(text) > MAX_TEXT:
        raise ValueError('Describe the sound in at most %d characters' % MAX_TEXT)
    start, seconds = body.get('start', 0), body.get('seconds', 8)
    for value in (start, seconds):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('Invalid time')
    if not 0 <= start <= 3600:
        raise ValueError('Invalid start')
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError('One match is %d to %d seconds long' % (MIN_SECONDS, MAX_SECONDS))
    seed = sound_studio.validate({'text': 'seed', **({'seed': body['seed']} if 'seed' in body else {})})['seed']
    return dict(clip=clip, text=text, start=round(float(start), 2), seconds=round(float(seconds), 1), seed=seed)


def cut(video, start, seconds, target):
    """The picture of `video` from `start` for `seconds`, alone, as an H.264 MP4 the worker reads. Returns its seconds."""
    import av
    made = 0
    with av.open(str(video)) as source, av.open(str(target), 'w', format='mp4') as writer:
        stream = source.streams.video[0]
        rate = stream.average_rate or 24
        out = writer.add_stream('libx264', rate=rate)
        out.width, out.height, out.pix_fmt = stream.width - stream.width % 2, stream.height - stream.height % 2, 'yuv420p'
        out.options = {'crf': '16', 'preset': 'veryfast'}
        for frame in source.decode(stream):
            moment = float(frame.time or 0)
            if moment < start - 1e-3:
                continue
            if moment >= start + seconds - 1e-3:
                break
            picture = frame.reformat(width=out.width, height=out.height, format='yuv420p')
            picture.pts = None
            for packet in out.encode(picture):
                writer.mux(packet)
            made += 1
        for packet in out.encode():
            writer.mux(packet)
    if not made:
        raise ValueError('the video has no picture there')
    return made / float(rate)


def under(own, effects, at, db=UNDER_DB, rate=RATE):
    """`effects` [2, n] placed `at` seconds into `own` [2, m], `db` under it; the mix keeps `own`'s length and loudness and
    stays under the true-peak ceiling. Planar float32."""
    import math
    import numpy as np
    from .audio_loudness import Limiter, integrated
    own = np.asarray(own, np.float32)
    mixed = np.array(own, np.float32, copy=True)
    begin = int(round(at * rate))
    if begin < mixed.shape[1]:
        piece = np.asarray(effects, np.float32)[:, :mixed.shape[1] - begin]
        mixed[:, begin:begin + piece.shape[1]] += piece * 10 ** (db / 20)
    before = integrated(own, rate) if own.size else -math.inf
    after = integrated(mixed, rate) if mixed.size else -math.inf
    if math.isfinite(before) and math.isfinite(after):
        mixed *= 10 ** ((before - after) / 20)
    limiter = Limiter(CEILING_DB, rate, channels=mixed.shape[0])
    out = np.concatenate([limiter.push(mixed), limiter.flush()], axis=1)
    return out.astype(np.float32)


def save_wav(path, samples, rate=RATE):
    import wave
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).round().astype('<i2')
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(pcm.shape[0])
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm.T.tobytes())


def with_effects(video, effects_file, at, target, db=UNDER_DB):
    """`video` with its picture copied and the effects under its own sound (silence if it has none) -> `target`."""
    import av
    import numpy as np
    from .finish import read_audio
    from .guide_audio import replace_audio
    with av.open(str(video)) as source:
        stream = source.streams.video[0]
        seconds = float(stream.duration * stream.time_base) if stream.duration else float(source.duration or 0) / 1e6
    length = int(round(seconds * RATE))
    own = read_audio(video, RATE)[:, :length]
    if own.shape[1] < length:
        own = np.pad(own, ((0, 0), (0, length - own.shape[1])))
    mixed = under(own, read_audio(effects_file, RATE), at, db)
    temporary = Path(target).with_name('.mix.wav')
    try:
        save_wav(temporary, mixed)
        replace_audio(video, temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


class Foley(Effects):
    """"Match a video" jobs on the Sound Studio's queue: one at a time, after any render, stopped by a render that starts."""
    validate = staticmethod(validate)
    WORKER = 'foley_worker.py'

    def __init__(self, output_root, *, release=None, cut=cut, mix=with_effects, is_ready=ready, **options):
        super().__init__(output_root, is_ready=is_ready, **options)
        self.release, self.cut, self.mix = release or (lambda: None), cut, mix

    def _command(self):
        return [str(own_python()), '-I', str(Path(__file__).with_name(self.WORKER))]

    @staticmethod
    def _view(job):
        return {key: job[key] for key in ('id', 'state', 'phase', 'reason', 'result', 'text', 'seconds', 'clip', 'start')}

    def _work(self, job, request):
        try:
            self.release()      # ComfyUI's idle models give back the card first, as before an image job
        except Exception:  # noqa: BLE001 - the worker then reports out_of_memory in plain words if it must
            pass
        return super()._work(job, request)

    def _make(self, job):
        from .comfy_library import _video
        target = self.root / job['relative']
        folder = target.parent
        wav, clip = target.with_name('sound.wav'), target.with_name('.clip.mp4')
        try:
            source = _video(self.root, job['clip'])
            if not source.is_file():
                return 'the video is no longer in the library', None
            folder.mkdir(parents=True, exist_ok=True)
            seconds = self.cut(source, job['start'], job['seconds'], clip)
            request = dict(video=str(clip), prompt=job['text'], negative=NEGATIVE, seconds=round(seconds, 2),
                           seed=job['seed'], steps=STEPS, guidance=GUIDANCE, output=str(wav),
                           model_dir=str(home() / 'models' / 'HunyuanVideo-Foley'), code_dir=str(home() / 'code'),
                           hf_home=str(home() / 'models'))
            state, done = 'preempted', None
            for _ in range(sound_studio.PREEMPTIONS + 1):
                with self.lock:
                    job['phase'] = 'waiting'
                wrong = self._wait(job)
                if wrong:
                    return (None if wrong == 'cancelled' else wrong), None
                with self.lock:
                    job['phase'] = 'making'
                state, done = self._work(job, request)
                if state != 'preempted':
                    break
            if state == 'cancelled':
                return None, None
            if state == 'preempted':
                return 'gpu_busy', None
            if state == 'timeout':
                return 'it took more than %d minutes' % (sound_studio.RUN_TIMEOUT // 60), None
            answer = {}
            for line in reversed((done.stdout or '').splitlines()):
                if line.strip().startswith('{'):
                    answer = json.loads(line)
                    break
            if done.returncode or not answer.get('ok'):
                return answer.get('why') or _last_line(done.stderr or done.stdout), None
            if job['stop'].is_set():
                return None, None
            made = self.convert(wav, target)
            self.mix(source, target, job['start'], target.with_name('video.mp4'))
            target.with_name('sound.json').write_text(json.dumps(dict(
                kind='foley', text=job['text'] or 'Matched to a video', clip=job['clip'], start=job['start'],
                seconds=round(made, 2), seed=job['seed'], model=MODEL_REPO, licence=LICENCE_NAME, made=time.time()),
                indent=1), encoding='utf-8')
            return None, dict(id=job['relative'], video=job['relative'].rsplit('/', 1)[0] + '/video.mp4',
                              seconds=round(made, 2))
        finally:
            wav.unlink(missing_ok=True)
            clip.unlink(missing_ok=True)
            if not target.is_file() or not target.with_name('video.mp4').is_file():
                shutil.rmtree(folder, ignore_errors=True)


def register():
    """The "Match a video" endpoints, on the server the Sound Studio already uses."""
    from aiohttp import web
    from server import PromptServer
    import folder_paths
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_foley', None) is not None:
        return
    root = Path(folder_paths.get_output_directory()).resolve()

    def gpu_busy():
        try:
            running, pending = server.prompt_queue.get_current_queue()
            return bool(running or pending)
        except Exception:  # noqa: BLE001 - an unreadable queue never blocks a sound
            return False

    def release():
        from .comfy_residency import release_native
        release_native(server)
    jobs, setup = Foley(root, gpu_busy=gpu_busy, release=release), Setup()
    server._eclipse_foley = jobs
    headers = {'Cache-Control': 'no-store'}

    def guard(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    def refused(reason, status):
        return web.json_response({'reason': reason}, status=status, headers=headers)

    @server.routes.get('/freevideo/sound-studio/foley')
    async def status(request):
        identity = request.query.get('id')
        if identity is None:
            return web.json_response(dict(setup=dict(setup.state(), accepted=accepted()), max_seconds=MAX_SECONDS,
                                          model=MODEL_REPO, licence_url=LICENCE_URL), headers=headers)
        try:
            return web.json_response({'job': jobs.get(identity)}, headers=headers)
        except KeyError:
            return refused('missing', 404)
        except ValueError:
            return refused('invalid_request', 400)

    @server.routes.post('/freevideo/sound-studio/foley')
    async def start(request):
        guard(request)
        try:
            return web.json_response({'job': jobs.submit(await request.json())}, headers=headers)
        except Busy as error:
            return refused(str(error), 409)
        except (ValueError, TypeError) as error:
            return web.json_response({'reason': 'invalid_request', 'message': str(error)}, status=400, headers=headers)

    @server.routes.post('/freevideo/sound-studio/foley/cancel')
    async def cancel(request):
        guard(request)
        try:
            return web.json_response({'job': jobs.cancel((await request.json()).get('id'))}, headers=headers)
        except KeyError:
            return refused('missing', 404)
        except (ValueError, TypeError, AttributeError):
            return refused('invalid_request', 400)

    @server.routes.post('/freevideo/sound-studio/foley/setup')
    async def set_up(request):
        guard(request)
        body = await request.json() if request.can_read_body else {}
        if not isinstance(body, dict) or body.get('accept') is not True:
            return refused('licence_not_accepted', 400)
        accept()            # the press on "Accept Tencent's licence and set up" is the only way this file is written
        setup.start()
        return web.json_response(dict(setup=dict(setup.state(), accepted=True)), headers=headers)
