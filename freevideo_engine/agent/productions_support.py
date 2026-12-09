"""Shared productions types, constants and helpers."""

import asyncio
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
from statistics import median
import tempfile
import threading
import time
import uuid

from . import drama, production, schema, spec, errors, operation_receipts, take_qa
from .jobs import DONE, JobError, iso, parts_problems
from .forecast import generation_estimate
from .length import WAIT_SECONDS, capability_table, single_frame_limit
from .. import chain_plan

_LOGGER_NAME = __package__ + '.productions'

SHEET_LEAST, SHEET_MOST = 6, 24  # frames per take when the caller gives no count: one per second

MAX_GENERATION = 4  # Generations are zero-based: original 0, reshoots 1 through 4.
MAX_CHILDREN = 60   # Includes assembly, rejected submissions and resumed attempts.
# A film's own limit grows with its shots (9 Dec 2026): 60 in all ran short of a 13-shot film with best-of-3 takes and
# reshoots (a stress film used 57), and the film then stopped hours in. Each shot may use this many, plus joins.
CHILDREN_PER_SHOT, CHILDREN_EXTRA = 12, 12


def child_limit(state):
    """The most child jobs one film may use: MAX_CHILDREN, or more for a film with many shots."""
    shots = len((state or {}).get('shots') or ())
    return max(MAX_CHILDREN, CHILDREN_PER_SHOT * shots + CHILDREN_EXTRA)
MAX_WAITERS = 32    # Long GET waits served at once; more callers receive the current state.
MAX_WAIT = 25
# A joined film's master copy, made larger frame by frame once the film is joined (and its end card added): the long
# side in pixels. screenplay.master picks one; '1080p' unless it says otherwise (6 Dec 2026: films render 1344x768).
SPARE_DAYS = 7   # days after a film is finished before the takes it does not use are deleted


def spare_days(environ=None):
    """Days before a finished film's unused takes are cleared (FREEVIDEO_SPARE_DAYS), or None when 'off'."""
    value = (os.environ if environ is None else environ).get('FREEVIDEO_SPARE_DAYS', '').strip().lower()
    if value in ('off', 'never', 'no'):
        return None
    try:
        return max(0., float(value)) if value else SPARE_DAYS
    except ValueError:
        return SPARE_DAYS


MASTERS = {'1080p': 1920, '4k': 3840, '4k-quick': 3840, 'off': None}
# Which upscaler a master uses: Kandinsky by default; '4k-quick' is the RelayVSR preview (8 Dec 2026).
MASTER_UPSCALERS = {'4k-quick': 'relayvsr'}
DEFAULT_MASTER = 'off'   # Jason, 7 Dec 2026: no upscale unless a film asks (the page already sent off)
MASTER_WAIT = 6 * 3600
SCORE_EXTRA = 8.   # seconds of score past the film's end, for the end card's hold (the finisher fades it out)


def score_words(play):
    """What the film's own score should sound like (screenplay.score), for the
    music model; None when the film asks for no score of its own (then a brand's music, if any, is used)."""
    for key in ('score',):
        value = play.get(key)
        if isinstance(value, str) and value.strip() and value.strip().lower() not in ('none', 'no', 'n/a', 'off'):
            return '%s, instrumental film score, no vocals' % ' '.join(value.split())[:300]
    return None   # seconds a master waits for the graphics card to be free of renders before it gives up
READY_SECONDS = 20.  # A long shot that needs the first table after a start waits this long more, then is asked to retry.
REQUEST_ID = re.compile(r'r-[0-9a-f]{32}')
_NAME = re.compile(r'[A-Za-z0-9_-]{1,64}')
_POINTER = re.compile(r'(?:/(?:[A-Za-z0-9_-]{1,64}|\?))*|/')
_GOT = re.compile(r'missing|None|True|False|-?\d{1,20}(?:\.\d{1,20})?(?:e[+-]?\d{1,3})?|<string length \d{1,9}>|<[A-Za-z_]{1,32}>')
_ROW_KEYS = frozenset(('path', 'field', 'allowed', 'got', 'message', 'next'))


def written_lines(state, shot_id):
    """The spoken lines the script gives shot `shot_id`. A production's own shots keep only their takes; the lines stay
    in the screenplay. Read from the production's shot, every take counted as having no lines, so its real line was
    taken out as made-up talking and never checked (1 to 8 Dec 2026)."""
    written = next((s for s in state.get('screenplay', {}).get('shots') or () if s.get('id') == shot_id), {})
    return [row['line'] for row in written.get('lines') or () if isinstance(row, dict) and row.get('line')]


