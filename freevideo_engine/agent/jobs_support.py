"""Shared jobs types, constants and helpers."""

import asyncio
import atexit
import hashlib
from copy import deepcopy
import json
import logging
import math
import os
import re
import secrets
import shutil
import stat
from pathlib import Path
import threading
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from . import spec as specs
from . import schema, errors, assets
from .length import single_frame_limit
from ..system import windows

_LOGGER_NAME = __package__ + '.jobs'

ACTIVE = ('waiting', 'queued', 'running', 'cancelling')
CAST_AGAIN = 'POST /freevideo/agent/v1/cast/%s/generate to make the reference pictures again.'
DONE = ('succeeded', 'failed', 'cancelled', 'interrupted')
GPU_KINDS = ('vlm', 'enhance', 'image', 'music', 'stems', 'finish_sound', 'voice', 'voice_say')
IMAGE_ERRORS = errors.IMAGE_ERRORS
IMAGE_WAIT_ERRORS = ('busy', 'busy_video')
IMAGE_WAIT_NOTICES = {
    'video': 'A video is being generated; this picture starts when it finishes. Tell the user that once, then wait.',
    'image': 'Another picture is being generated; this picture starts when it finishes. Tell the user that once, then wait.',
    'gpu': 'The GPU is in use; this picture starts when it is free. Tell the user that once, then wait.',
}


def image_reference(port, relative):
    """The name the image service reads an input picture by.

    It takes files in the input folder itself and its own results as they are, and checks them itself;
    a picture anywhere else under input is copied for this request into the folder the service keeps the
    pictures a request sends, under a random name, and the service removes the copy when the job ends."""
    folder, _, leaf = relative.rpartition('/')
    if folder in ('', 'freevideo-image'):
        return relative
    try:
        source = port.input_path(relative)
        suffix = {'.jpeg': '.jpg', '.jpg': '.jpg', '.webp': '.webp'}.get(source.suffix.lower(), '.png')
        name = 'freevideo-image-ref/%s%s' % (uuid.uuid4(), suffix)
        target = port.input_root / name
        target.parent.mkdir(exist_ok=True)
        if target.parent.is_symlink():
            raise OSError('The request folder is a link')
        part = target.with_name('%s.%s.part' % (target.name, uuid.uuid4().hex[:8]))
        try:
            shutil.copyfile(source, part)
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
        return name
    except OSError:
        raise JobError('invalid_media', IMAGE_ERRORS['invalid_media']) from None


USER_STOP_NEXT = ('The user stopped this job on the page, and the page already shows it as stopped. Send no message '
                  'about it, and do not retry or resume it unless they ask. Wait for what they say next.')


def user_stop_notice(row):
    """What a job the user stopped on the page tells the agent. A job the agent cancelled, and one that finished
    some other way before the stop took hold, read as before."""
    stopped = row.get('cancelled_by') == 'user' and row.get('status') not in ('succeeded', 'failed', 'interrupted')
    return dict(cancelled_by='user', next=USER_STOP_NEXT) if stopped else {}


PEOPLE_NEED_QWEN = ('Placing people needs Qwen-Image 2.1, whose licence is for non-commercial work only: submit again with '
                    'model qwen-image-2.1-turbo to use it anyway, or describe the people in the prompt and give their '
                    'pictures as images.')


class JobError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details

    def view(self):
        if self.details.get('show') is True:
            # A fixed sentence written at the raise site (no path, name or backend text): it is the reason.
            return errors.build(self.code, validation=True, message=self.message, details=[],
                                retry_after_seconds=self.details.get('retry_after_seconds'),
                                kind=self.details.get('kind'), report_id=self.details.get('report_id'))
        return errors.build(self.code, details=self.details.get('details'),
                            owner=self.details.get('owner'),
                            retry_after_seconds=self.details.get('retry_after_seconds'),
                            kind=self.details.get('kind'), report_id=self.details.get('report_id'),
                            **({'other_usage': self.details['other_usage']} if 'other_usage' in self.details else {}))


class ManagedByProduction(JobError):
    """A film's child job: only the film may decide whether another version runs."""
    status = 409

    def __init__(self, production):
        super().__init__('managed_by_production', errors.ERRORS['managed_by_production'][2])
        self.production = production

    def view(self):
        return errors.build(self.code, validation=True, details=[],
                            next_action='This take belongs to film %s; reshoot the shot or wait for the user to continue.' % self.production)


