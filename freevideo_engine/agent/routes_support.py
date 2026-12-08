"""Shared agent HTTP constants, validation and response helpers."""
import asyncio
import base64
from datetime import datetime
import binascii
import json
import hashlib
from inspect import isawaitable
import logging
import math
import os
import re
from pathlib import Path
import secrets
import stat
import shutil
import tempfile
import time
import uuid

from . import API_VERSION, enabled
from . import assets, attachments
from . import private_file
from . import spec as specs
from .. import tiers as quality_tiers
from . import schema as contract, errors, access
from .jobs import ACTIVE, DONE, JobError, Jobs, chain_error, library_view, user_stop_notice

PREFIX = '/freevideo/agent/v1'
from .whitebox import MAX_VIDEO_BYTES as MAX_WHITEBOX_VIDEO
from . import whitebox_pick
from .whitebox_presets import PRESETS, preset as whitebox_preset

_LOGGER_NAME = __package__ + '.routes'
# What an empty wait tells the agent: the conversation is open for as long as the user keeps the page.
KEEP_WAITING = ('Nothing new yet. The user is still in Eclipse and may speak at any moment: call this wait '
                'again now. An empty wait never ends the conversation; do not end your turn or write a summary.')
# The user may open another conversation while the agent waits; its words go where the user now is.
MOVED = ('The user is now in another conversation, session %s. Post your words to that session from now on; '
         'the user no longer sees the earlier one.')
MOVED_NEW = ' It starts afresh: do not carry requests over from the earlier conversation unless the user refers to them.'
MOVED_BACK = (' It is one the user was in before, and the user means what was said there, not the conversation you just '
              'left. Its last lines are in "before"; all of it: GET /sessions/%s/events.')
# The user disconnected the agent from the page: its waits end with this, and a later wait no longer listens.
DISCONNECTED = ('The user disconnected you from Eclipse in the app, so the conversation there no longer reaches you. '
                'Stop waiting now: end your turn with one sentence saying Eclipse was disconnected. Any other Eclipse '
                'call, or POST /connect/hello, connects you again; make one when the user asks you to.')
# An agent that connects again finds the conversation where the user left it, and has greeted there once already.
RESUMED = ('This conversation is already under way; its last lines are in "before". Do not introduce yourself again: '
           'say nothing until the user speaks, then carry on from there.')
BEFORE_LINES, BEFORE_TEXT = 8, 600
# The user started a white-model scene and then spoke: the words may be about it, not a new request.
# Seconds one question to the local prompt model may take, loading the model included.
WHITEBOX_ASK_SECONDS = 120
WHITEBOX_PENDING = ('The user started a white-model scene in this conversation ("whitebox" lists it). If the words ask about '
                    'it or about progress, answer from its status in one sentence (waiting or rendering: still being made; '
                    'failed: say it was not made, and why) and start nothing. A question is never a prompt.')



def _activity_cursor(row):
    return '%r:%s' % (row['created_at'], row['id'])

def local_address(request):
    """The backend's bound port, independent of page origins and forwarding headers."""
    socket = request.transport.get_extra_info('sockname') if request.transport else None
    if not socket:
        raise JobError('not_ready', 'Listening address unavailable')
    # A specific loopback address is the only one that listens; anything else is reached through localhost.
    host = '[::1]' if ':' in socket[0] else socket[0] if socket[0].startswith('127.') else '127.0.0.1'
    scheme = 'https' if request.transport.get_extra_info('sslcontext') is not None else 'http'
    return f'{scheme}://{host}:{socket[1]}'


def token_path(root):
    return Path(root) / 'agent' / 'token'


class TokenUnavailable(JobError):
    def __init__(self):
        super().__init__('not_ready', 'Agent unavailable: a private installation token could not be prepared.')

    def view(self):
        return errors.build(self.code, validation=True, message=self.message)