def laid_ids(state):
    """Ids of the filmed shots shown over another shot (picture only), which are not clips of their own in the join."""
    play = state.get('screenplay') if isinstance(state.get('screenplay'), dict) else {}
    return {s.get('id') for s in play.get('shots') or () if isinstance(s, dict) and s.get('over') is not None}


def screen_source(item):
    """A screen's recording or picture as an assemble source: {file} or {library}, with start and end."""
    source = item['screen']
    source = {'file': source} if isinstance(source, str) else dict(source)
    return source


def overlays(state, refs, clip_shots):
    """What a join lays over its clips, picture only: screens (the user's recordings) and filmed shots marked "over".

    refs: the chosen job ref of every production shot, in the join's order. clip_shots: the shot id of every clip of the
    join. Each row names its host clip (the first clip of the host shot) and the last clip of that shot (until)."""
    play = state.get('screenplay') if isinstance(state.get('screenplay'), dict) else {}
    # By the take, not by place: shots moved in Change the film join in another order than they were written.
    owner = {t.get('job'): shot['id'] for shot in state.get('shots') or () for t in shot.get('takes') or ()}
    jobs = {owner[ref]: ref for ref in refs if ref in owner}
    rows = []
    laid = [(s, None) for s in play.get('screens') or () if isinstance(s, dict)]
    laid += [(s, jobs.get(s.get('id'))) for s in play.get('shots') or () if isinstance(s, dict) and s.get('over') is not None]
    hosts = {s.get('id'): s for s in play.get('shots') or () if isinstance(s, dict)}
    for item, ref in laid:
        host = item.get('over')
        if host not in clip_shots:
            continue
        first = clip_shots.index(host)
        until = len(clip_shots) - 1 - clip_shots[::-1].index(host)
        row = dict(clip=first, until=until, id=item['id'], kind='screen' if 'screen' in item else 'shot')
        if 'screen' in item:
            row['source'] = screen_source(item)
            if 'seconds' in item or 'show' in item:
                row['seconds'] = item.get('show', item.get('seconds'))
            if item.get('phone', play.get('phone')):
                row['phone'] = item.get('phone', play.get('phone'))
            if 'tap' in item:
                row['tap'] = item['tap']
        else:
            row['source'] = dict(job_ref=ref)
            row['seconds'] = item.get('show', min(drama.shot_seconds(play, item), LAID_SECONDS))
        if 'line' in item:
            row['line'] = item['line']
            row['lines'] = len(hosts.get(host, {}).get('lines') or ())
        if 'at' in item:
            row['at'] = item['at']
        rows.append(row)
    return rows


LAID_SECONDS = 2.   # a filmed shot laid over another shows this long unless it says (show)
INSERT_DISSOLVE = .2   # seconds of dissolve in and out of an insert in a film joined with cuts


def join_finish(state, join):
    """The look of a join, and one transition per join of its clips when it uses a styled move: a shot that
    continues the shot before it (the same moment, no cut in the story) is joined with a plain cut, so a whip or a
    flash lands only where the story cuts. A crossfade or a cut stays the same everywhere, as before."""
    extra = {}
    if join.get('look', 'none') != 'none':
        extra['look'] = join['look']
    if join.get('letterbox'):
        extra['letterbox'] = True
    kind = join['transition']
    if kind == 'cut' and not join.get('pieces'):
        # Inserts (an app screen, a product, a place) dissolve in and out briefly instead of hard-cutting: the hand edit
        # of a tall promo did this and read better than Eclipse's cuts (3 Dec 2026).
        shots = production.join_shots(state, join) if state.get('shots') else []
        play = state.get('screenplay') if isinstance(state.get('screenplay'), dict) else {}
        written = {s.get('id'): s for s in play.get('shots') or () if isinstance(s, dict)}
        ready = len(join.get('takes') or ()) == len(shots)
        laid = laid_ids(state)
        shots = [s for s in shots if s.get('id') not in laid]   # shown over another shot, not a clip of their own
        inserts = [drama.is_insert(play, written.get(s.get('id'))) for s in shots]
        if len(shots) >= 2 and ready and any(inserts):
            extra['transitions'] = ['crossfade' if inserts[i] or inserts[i + 1] else 'cut' for i in range(len(shots) - 1)]
            extra['transition_seconds'] = INSERT_DISSOLVE
        return extra
    if kind == 'crossfade' or join.get('pieces'):
        return extra
    shots = production.join_shots(state, join)
    if len(shots) < 2 or len(join.get('takes') or ()) != len(shots):
        return extra
    laid = laid_ids(state)
    shots = [s for s in shots if s.get('id') not in laid]
    if len(shots) < 2:
        return extra
    extra['transitions'] = ['cut' if shot.get('continues') else kind for shot in shots[1:]]
    return extra