def chain_error(code, message, next_action, *, details=None, retryable=False):
    return JobError(code, message, details=details or [], next=next_action, retryable=retryable)


def single_block(spec, seconds=None):
    from ..chain_plan import PlanError, plan
    try:
        return plan(spec['seconds'] if seconds is None else seconds, max_frames=single_frame_limit(spec),
                    continued=bool(spec.get('continue_from')))['single']
    except PlanError:
        return False  # Too long for one generation and it cannot be cut into parts: parts_problems says so.


def continuation_problems(spec, prefix='', *, editor=None):
    """Continuing a video (a second block, or continue_from) runs only on two-pass text generation.

    The engine refuses the continuation block itself, after the first block has already been made.
    """
    if spec['kind'] != 'generate' or spec.get('refine_from'):
        return []
    if not (any(block['after'] for block in editor['blocks']) if editor is not None
            else spec.get('continue_from') or not single_block(spec)):
        return []
    why = ' when continuing a saved video or generating multiple blocks'
    problems = []
    if not spec['two_pass']:
        # The quality name is a contract enum, never caller text.
        if spec.get('sampling_note'):
            # Two-pass was asked for with a first-pass count other than 8: it runs one pass.
            problem = schema.diagnostic(prefix + '/quality',
                                        '"light" or "medium" (two-pass), or sampling.two_pass=true with base_steps=8,' + why, None)
            got = '%d first-pass steps (one pass)' % spec['base_steps']
        else:
            problem = schema.diagnostic(prefix + '/quality', '"light" or "medium" (two-pass), or sampling.two_pass=true,' + why, None)
            got = '"%s" (one pass)' % spec['quality']
        problems.append(dict(problem, got=got, message=problem['message'].replace('received None', 'received ' + got)))
    if spec['preview']:
        problems.append(schema.diagnostic(prefix + '/preview', 'false' + why, True))
    others = [key for key, value in spec['media'].items() if key != 'references' and value]
    # A sound used as it is plays the continued part; it is not one of the pictures.
    pictures = [item for item in spec['media'].get('references') or [] if item.get('use') != 'original']
    if others:
        problems.append(schema.diagnostic(prefix + '/media', 'only references' + why + ' (continue_from carries the previous video)',
                                          None))
    elif len(pictures) > specs.CONTINUED_PICTURES or not all(specs.still_picture(item) for item in pictures):
        problems.append(schema.diagnostic(prefix + '/media/references', 'at most %d pictures%s' % (specs.CONTINUED_PICTURES, why),
                                          len(pictures)))
    return problems


def original_audio_problems(spec, input_root, prefix='', *, editor=None):
    """An audio file used as it is sets the video's length. Settings that depend on the length of the video
    are refused with it; the length itself is read from the file (the spec's seconds is replaced, so every later
    check, the plan and the saved length use it). A file that is not yet in the input folder is read when the job starts."""
    if spec['kind'] != 'generate' or spec.get('refine_from'):
        return []
    rows = [row for row in spec['media'].get('references') or [] if row.get('use') == 'original']
    if not rows:
        return []
    why = ' when an audio reference is used as it is (the video follows the audio)'
    problems = []
    if spec.get('part_prompts'):
        problems.append(schema.diagnostic(prefix + '/part_prompts', 'absent' + why, None))
    if editor is not None:
        problems.append(schema.diagnostic(prefix + '/media/references', 'a plain request, not an editor part' + why, None))
    if problems or 'file' not in rows[0]:
        return problems
    from ..audio_use_request import selection
    from ..original_audio import AudioUseError
    value = dict(file=rows[0]['file'], use='original', **({'range': rows[0]['range']} if 'range' in rows[0] else {}))
    try:
        chosen = selection(value, str(input_root))
    except AudioUseError as error:
        return [schema.diagnostic(prefix + '/media/references', 'audio that can be used as it is (%s)' % error.message_en, None)]
    except (ValueError, OSError):
        return []
    if spec.get('continue_from'):
        # The part starts OVERLAP frames before the selection, on the audio of the frames the saved video holds.
        from ..original_audio_chain import sample_at
        from ..chain_plan import OVERLAP
        if chosen['range']['start_sample'] < sample_at(OVERLAP, chosen['sample_rate']):
            return [schema.diagnostic(prefix + '/media/references',
                                      'audio that can be used as it is (%s)' % AudioUseError('audio_original_lead').message_en, None)]
    from ..geometry import geometry
    spec['seconds'] = float(chosen['seconds'])
    canvas = geometry(spec['width'], spec['height'], seconds=spec['seconds'])
    spec['frames'], spec['output_seconds'] = specs.saved_length(canvas, spec)
    return []