def ensure_token(root):
    """Read/create a private token; replace existing Windows files with a protected DACL."""
    path = token_path(root)

    def secure_existing(value):
        temporary = path.with_name('.token-' + uuid.uuid4().hex + '.tmp')
        descriptor = private_file.create(temporary)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write((value + '\n').encode('ascii'))
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(8):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    # Another program may hold the old file open for a moment.
                    if attempt == 7:
                        raise
                    time.sleep(.1 * (attempt + 1))
        finally:
            temporary.unlink(missing_ok=True)

    def read_existing():
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or (os.name == 'posix' and info.st_uid != os.getuid()):
            raise ValueError('Unsafe installation token; repair its ownership or remove it and restart')
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
                    or os.name == 'posix' and opened.st_uid != os.getuid()):
                raise ValueError('Unsafe installation token')
            if os.name == 'posix':
                os.fchmod(stream.fileno(), 0o600)
            data = stream.read(256)
        try:
            value = data.decode('ascii').strip()
        except UnicodeDecodeError:
            raise ValueError('Invalid installation token') from None
        if data.endswith(b'\n') and 32 <= len(value) <= 128 and all(c.isalnum() or c in '-_' for c in value):
            if os.name == 'nt':
                secure_existing(value)
            return value
        return None

    try:
        value = read_existing()
        if value is not None:
            return value
    except FileNotFoundError:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        value = secrets.token_urlsafe(32)
        try:
            descriptor = private_file.create(path)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write((value + '\n').encode('ascii'))
                stream.flush()
                os.fsync(stream.fileno())
            return value
    for _ in range(100):
        value = read_existing()
        if value is not None:
            return value
        time.sleep(.01)
    raise ValueError('Incomplete installation token; remove it and restart')


def substitute(value, names, _field=None):
    """Replace "@name" job references inside one batch with the ids assigned to that batch."""
    if (_field in ('from_job', 'after', 'clips', 'refine_from') and isinstance(value, str)
            and value.startswith('@') and value[1:] in names):
        return names[value[1:]]
    if isinstance(value, list):
        return [substitute(row, names, _field) for row in value]
    if isinstance(value, dict):
        return {key: row if key in ('metadata', 'edit') else substitute(row, names, key) for key, row in value.items()}
    return value


def submit_batch(jobs, body, client):
    """{"jobs": [{"ref": "s1", ...}, {"media": {"first": {"from_job": "@s1", "frame": "last"}}}]} in one call."""
    return jobs.submit_request(body, client=client)[0]


JOB_OPERATIONS = ('generate', 'export', 'listen', 'music', 'stems', 'finish_sound', 'voice_lines', 'voice_replace', 'voice_say')


def stems_supported(machine):
    """Sound separation is offered on NVIDIA machines with enough video memory, never on a Mac."""
    from ..stems.service import supported
    return supported(machine.get('vram_gib'), uuid=machine.get('gpu_uuid')) and machine.get('device_backend', 'cuda') == 'cuda'


def voice_state(port):
    """(model ready, model can be downloaded here): the dubbing model is on this machine, or this machine could install it."""
    service = getattr(port.server, '_freevideo_dubbing', None)
    if service is None:
        return False, False
    try:
        info = service.info(wait=False)
    except (OSError, ValueError):
        return False, False
    ready = bool(info.get('ready'))
    return ready, not ready and bool(info.get('supported')) and bool(info.get('published', True))


def voice_later(port):
    """A Windows on Arm computer, for which no dubbing runtime is published yet: the page says so where the download would be."""
    from ..environments import windows_arm64
    service = getattr(port.server, '_freevideo_dubbing', None)
    if service is None or not windows_arm64():
        return False
    try:
        info = service.info(wait=False)
    except (OSError, ValueError):
        return False
    return not info.get('ready') and not info.get('supported')


def voice_ready(port):
    """Whether the dubbing model that changes a voice is on this machine."""
    return voice_state(port)[0]


