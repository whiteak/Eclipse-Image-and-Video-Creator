"""Sound Studio (fork addition, 9 Dec 2026): one place for a film's sound.

Voices and music were already in Eclipse (cast card voices, the film score, the editor's music); what was missing was
sound effects and one shelf for everything made. This module adds:

- sound effects from words: MOSS-SoundEffect v2.0 (OpenMOSS, Apache 2.0: cleared for videos that are sold), up to 30 s
  at 48 kHz. It runs in a Python of its own (sound_effects_worker.py), set up with one click like the film checkers,
  because its packages are pinned apart from Eclipse's;
- the sound library: the music and the effects made on this computer, newest first, to play, use or delete.

Effects are saved as output/freevideo-sound/sfx-<id>/sound.mp4 (AAC, the container the timeline takes) with sound.json
beside it, so the editor already knows them as made sound.
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import types
from pathlib import Path

FOLDER, PREFIX = 'freevideo-sound', 'sfx-'
MUSIC_FOLDER = 'freevideo-music'
MODEL_REPO = 'OpenMOSS-Team/MOSS-SoundEffect-v2.0'
# Written once every model file is in: model_index.json arrives first, so it said ready while 11 GB still downloaded.
MODEL_FILE = '.eclipse-complete'
# Fixed: nothing in a request chooses a package, an index or a folder.
# The model's code at one fixed commit (9 Dec 2026): a later change by its authors never alters a set-up by itself.
PACKAGE_COMMIT = '6d24d68d3cb785c9ce8b627e18e1ae83c162c7f0'
PACKAGE = ('moss-soundeffect-v2[torch-cu128] @ git+https://github.com/OpenMOSS/MOSS-TTS.git@%s'
           '#subdirectory=moss_soundeffect_v2' % PACKAGE_COMMIT)
SETUP_BYTES = 20 * 2**30      # free room asked for before set-up starts: about 11 GB of model and a PyTorch of its own
TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
FETCH = ("import sys; from huggingface_hub import snapshot_download; "
         "snapshot_download(%r, local_dir=sys.argv[1])" % MODEL_REPO)
SETUP_TIMEOUT = 3 * 3600      # about 11 GB of model files and a PyTorch of its own
MAX_SECONDS, MAX_TEXT, MAX_JOBS = 30, 400, 20
STEPS = 100                   # the model card's own number
RUN_TIMEOUT = 1800
BUSY_WAIT = 3600              # a sound waits this long for a render to finish, then says the card stayed busy
PREEMPTIONS = 8               # a render that starts while a sound is made stops it; the sound is made again after, this often
_JOB_ID = re.compile(r'x-[0-9a-f]{32}')
_SFX = re.compile(r'%s/%s[0-9a-f]{32}/sound\.mp4' % (FOLDER, PREFIX))
_MUSIC = re.compile(r'%s/[A-Za-z0-9_.-]{1,120}\.mp4' % MUSIC_FOLDER)


def home():
    return Path(os.environ.get('ECLIPSE_HOME') or Path.home() / '.eclipse') / 'sound-studio'


def own_python():
    """The Python Set up makes for the sound-effects model (it may not exist yet)."""
    return home() / 'python' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def model_folder():
    return home() / 'models' / 'MOSS-SoundEffect-v2.0'


def ready():
    return own_python().is_file() and (model_folder() / MODEL_FILE).is_file()


def validate(body):
    """The page's request -> what the job runs."""
    if not isinstance(body, dict) or set(body) - {'text', 'seconds', 'seed'}:
        raise ValueError('Invalid request')
    text = body.get('text')
    if not isinstance(text, str) or '\x00' in text:
        raise ValueError('Invalid description')
    text = ' '.join(text.split())
    if not 3 <= len(text) <= MAX_TEXT:
        raise ValueError('Describe the sound in 3 to %d characters' % MAX_TEXT)
    seconds = body.get('seconds', 5)
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 1 <= seconds <= MAX_SECONDS:
        raise ValueError('A sound is 1 to %d seconds long' % MAX_SECONDS)
    seed = body.get('seed')
    if seed is None:
        seed = secrets.randbelow(2**31)
    elif isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError('Invalid seed')
    return dict(text=text, seconds=round(float(seconds), 1), seed=seed)