def middle_problems(spec, prefix=''):
    """A middle picture must sit between the first and last frame of the video, on a frame of its own."""
    middle = spec['media'].get('middle') if spec['kind'] == 'generate' and not spec.get('refine_from') else None
    if not middle:
        return []
    from ..geometry import geometry
    frames = geometry(spec['width'], spec['height'], seconds=spec['seconds'])['frames']
    problems, seen = [], {}
    for index, item in enumerate(middle):
        frame = round(item['at'] * 24)
        where = prefix + '/media/middle/%d/at' % index
        if not 1 <= frame <= frames - 2:
            problems.append(schema.diagnostic(where, 'a time from %.2f to %.2f seconds in this %.2f s video' % (
                1 / 24, (frames - 2) / 24, frames / 24), item['at']))
        elif frame in seen:
            problems.append(schema.diagnostic(where, 'a time at least one frame (1/24 s) from picture %d' % seen[frame], item['at']))
        seen.setdefault(frame, index)
    return problems


def cut_problems(spec, seconds, prefix='', *, editor=None):
    """A shot cut at or after the end of the video never appears; refuse it before anything is generated."""
    if spec['kind'] != 'generate' or spec.get('refine_from') or spec.get('continue_from') or seconds is None:
        return []
    if any(block['after'] for block in editor['blocks']) if editor is not None else not single_block(spec, seconds):
        return []  # Every block of a continued video reads the same text.
    late = [cut for cut in specs.cut_times(spec.get('prompt')) if cut >= seconds]
    if not late:
        return []
    problem = schema.diagnostic(prefix + '/prompt', 'shot cuts ("[Shot N] At MM:SS.mmm") before the end of the '
                                '%.3f s video' % seconds, None)
    got = 'a cut at %02d:%06.3f' % divmod(late[0], 60)
    return [dict(problem, got=got, message=problem['message'].replace('received None', 'received ' + got))]


def part_prompt_problems(spec, prefix=''):
    """part_prompts gives one description per planned part; the chain backend refuses any other count."""
    if spec['kind'] != 'generate' or not spec.get('part_prompts'):
        return []
    from ..chain_plan import PlanError, plan
    try:
        count = len(plan(spec['seconds'], max_frames=single_frame_limit(spec),
                         continued=bool(spec.get('continue_from')))['blocks'])
    except PlanError:
        return []  # parts_problems names the length.
    given = len(spec['part_prompts'])
    if given == count:
        return []
    allowed = '%d description%s, one for each of the chain_plan.blocks POST /plan gives for %g s' % (
        count, '' if count == 1 else 's', spec['seconds'])
    return [schema.diagnostic(prefix + '/part_prompts', allowed, given)]


def _continued_part_problem(seconds, chain):
    """True when a video that continues another has a part the backend refuses, or is under MIN_TAIL_SECONDS.

    The backend compares each part's node input frames (overlap included); a part that
    another part continues is at least MIN_PART_SECONDS long, the last part MIN_TAIL_SECONDS.
    """
    from ..chain_plan import MIN_PART_FRAMES, MIN_TAIL_FRAMES, MIN_TAIL_SECONDS
    blocks = chain['blocks']
    return seconds < MIN_TAIL_SECONDS or any(
        block['frames'] < (MIN_TAIL_FRAMES if index == len(blocks) - 1 else MIN_PART_FRAMES)
        for index, block in enumerate(blocks))


def length_problem(seconds, continued, prefix='', *, minimum=None, frames=None):
    """Suggest nearby whole-second lengths the same planner, device limit (`frames`) and minimum accept."""
    from ..chain_plan import PlanError, plan
    available = []
    for candidate in range(max(1, int(seconds) - 30), int(seconds) + 31):
        try:
            chain = plan(candidate, max_frames=frames, continued=continued)
        except PlanError:
            continue
        if not continued or not _continued_part_problem(candidate, chain):
            available.append(candidate)
    if minimum is not None and seconds >= minimum:
        minimum = None  # long enough on its own: the length only cannot be cut into parts that long
    nearby = [s for s in available if s < seconds][-2:] + [s for s in available if s > seconds][:2]
    rule = ('at least %d s per continued part' % minimum if minimum is not None
            else 'a length that can be split into supported parts')
    allowed = rule + ('; available lengths: ' + ', '.join('%d s' % s for s in nearby) if nearby
                      else '; this device makes no length near this one at this size')
    problem = schema.diagnostic(prefix + '/seconds', allowed, seconds, nearest=nearby)
    if not nearby:
        problem['next'] = 'Try a smaller width and height.'
    if minimum is not None:
        problem['message'] = ('Each continued part must be at least %d seconds. Make it longer. ' % minimum
                              + problem['message'])
    return problem