def _quoted(title):
    return '"%s"' % title if title else 'the film'


def _beats(play):
    """The outline the user confirms before shooting: what happens in each beat, one line each; none without an outline."""
    outline = play.get('outline') if isinstance(play.get('outline'), dict) else {}
    return [' '.join(beat['what'].split()) for beat in outline.get('beats') or []] or None


def _detail(value):
    """Domain details carry identifiers only; anything else is not repeated."""
    if value is None or type(value) in (bool, int):
        return value
    return value if isinstance(value, str) and _NAME.fullmatch(value) else '?'


def _rows(error):
    """Shared diagnostics for a domain error: validator-made rows stay, other problems are rebuilt."""
    if not error.problems:
        return [{k: _detail(v) for k, v in error.details.items()}] if error.details else []
    rows = []
    for row in error.problems:
        if row.get('_safe'):
            rows.append({k: deepcopy(v) for k, v in row.items() if k != '_safe'})
        else:
            # Character names are caller-chosen keys: a pointer may name the place, never the key.
            path = re.sub(r'(?<=/characters/)[^/]*', '?', row['path']) if isinstance(row.get('path'), str) else row.get('path')
            rows.append({k: v for k, v in schema.problem_diagnostic(
                path, production._public(row.get('message'))).items() if k != '_safe'})
    return rows


def pictures_each(resolved):
    """Pictures per person a shot used; None when no card was carried."""
    return resolved['pictures_each'] if resolved['people'] else None



def ensemble_shot(resolved, shot, item):
    """Whether a film shot uses the Ensemble model (faces of several cast characters held): two or more people with
    cards (or one with a storyboard first frame: drama.cast_references), a shot that does not continue another take, and no LoRAs
    (the Ensemble model takes none)."""
    return ((len(resolved.get('people') or ()) >= 2 or resolved.get('ensemble')) and not shot.get('continues')
            and not (item or {}).get('loras') and bool(resolved.get('references')))

class MaterialRejected(JobError):
    """External callers named material the content-only boundary does not admit: the job validation error."""
    status = 422

    def __init__(self, rows):
        super().__init__('invalid_request', 'The material is not accepted here.')
        self.rows = rows

    def view(self):
        return errors.validation(self.rows)


# A paused film keeps its own wording; the shared code's text speaks of work sessions.
FILM_STOPPED_NEXT = 'Wait for the user to continue the film; do not retry or start a new one.'


class ProductionFailure(JobError):
    def __init__(self, error):
        super().__init__(error.code, error.message)
        self.status = errors.PRODUCTION_STATUS.get(error.code, errors.ERRORS[error.code][0])
        message = production._public(error.message) if isinstance(error.message, str) else ''
        rows = _rows(error)
        if error.code == 'invalid_screenplay' and rows and all('field' in row for row in rows):
            # Like a request validation error: every problem with its field, as the tool text shows only this.
            message = '; '.join(row['message'] for row in rows)[:2000]
        self.error = errors.build(error.code, validation=True, message=message[:2000],
            details=rows, next_action=(FILM_STOPPED_NEXT if error.code == 'stopped_by_user' else error.next))
        if error.code == 'not_ready':
            self.error['retryable'] = False

    def view(self):
        return deepcopy(self.error)