def features(continuation, vlm, stems=False, voice=True, voice_install=False, fps=False, voice_later=False):
    """What an agent can use here (ready says whether the engine can run now). A missing name is not offered."""
    from .editor_runtime import available
    rules = available()
    return {'capabilities': True, 'plan': True, 'jobs.cancel': True, 'jobs.resume': True, 'takes': True,
            'library.read': True, 'library.download': True, 'imports.create': True, 'imports.read': True,
            'errors.validation': True, 'errors.missing_media': True,
            'gpu.release': True, 'generate.text': True, 'generate.size': True, 'generate.first_frame': True, 'generate.seed': True,
            'queue.shared': True, 'queue.busy': True, 'chain.auto': bool(continuation),
            'enhance': bool(vlm.get('ready')), 'drama.film': True, 'images.edit': rules,
            'images.layers': rules, 'images.heal': rules, 'images.render': rules, 'projects.read': True,
            **{'projects.' + name: rules for name in ('insert', 'split', 'move', 'trim', 'remove', 'export', 'generate', 'listen', 'music',
                                                    'finish_sound')},
            'projects.stems': bool(rules and stems), 'projects.voice': bool(rules and stems and voice),
            # The machine could change a voice but the dubbing model is not there yet: the page offers its download.
            'projects.voice.install': bool(rules and stems and voice_install and not voice),
            # Windows on Arm: no dubbing runtime for this computer yet; the page says so in the same place.
            **({'projects.voice.later': True} if rules and stems and voice_later and not voice else {}),
            # 48/60 fps export makes the frames in between on the graphics card (far too slow without one).
            'projects.export.fps': bool(rules and fps)}


def whitebox_support(jobs):
    """White-model guidance needs the user's open page to render, and the Mac engine cannot use it yet."""
    if quality_tiers.on_mac():
        return dict(available=False, needs_page=True, note='Mac 暂不支持白模。')
    return dict(available=True, needs_page=True, page_open=jobs.whitebox.page_open(), note='白模预览在 Eclipse 页面中显示，需保持页面打开。')