def parts_problems(spec, runner, prefix='', *, editor=None, work=None, planned=None):
    """One video continues through a limited number of parts; say so before anything is generated.

    The chain backend refuses the same request when the chain is created, with the same sentence.
    `work` is the saved video continue_from names (output-relative), or None while it cannot be told.
    `planned` is the number of parts an unfinished job it continues will have, when that is known instead.
    """
    if spec['kind'] != 'generate' or spec.get('refine_from'):
        return []
    from ..chain_plan import MIN_TAIL_SECONDS, PlanError, parts_limit, plan
    from ..chain_runner import ChainShortPartsTooMany, ChainTooLong
    from ..chain_store import reference
    continued, frames = bool(spec.get('continue_from')), single_frame_limit(spec)
    if editor is None:
        # Planning errors must not be swallowed by the source-depth fallback below.
        try:
            chain = plan(spec['seconds'], max_frames=frames, continued=continued)
        except PlanError:
            return [length_problem(spec['seconds'], continued, prefix, frames=frames)]
        if continued and _continued_part_problem(spec['seconds'], chain):
            return [length_problem(spec['seconds'], continued, prefix, minimum=MIN_TAIL_SECONDS, frames=frames)]
    if runner is None:
        return []
    # A video with a continuing part shorter than full_part_frames has fewer parts, unless every part sees the first frame.
    limit, full = runner.max_parts, runner.full_part_frames
    short_limit = parts_limit(True, spec.get('first_frame_reference') is True, limit)

    def short_blocks(blocks):
        return any(block['frames'] < full for index, block in enumerate(blocks) if index or continued)
    try:
        with runner.lock:
            if editor is not None:
                rows = [dict(id=b['id'], after=reference(b.get('after')), before=reference(b.get('before')),
                             inputs=dict(frames=b['frames'])) for b in editor['blocks']]
                lineage = runner._lineage(dict(id=None, blocks=rows)).values()
                earlier, needed = 0, max(parts for parts, _ in lineage)
                short = max((parts for parts, flag in lineage if flag), default=0)
            else:
                # A source the backend has no record of counts as one part, as it does there.
                earlier, made_short = ((runner._work_lineage(work, ()) if work else (planned or 1, False))
                                       if continued else (0, False))
                needed = earlier + len(chain['blocks'])
                short = needed if made_short or short_blocks(chain['blocks']) else 0
    except (ValueError, KeyError, TypeError):
        return []  # Not a chain the backend accepts; it says why when the chain is created.
    if needed <= limit and short <= short_limit:
        return []
    error = ChainTooLong(needed, limit) if needed > limit else ChainShortPartsTooMany(short, short_limit)
    if editor is not None:
        problem, got = schema.diagnostic(prefix + '/target', 'a range that takes at most %d parts' % error.limit, None), '%d parts' % error.parts
    else:
        # A length the planner refuses does not fit; a part that continues a video is at least MIN_PART_SECONDS.
        def fits(seconds):
            try:
                blocks = plan(seconds, max_frames=frames, continued=continued)['blocks']
            except ValueError:
                return False
            return earlier + len(blocks) <= (short_limit if made_short or short_blocks(blocks) else limit)
        shortest = MIN_TAIL_SECONDS
        fit = next((s for s in range(int(spec['seconds']), shortest - 1, -1) if fits(s)), None)
        if fit is None:
            problem = schema.diagnostic(prefix + '/continue_from', 'a video of fewer than %d parts' % error.limit, None)
            got = 'a video of %d parts' % earlier
        else:
            problem, got = schema.diagnostic(prefix + '/seconds', 'at most %d' % fit, spec['seconds']), None
    message = problem['message'] if got is None else problem['message'].replace('received None', 'received ' + got)
    if isinstance(error, ChainShortPartsTooMany):
        # Say why, and which way out is open: the first frame is not locked when the audio is used as it is.
        from ..chain_plan import FULL_PART_SECONDS
        sound = any(item.get('use') == 'original' for item in spec['media'].get('references') or [])
        message += (' Short parts drift in framing and colour over several parts unless every part also sees the first frame; '
                    + ('that is not available when an audio reference is used as it is, so make every continuing part at least %d seconds long.'
                       if sound else 'set first_frame_reference or make every continuing part at least %d seconds long.') % FULL_PART_SECONDS)
    return [dict(problem, got=got or problem['got'], message='%s %s' % (error, message))]