def _domain(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except production.ProductionError as error:
        raise ProductionFailure(error) from None


def _safe_row(row):
    """The row unchanged when it is exactly what schema.diagnostic would have produced, else None."""
    if not isinstance(row, dict) or set(row) != _ROW_KEYS or not all(isinstance(row[k], str) for k in _ROW_KEYS):
        return None
    path, allowed, got = row['path'], row['allowed'], row['got']
    if (row['field'] != path or not _POINTER.fullmatch(path) or not _GOT.fullmatch(got)
            or not 0 < len(allowed) <= 200 or any(c in allowed for c in '/\\\n\r')):
        return None
    if row['message'] != '%s must be %s; received %s.' % (path, allowed, got):
        return None
    if row['next'] != 'Set %s to %s.' % (path, allowed) and not (
            row['next'].startswith('Use %s ' % path) and row['next'].endswith('.') and len(row['next']) <= 300
            and not any(c in row['next'][len(path):] for c in '\\\n\r')):
        return None
    return dict(row)


def _safe_error(error):
    """Use the job boundary, never production._public's best-effort path regex.

    Rebuilding legacy/backend errors removes arbitrary strings (including paths
    with spaces). Only the service's own request id format and exact schema
    diagnostics survive; everything else is rebuilt from the code table.
    """
    if not isinstance(error, dict) or not error:
        return None
    code = error.get('code') if isinstance(error.get('code'), str) else None
    request = error.get('request_id')
    request = request if isinstance(request, str) and REQUEST_ID.fullmatch(request) else errors.request_id()
    details = error.get('details')
    result = errors.build(code, details=details, request=request, action_required=code != 'cancelled')
    rows = [_safe_row(row) for row in details] if isinstance(details, list) and details else []
    if rows and all(rows):
        result.update(details=rows, message='; '.join(row['message'] for row in rows))
    return dict(result, **errors.reasons(error))


def failure(view):
    """The current failure, excluding old takes superseded by a usable take."""
    if view.get('stalled'):
        return view['stalled'], None
    join = view.get('join') or {}
    if join.get('state') in ('failed', 'interrupted') and join.get('error'):
        return join['error'], join.get('task')
    for shot in view.get('shots', []):
        if shot['state'] == 'failed':
            take = next((t for t in reversed(shot['takes']) if t.get('error') and not t['stale']), {})
            if take:
                return take['error'], take.get('task')
    return None, None



def _on_frames(start, end, fps=24):
    """A cut time rounded by a caller (2.04 for 2.0416..) would leave one frame of the other scene at the join:
    move both ends to the nearest output frame. The stored values stay as given."""
    a, b = round(start * fps) / fps, round(end * fps) / fps
    return dict(start=a, end=b) if b > a else dict(start=start, end=end)


class _JobTools:
    """The submit, wait and cancel the built-in director's questions use, on the job queue in this process."""
    def __init__(self, jobs, client, stop, closed):
        self.jobs, self.client, self.stop, self.closed = jobs, client, stop, closed

    def submit(self, request):
        return self.jobs.view(self.jobs.submit(request, client=self.client)[0])

    def wait(self, identity, timeout=None):
        deadline = time.monotonic() + max(0., timeout or 0.)
        while True:
            row = self.jobs.get(identity)
            left = deadline - time.monotonic()
            # A paused or cancelled film gives up its question at once, not after the next long wait.
            if row['status'] in DONE or left <= 0 or self.stop() or self.closed.wait(min(.25, left)):
                return self.jobs.view(row)

    def cancel(self, identity):
        return self.jobs.view(self.jobs.cancel(identity))


class DirectorAdapter:
    """Synchronous in-process operations for builtin_director.run.

    Unlike compact HTTP timeouts, the director needs a complete board on every
    get. Both representations share the same wait and durable operations.
    """
    def __init__(self, productions):
        self.productions = productions

    def get(self, identity, *, since=None, wait=0):
        return self.productions.get(identity, since=since, wait=wait, compact=False)

    def __getattr__(self, name):
        if name in ('plan', 'start', 'sheet', 'segments', 'choose', 'reshoot', 'finish', 'cancel', 'pause', 'resume'):
            return getattr(self.productions, name)
        raise AttributeError(name)


class _JobDirectorAdapter(DirectorAdapter):
    """The director's operations when its questions go to the local job queue.

    A question names its pictures instead of carrying them: each contact sheet is kept under the chat images
    by the digest of its bytes, so the same sheet is stored once.
    """
    def sheet(self, identity, shot, *, frames=None):
        from . import attachments
        result = self.productions.sheet(identity, shot, frames=frames)
        def stored(data, suffix):
            name = hashlib.sha256(data).hexdigest() + suffix
            target = attachments.path(self.productions.jobs.port.input_root, name)
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name('.sheet-' + uuid.uuid4().hex + '.tmp')
                try:
                    temporary.write_bytes(data)
                    os.replace(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)
            return dict(file=name)
        takes = [dict(take=t['take'], image=stored(t['image'], '.jpg')) for t in result['takes']]
        previous = stored(result['previous'], '.png') if result['previous'] is not None else None
        return dict(takes=takes, previous=previous)