def capabilities(port, jobs):
    from ..lora_triggers import list_triggers
    from .. import __version__
    from ..desktop_runtime import source_release
    from ..comfy_assets import EXTENSIONS
    from ..comfy_bridge import installation
    from .guide import GUIDE
    try:
        root, machine = installation()
        ready, problem = True, None
    except (OSError, ValueError) as error:
        root, machine, ready, problem = None, {}, False, errors.ERRORS['not_ready'][2]
    vlm = {}
    service = getattr(port.server, '_freevideo_prompt_vlm', None)
    if service is not None:
        try:
            vlm = {k: v for k, v in service.info(wait=False).items() if k in ('ready', 'model', 'license', 'bytes', 'busy')}
        except (OSError, ValueError):
            vlm = dict(ready=False)
    voice = voice_state(port)
    running, pending = port.snapshot()
    from ..chain_plan import BLOCK_SECONDS
    # One block is the limit when the backend cannot continue a video; plan and submit refuse the same requests.
    continuation = jobs.continuation_ready()
    # Users know the release (0.4.0), not the build number; a source checkout has no release stamp.
    release = source_release(Path(__file__).resolve().parents[2]).get('product_version')
    return dict(
        api_version=API_VERSION, freevideo_version=release or __version__, build=__version__, ready=ready, problem=problem,
        continuation=continuation,
        features=features(continuation, vlm, stems=stems_supported(machine), voice=voice[0], voice_install=voice[1],
                          fps=bool(machine) and machine.get('device_backend', 'cuda') == 'cuda', voice_later=voice_later(port)),
        whitebox=whitebox_support(jobs),
        device=dict(backend=machine.get('device_backend', 'cuda') if machine else None,
                    vram_limit_gib=machine.get('vram_gib'), ram_limit_gib=machine.get('ram_gib')),
        kinds={'generate': 'Video from a prompt and optional keyframes or references',
               'assemble': 'Join finished clips into one video (cut, crossfade or a styled transition; optional film look)',
               'vlm': 'Ask the local vision-language model about images or sampled video frames',
               'image': 'Generate a picture from text or change input pictures with the local image model',
               'enhance': 'Rewrite a rough idea into a full H3 prompt with the local VLM',
               'export': 'Render a saved revision of an editing project to a video',
               'listen': 'Listen to the sound of an editing project for subtitle lines and times',
               'music': 'Compose music for an editing project and lay it on its second sound track',
               'stems': 'Split the sound of a clip into dialogue, music and ambience on sub-tracks',
               'finish_sound': 'Finish the sound of a joined cut: one score, even loudness, room tone',
               'voice_lines': 'Write down the spoken lines of a sound clip with their start and end',
               'voice': 'Say edited lines again in the original voice and put them back where the originals were',
               'voice_say': 'Say a new line in the voice of a sound clip, as long as a given stretch',
               'image_edit': 'Render a saved revision of an image session to a picture'},
        limits=dict(width=[256, 4096, 32], height=[256, 4096, 32], seconds=[1.625, 60 if continuation else BLOCK_SECONDS],
                    seconds_tested=[4, 15],
                    fps=24, base_steps=[1, 32], refine_steps=[1, 31], references=32, loras=32, lora_strength=[-4, 4],
                    upload_bytes=2 * 1024 ** 3, vlm_images=24, takes=8, batch_jobs=64),
        quality={name: dict(two_pass=plan[0], base_steps=plan[1], refine_steps=plan[2],
                            step_cache=quality_tiers.step_cache(name, quality_tiers.on_mac()),
                            upscale_factor=quality_tiers.upscale_factor(name, quality_tiers.on_mac()))
                 for name, plan in specs.QUALITY.items()},
        aspects=sorted(specs.ASPECTS), native_megapixels=.98,
        tasks=GUIDE['tasks'], media_extensions={k: sorted(v) for k, v in EXTENSIONS.items()},
        loras=sorted(n for n in port.folders.get_filename_list('loras') if n.lower().endswith('.safetensors')),
        lora_trigger_words=list_triggers(port.folders),
        vlm=vlm, queue=dict(running=len(running), pending=len(pending),
                            agent_active=len(jobs.active())),
        docs=dict(guide=PREFIX + '/guide', schema=PREFIX + '/schema', openapi=PREFIX + '/openapi.json'))


def plan(port, value, jobs=None):
    from ..two_pass import plan as sampling_plan
    from ..geometry import geometry
    spec = specs.normalize(value, port=port)
    result = dict(spec={k: v for k, v in spec.items() if k != 'depends_on'}, warnings=[])
    if spec['kind'] != 'generate' or spec.get('refine_from'):
        return result
    from .jobs import continuation_problems, cut_problems, middle_problems, part_prompt_problems, parts_problems
    problems = (continuation_problems(spec) + cut_problems(spec, spec['seconds']) + middle_problems(spec)
                + part_prompt_problems(spec))
    if jobs is not None:
        problems += parts_problems(spec, jobs.port.chain_runner(), work=jobs.continued_work(spec),
                                   planned=jobs.planned_parts(spec))
    else:
        problems += parts_problems(spec, None)
    if problems:
        raise specs.SpecError(problems)
    if jobs is not None:
        jobs.require_continuation(spec)
        if spec.get('continue_from') and not jobs.continuation_ready():
            from .jobs import continuation_unavailable
            raise continuation_unavailable()
    canvas = geometry(spec['width'], spec['height'], seconds=spec['seconds'])
    passes = sampling_plan(canvas, spec['two_pass'], spec['task'], base_steps=spec['base_steps'],
                           refine_steps=spec['refine_steps'])
    result['geometry'] = {k: canvas[k] for k in ('width', 'height', 'frames', 'seconds', 'fps', 'latent_frames')}
    result['sampling'] = dict(two_pass=passes['enabled'], total_steps=passes['total_steps'],
                              first_pass=passes.get('first'), second_pass=passes.get('second') if passes['enabled'] else None)
    if spec.get('sampling_note'):
        result['warnings'].append(spec['sampling_note'])
    result['warnings'].extend(specs.ignored_settings(spec))
    if spec['seconds'] > 15:
        result['warnings'].append('Longer than 15 s is experimental')
    if spec['task'] == 'ref2va':
        result['warnings'].append('Reference generation is experimental')
    if spec['width'] * spec['height'] > 2 * 1024 ** 2:
        result['warnings'].append('Above 2 MP takes much longer and needs more memory')
    from ..chain_plan import plan as chain_plan
    from .length import single_frame_limit
    result['chain_plan'] = chain_plan(spec['seconds'], max_frames=single_frame_limit(spec),
                                     continued=bool(spec.get('continue_from')))
    from .forecast import generation_estimate
    result['estimate'], result['capabilities_revision'] = generation_estimate(port, spec, result['chain_plan'])
    return result