def continuation_unavailable():
    return chain_error('continuation_unavailable', 'This backend cannot continue multiple video blocks.',
                       'Use POST /plan for a supported single block (unknown limit: seconds<=15), or enable continuation and resume.')


def library_id(relative):
    parts = Path(relative).parts
    identity = '/'.join(parts[1:3]) if len(parts) == 4 and parts[0] == 'FreeVideo' else None
    if identity and specs.LIBRARY_ID.fullmatch(identity):
        return identity
    raise chain_error('invalid_output', 'The chain output is not a saved library video.',
                      'Read the job again after repairing the saved output, then resume it.')


def library_view(port, relative):
    identity = library_id(relative)
    view = dict(file=relative, url='/freevideo/agent/v1/library/%s/file' % identity)
    return view


def result_view(result):
    """Normalize retained library URLs at presentation time, without changing receipts."""
    value = deepcopy(result)
    if not isinstance(value, dict):
        return value
    blocks = value.get('blocks')
    items = [value] + ([b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else [])
    for item in items:
        video = item.get('video')
        if not isinstance(video, dict):
            continue
        identity = item.get('library_id')
        if not isinstance(identity, str) or not specs.LIBRARY_ID.fullmatch(identity):
            identity = None
            relative = video.get('file')
            if not relative and isinstance(video.get('url'), str) and video['url'].startswith('/view?'):
                query = parse_qs(urlsplit(video['url']).query)
                if query.get('type', ['output'])[0] == 'output':
                    relative = '/'.join((query.get('subfolder', [''])[0], query.get('filename', [''])[0]))
            try:
                identity = library_id(relative) if relative else None
            except (JobError, TypeError, ValueError):
                pass
        if identity:
            base = '/freevideo/agent/v1/library/' + identity
            video['url'] = base + '/file'
            if 'thumbnail' in item:
                item['thumbnail'] = base + '/thumbnail'
        else:
            video.pop('url', None)
            item.pop('thumbnail', None)
    return assets.public(value)


def replace(row, value):
    """Make a shared job row equal to value without ever leaving it empty: views read rows off the lock."""
    row.update(value)
    for key in [k for k in row if k not in value]:
        del row[key]


def now():
    return time.time()


def iso(stamp):
    try:
        return None if stamp is None else time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(stamp))
    except (OSError, OverflowError, TypeError, ValueError):
        return None


class _Warmed:
    """A submit's capability source inside Jobs.lock: the studio's answer as it stands, never a wait."""
    def __init__(self, port):
        self.port = port

    def capability_snapshot(self, query):
        table = self.port.capability_snapshot(query)
        # Still being worked out after the wait before the lock: the unknown limit, as a timeout gives.
        return dict(status='unavailable') if table.get('status') == 'computing' else table