def wav_to_mp4(wav, target):
    """The worker's .wav as 48 kHz stereo AAC in an MP4 (what the timeline and the library play); returns seconds."""
    import av
    target = Path(target)
    partial = target.with_name('.' + target.name + '.partial')
    samples = 0
    try:
        with av.open(str(wav)) as source, av.open(str(partial), 'w', format='mp4', options={'movflags': 'faststart'}) as writer:
            stream = writer.add_stream('aac', rate=48000, layout='stereo')
            stream.codec_context.bit_rate = 192_000
            resampler = av.AudioResampler(format='fltp', layout='stereo', rate=48000)
            for frame in source.decode(audio=0):
                for out in resampler.resample(frame):
                    samples += out.samples
                    for packet in stream.encode(out):
                        writer.mux(packet)
            for out in resampler.resample(None):
                samples += out.samples
                for packet in stream.encode(out):
                    writer.mux(packet)
            for packet in stream.encode():
                writer.mux(packet)
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return samples / 48000


def _last_line(text):
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    return lines[-1][:300] if lines else 'no message'


class Setup:
    """One click: a Python of its own, the model's packages, the model files. Progress is read from state()."""

    def __init__(self, run=subprocess.run, free=lambda folder: shutil.disk_usage(folder).free):
        self.run, self.free, self.lock, self.value = run, free, threading.Lock(), dict(phase='idle', error='')

    def state(self):
        with self.lock:
            return dict(self.value, ready=ready())

    def _step(self, phase, command):
        with self.lock:
            self.value = dict(phase=phase, error='')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        try:
            result = self.run(command, capture_output=True, text=True, timeout=SETUP_TIMEOUT, creationflags=flags)
        except subprocess.TimeoutExpired:
            return 'it took more than %d hours' % (SETUP_TIMEOUT // 3600)
        except OSError as error:
            return str(error)
        return '' if result.returncode == 0 else _last_line(result.stderr or result.stdout)

    def work(self):
        import sys
        python = own_python()
        if not ready():
            home().mkdir(parents=True, exist_ok=True)
            free = self.free(home())
            if free < SETUP_BYTES:
                return 'the drive has %.0f GB free and set-up needs about %d GB' % (free / 2**30, SETUP_BYTES // 2**30)
        if not python.is_file():
            python.parent.parent.parent.mkdir(parents=True, exist_ok=True)
            wrong = self._step('environment', [sys.executable, '-m', 'venv', str(python.parent.parent)])
            if wrong:
                return 'this Python could not make an environment of its own (%s)' % wrong
        wrong = self._step('packages', [str(python), '-m', 'pip', 'install', '--disable-pip-version-check',
                                        '--extra-index-url', TORCH_INDEX, PACKAGE])
        if wrong:
            return 'the packages could not be installed (%s)' % wrong
        model_folder().mkdir(parents=True, exist_ok=True)
        wrong = self._step('model', [str(python), '-c', FETCH, str(model_folder())])
        if wrong:
            return 'the model could not be fetched (%s)' % wrong
        (model_folder() / MODEL_FILE).write_text('', encoding='utf-8')
        return ''

    def start(self, wait=False):
        with self.lock:
            if self.value['phase'] in ('environment', 'packages', 'model'):
                return False
            self.value = dict(phase='environment', error='')

        def work():
            try:
                wrong = self.work()
            except Exception as error:  # noqa: BLE001 - shown on the page, never raised into the server
                wrong = str(error) or type(error).__name__
            with self.lock:
                self.value = dict(phase='failed' if wrong else 'done', error=wrong)
        thread = threading.Thread(target=work, name='eclipse-sound-setup', daemon=True)
        thread.start()
        if wait:
            thread.join()
        return True


class Busy(RuntimeError):
    pass


class Effects:
    """Sound effects, one at a time, never beside a render: a job waits while the graphics card is busy."""

    def __init__(self, output_root, *, spawn=subprocess.Popen, gpu_busy=None, convert=wav_to_mp4, is_ready=ready, sleep=time.sleep):
        self.root, self.spawn, self.gpu_busy, self.convert = Path(output_root), spawn, gpu_busy or (lambda: False), convert
        self.is_ready, self.sleep = is_ready, sleep
        self.lock, self.jobs, self.pending, self.worker = threading.Lock(), {}, [], None

    @staticmethod
    def _view(job):
        return {key: job[key] for key in ('id', 'state', 'phase', 'reason', 'result', 'text', 'seconds')}

    # foley.Foley (11 Dec 2026) reuses this queue with its own request check, worker and job.
    validate = staticmethod(validate)
    WORKER = 'sound_effects_worker.py'

    def _command(self):
        return [str(own_python()), '-I', str(Path(__file__).with_name(self.WORKER))]

    def submit(self, body):
        request = self.validate(body)
        if not self.is_ready():
            raise Busy('not_set_up')
        hexid = secrets.token_hex(16)
        job = dict(id='x-' + hexid, state='queued', phase=None, reason=None, result=None, stop=threading.Event(),
                   relative='%s/%s%s/sound.mp4' % (FOLDER, PREFIX, hexid), **request)
        with self.lock:
            for old in list(self.jobs):
                if len(self.jobs) < MAX_JOBS:
                    break
                if self.jobs[old]['state'] not in ('queued', 'running'):
                    del self.jobs[old]
            if len(self.jobs) >= MAX_JOBS:
                raise Busy('busy')
            self.jobs[job['id']] = job
            self.pending.append(job['id'])
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._run, name='eclipse-sound-effects', daemon=True)
                self.worker.start()
            return self._view(job)

    def get(self, identity):
        if not isinstance(identity, str) or not _JOB_ID.fullmatch(identity):
            raise ValueError('Invalid job')
        with self.lock:
            return self._view(self.jobs[identity])

    def cancel(self, identity):
        self.get(identity)
        with self.lock:
            job = self.jobs[identity]
            if job['state'] in ('queued', 'running'):
                job['stop'].set()
                if identity in self.pending:
                    self.pending.remove(identity)
                    job.update(state='cancelled', phase=None)
            return self._view(job)

    def busy(self):
        with self.lock:
            return any(job['state'] in ('queued', 'running') for job in self.jobs.values())

    def _run(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.worker = None
                    return
                job = self.jobs[self.pending.pop(0)]
                job.update(state='running', phase='waiting')
            try:
                reason, result = self._make(job)
            except Exception as error:  # noqa: BLE001 - one failed sound never stops the queue
                reason, result = str(error)[:300] or type(error).__name__, None
            with self.lock:
                if job['stop'].is_set():
                    job.update(state='cancelled', phase=None)
                elif reason:
                    job.update(state='failed', phase=None, reason=reason)
                else:
                    job.update(state='done', phase=None, result=result)

    def _wait(self, job):
        """Waits while the graphics card renders; the reason the wait ended badly, else None."""
        waited = 0
        while self.gpu_busy():
            if job['stop'].is_set():
                return 'cancelled'
            if waited >= BUSY_WAIT:
                return 'gpu_busy'
            self.sleep(2)
            waited += 2
        return None

    def _work(self, job, request):
        """Runs the model in its own process. A cancel, or a render that starts, stops it at once: the card is never
        shared. Returns (state, process output): state is 'done', 'cancelled', 'preempted' or 'timeout'."""
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        process = self.spawn(self._command(),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=flags)
        sent, began = json.dumps(request), time.monotonic()
        while True:
            try:
                out, err = process.communicate(sent, timeout=1)
                return 'done', types.SimpleNamespace(returncode=process.returncode, stdout=out, stderr=err)
            except subprocess.TimeoutExpired:
                sent = None
            state = ('cancelled' if job['stop'].is_set() else 'preempted' if self.gpu_busy()
                     else 'timeout' if time.monotonic() - began > RUN_TIMEOUT else None)
            if state:
                process.kill()
                try:
                    process.communicate(timeout=30)
                except Exception:  # noqa: BLE001 - it was killed; what it printed no longer matters
                    pass
                return state, None

    def _make(self, job):
        target = self.root / job['relative']
        wav = target.with_name('sound.wav')
        request = dict(prompt=job['text'], seconds=job['seconds'], seed=job['seed'], steps=STEPS, output=str(wav),
                       model=str(model_folder()))
        try:
            for _ in range(PREEMPTIONS + 1):
                with self.lock:
                    job['phase'] = 'waiting'
                wrong = self._wait(job)
                if wrong:
                    return (None if wrong == 'cancelled' else wrong), None
                with self.lock:
                    job['phase'] = 'making'
                target.parent.mkdir(parents=True, exist_ok=True)
                state, done = self._work(job, request)
                if state != 'preempted':
                    break
            if state == 'cancelled':
                return None, None
            if state == 'preempted':
                return 'gpu_busy', None
            if state == 'timeout':
                return 'it took more than %d minutes' % (RUN_TIMEOUT // 60), None
            answer = {}
            for line in reversed((done.stdout or '').splitlines()):
                if line.strip().startswith('{'):
                    answer = json.loads(line)
                    break
            if done.returncode or not answer.get('ok'):
                return answer.get('why') or _last_line(done.stderr or done.stdout), None
            if job['stop'].is_set():
                return None, None
            seconds = self.convert(wav, target)
            target.with_name('sound.json').write_text(json.dumps(dict(
                text=job['text'], seconds=round(seconds, 2), seed=job['seed'], model=MODEL_REPO, made=time.time()), indent=1),
                encoding='utf-8')
            return None, dict(id=job['relative'], seconds=round(seconds, 2))
        finally:
            wav.unlink(missing_ok=True)
            if not target.is_file():
                shutil.rmtree(target.parent, ignore_errors=True)


def library(output_root):
    """Every sound made on this computer that the studio shows: effects and music, newest first."""
    root = Path(output_root)
    rows = []
    for path in (root / FOLDER).glob(PREFIX + '*/sound.mp4'):
        try:
            note = json.loads(path.with_name('sound.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            note = {}
        relative = path.relative_to(root).as_posix()
        if _SFX.fullmatch(relative):
            row = dict(kind='effect', id=relative, name=str(note.get('text') or 'Sound effect')[:MAX_TEXT],
                       seconds=note.get('seconds'), made=note.get('made') or path.stat().st_mtime)
            if note.get('kind') == 'foley' and path.with_name('video.mp4').is_file():
                row['video'] = path.with_name('video.mp4').relative_to(root).as_posix()   # "Match a video": the clip with it
            rows.append(row)
    for path in (root / MUSIC_FOLDER).glob('*.mp4'):
        relative = path.relative_to(root).as_posix()
        if _MUSIC.fullmatch(relative):
            rows.append(dict(kind='music', id=relative, name='Music', seconds=None, made=path.stat().st_mtime))
    return sorted(rows, key=lambda row: -row['made'])


def delete(output_root, identity):
    """Removes one library sound (an effect's folder, or a music file). Only names the library itself lists."""
    root = Path(output_root).resolve()
    if not isinstance(identity, str) or not (_SFX.fullmatch(identity) or _MUSIC.fullmatch(identity)):
        raise ValueError('Invalid sound')
    path = (root / identity).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FileNotFoundError(identity)
    if _SFX.fullmatch(identity):
        shutil.rmtree(path.parent)
    else:
        path.unlink()
    return True


def register():
    """Registers the Sound Studio's endpoints once on the existing ComfyUI server."""
    import asyncio
    from aiohttp import web
    from server import PromptServer
    import folder_paths
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_sound_studio', None) is not None:
        return
    root = Path(folder_paths.get_output_directory()).resolve()

    def gpu_busy():
        try:
            running, pending = server.prompt_queue.get_current_queue()
            return bool(running or pending)
        except Exception:  # noqa: BLE001 - an unreadable queue never blocks a sound
            return False
    effects, setup = Effects(root, gpu_busy=gpu_busy), Setup()
    server._eclipse_sound_studio = effects
    headers = {'Cache-Control': 'no-store'}

    def guard(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    def refused(reason, status):
        return web.json_response({'reason': reason}, status=status, headers=headers)

    @server.routes.get('/freevideo/sound-studio/effects')
    async def status(request):
        identity = request.query.get('id')
        if identity is None:
            return web.json_response(dict(setup=setup.state(), max_seconds=MAX_SECONDS, model=MODEL_REPO), headers=headers)
        try:
            return web.json_response({'job': effects.get(identity)}, headers=headers)
        except KeyError:
            return refused('missing', 404)
        except ValueError:
            return refused('invalid_request', 400)

    @server.routes.post('/freevideo/sound-studio/effects')
    async def start(request):
        guard(request)
        try:
            return web.json_response({'job': effects.submit(await request.json())}, headers=headers)
        except Busy as error:
            return refused(str(error), 409)
        except (ValueError, TypeError) as error:
            return web.json_response({'reason': 'invalid_request', 'message': str(error)}, status=400, headers=headers)

    @server.routes.post('/freevideo/sound-studio/effects/cancel')
    async def cancel(request):
        guard(request)
        try:
            return web.json_response({'job': effects.cancel((await request.json()).get('id'))}, headers=headers)
        except KeyError:
            return refused('missing', 404)
        except (ValueError, TypeError, AttributeError):
            return refused('invalid_request', 400)

    @server.routes.post('/freevideo/sound-studio/setup')
    async def set_up(request):
        guard(request)
        setup.start()
        return web.json_response(dict(setup=setup.state()), headers=headers)

    @server.routes.get('/freevideo/sound-studio/library')
    async def listing(request):
        return web.json_response(dict(sounds=await asyncio.to_thread(library, root)), headers=headers)

    @server.routes.post('/freevideo/sound-studio/library/delete')
    async def remove(request):
        guard(request)
        try:
            await asyncio.to_thread(delete, root, (await request.json()).get('id'))
            return web.json_response(dict(deleted=True), headers=headers)
        except FileNotFoundError:
            return refused('missing', 404)
        except (ValueError, TypeError, AttributeError):
            return refused('invalid_request', 400)