def job_answer(view):
    """One job answers the way a submission does: the job is also under 'job'."""
    return dict(view, job=view)


async def wait_for_job(jobs, row, seconds, *, clock=time.monotonic, sleep=asyncio.sleep):
    if not math.isfinite(seconds) or seconds < 0:
        raise chain_error('invalid_wait', 'wait must be a finite nonnegative number of seconds.',
                          'Use GET /jobs/{id}?wait=25 or wait=0.',
                          details=[dict(field='/wait', allowed='finite number >= 0')])
    deadline = clock() + min(25., seconds)
    while row['status'] not in DONE and clock() < deadline:
        await sleep(min(.5, max(0., deadline - clock())))
    return await asyncio.to_thread(jobs.view, row)


def saved_identity(port, day, run):
    from datetime import date
    from ..comfy_library import _video
    identity = day + '/' + run
    try:
        date.fromisoformat(day)
        _video(port.output_root, identity)
    except (ValueError, TypeError):
        raise chain_error('invalid_library_id', 'day and run must identify a video inside the saved library.',
            'GET /freevideo/agent/v1/library and use an item ID (YYYY-MM-DD/32 lowercase hex characters).',
            details=[dict(field='/day', allowed='valid YYYY-MM-DD'),
                     dict(field='/run', allowed='32 lowercase hex characters')]) from None
    return identity


def library(port, jobs, *, limit=24, before=None, query=None, project=None):
    from ..comfy_library import list_videos
    page = list_videos(port.output_root, before=before, limit=limit)
    by_video = {}
    for row in jobs.rows():
        video = ((row.get('result') or {}).get('video') or {}).get('file')
        if video:
            by_video[video] = row
    items = []
    for item in page['items']:
        folder = port.output_root / Path(item['video']).parent
        try:
            prompt = (folder / 'prompt.txt').read_text(encoding='utf-8')
        except OSError:
            prompt = ''
        agent = by_video.get(item['video'])
        if query and query.lower() not in prompt.lower():
            continue
        if project and (not agent or agent['spec'].get('project') != project):
            continue
        geometry = item.get('geometry') or {}
        items.append(dict(id=item['id'], created_at=item['created_at'], video=library_view(port, item['video']),
                          width=geometry.get('width'), height=geometry.get('height'), seconds=geometry.get('seconds'),
                          preview=item.get('preview'), request_seconds=item.get('request_seconds'),
                          prompt=prompt[:600] + ('…' if len(prompt) > 600 else ''),
                          job=dict(id=agent['id'], label=agent['spec'].get('label'),
                                   project=agent['spec'].get('project')) if agent else None,
                          thumbnail=PREFIX + '/library/' + item['id'] + '/thumbnail'))
    return dict(items=items, next=page['next'])


def _copy_response(web, copy, headers):
    """A file response (ranges included) for a copy that is deleted once it has been sent, or has failed to send."""
    class CopyResponse(web.FileResponse):
        async def prepare(self, request):
            try:
                return await super().prepare(request)
            finally:
                await asyncio.to_thread(Path(self._path).unlink, missing_ok=True)
    return CopyResponse(copy, headers=headers)