class _ReceiptWrites:
    """Windows receipt outbox. Backoff never holds this lock or Jobs.lock.

    A complete, fsynced pending file is also a restart receipt. Revisions keep an
    older pending file from superseding a newer receipt if cleanup was interrupted.
    The writer never takes Jobs.lock, including when shutdown waits for it.
    """
    def __init__(self, directory):
        self.directory = directory
        self.lock = threading.RLock()
        self.pending = {}
        self.revision = 0
        self.worker = None
        self.stopped = threading.Event()
        self.registered = False

    def save(self, row):
        with self.lock:
            self.revision += 1
            value = {k: v for k, v in row.items() if not k.startswith('_')}
            value['_receipt_revision'] = self.revision
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary = self.directory / (row['id'] + '.' + uuid.uuid4().hex + '.pending')
            try:
                with temporary.open('x', encoding='utf-8') as stream:
                    json.dump(value, stream, indent=1)
                    stream.flush()
                    os.fsync(stream.fileno())
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
            previous = self.pending.get(row['id'])
            self.pending[row['id']] = temporary
            if previous is not None:
                self._remove(previous)
            self.retry()

    @staticmethod
    def _remove(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # A stale pending receipt has a lower revision and cannot win on load.

    def _flush(self):
        # The same lock serializes snapshot publication and retries, so a retry
        # cannot overwrite a later cancellation, resume or updated result.
        with self.lock:
            for identity, temporary in list(self.pending.items()):
                try:
                    os.replace(temporary, self.directory / (identity + '.json'))
                except OSError:
                    continue
                del self.pending[identity]
                for stale in self.directory.glob(identity + '.*.pending'):
                    self._remove(stale)
            if not self.pending and self.registered:
                atexit.unregister(self.close)
                self.registered = False

    def retry(self):
        with self.lock:
            self._flush()
            if not self.pending:
                return
            if not self.registered:
                atexit.register(self.close)
                self.registered = True
            if self.worker is None and not self.stopped.is_set():
                self.worker = threading.Thread(target=self._backoff, name='agent-receipts', daemon=True)
                self.worker.start()

    def _backoff(self):
        # Including retry()'s first attempt: eight tries, 2.8 seconds of waiting.
        try:
            for attempt in range(1, 8):
                if self.stopped.wait(.1 * attempt):
                    return
                self._flush()
                with self.lock:
                    if not self.pending:
                        return
            logging.getLogger(_LOGGER_NAME).warning('Agent receipts remain pending; will retry on save, tick or shutdown')
        finally:
            with self.lock:
                self.worker = None

    def close(self):
        self.stopped.set()
        with self.lock:
            worker = self.worker
        if worker is not None:
            worker.join()
        for attempt in range(8):
            self._flush()
            with self.lock:
                if not self.pending:
                    break
            if attempt < 7:
                time.sleep(.1 * (attempt + 1))
        with self.lock:
            if self.pending:
                logging.getLogger(_LOGGER_NAME).warning('Agent receipts retained for recovery on restart')
            if self.registered:
                atexit.unregister(self.close)
                self.registered = False


# A finished Agent task keeps what it asked for (prompts, lines, pictures, answers) only this long.
RECORD_RETENTION = 30 * 24 * 3600
_KEPT = ('id', 'kind', 'status', 'created_at', 'updated_at', 'started_at', 'finished_at', 'depends_on', 'parent', 'take')


def forget_record(row):
    """A finished task cut down to what is needed to know it ran: id, kind, status, times, the task it hangs under,
    a short failure code, and the work number (run folder) or picture file it made. Everything it was asked or
    answered - prompts, labels, lines, questions, pictures, local paths - is gone. Pure: ``row`` is not changed."""
    value = {key: deepcopy(row[key]) for key in _KEPT if key in row}
    value['spec'] = {}
    value['work_deleted'] = True
    error = row.get('error')
    if isinstance(error, dict) and isinstance(error.get('code'), str):
        value['error'] = dict(code=error['code'][:64])
    result, kept = row.get('result'), {}
    if isinstance(result, dict):
        for key in ('run', 'work'):
            if isinstance(result.get(key), str):
                kept[key] = result[key]
        for key in ('video', 'image'):
            item = result.get(key)
            if isinstance(item, dict) and isinstance(item.get('file'), str) and not re.match(r'^(?:/|[A-Za-z]:|\\\\)', item['file']):
                kept[key] = dict(file=item['file'])
            elif isinstance(item, str) and not re.match(r'^(?:/|[A-Za-z]:|\\\\)', item):
                kept[key] = item
        if isinstance(result.get('file'), str) and not re.match(r'^(?:/|[A-Za-z]:|\\\\)', result['file']):
            kept['file'] = result['file']
    if kept:
        value['result'] = kept
    return value




VLM_ERRORS = {
    'busy': 'The GPU was busy; the job can be submitted again',
    'model_missing': 'The prompt VLM is not installed; install it from Eclipse Settings or POST /freevideo/agent/v1/vlm/install',
    'ram_space': 'The local VLM needs about 11 GiB of available RAM',
    'context_length': 'The question or images are too long for the local VLM',
    'invalid_output': 'The VLM answer did not follow the required format',
    'vlm_invalid_json': 'The VLM did not return valid JSON',
    'out_of_memory': 'The local VLM ran out of memory',
    'timeout': 'The local VLM took longer than 10 minutes',
    'image_size': 'An image is larger than 50 megapixels',
    'unsupported_media': 'The local VLM reads images only',
}
