"""Production records, boards and user operations."""

import asyncio
from copy import deepcopy
import hashlib
import json
import logging
import math
import os
import time
import uuid
from . import production, schema, errors, operation_receipts
from .jobs import DONE, JobError, iso

from .productions_support import (
    _beats, _domain, _LOGGER_NAME, _quoted, _safe_error, failure, child_limit, MAX_CHILDREN, MAX_WAIT, MAX_WAITERS,
)


class _BoardMixin:

    def load(self):
        try:
            paths = sorted(self.directory.glob('*.json'))
        except OSError:
            logging.getLogger(_LOGGER_NAME).warning('Could not list saved films; starting without them')
            return
        for path in paths:
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
                state = record['state']
                schema.validate(schema.PRODUCTION, state['id'])
                if path.stem != state['id'] or state['version'] != 1 or type(state['revision']) is not int:
                    raise ValueError('Invalid receipt identity')
                if not isinstance(record['children'], dict):
                    raise ValueError('Invalid execution receipts')
                record['receipts'] = operation_receipts.load(record['receipts'])
                json.dumps(record, allow_nan=False)
                request = dict(screenplay=state['screenplay'],
                    takes_per_shot=state['takes_per_shot'], director=state['director'])
                for ref, child in record['children'].items():
                    schema.validate(schema.REF, ref)
                    if child['status'] not in DONE:
                        raise ValueError('Invalid child receipt')
                if not isinstance(record.get('submitting', []), list):
                    raise ValueError('Invalid submission marker')
                # Films finished before projects were made keep only their MP4: an update opens no old film.
                if 'projects' not in record and state['outputs']:
                    record['projects'] = {o['job']: dict(id=None, done=True) for o in state['outputs']}
                if not isinstance(record.get('projects', {}), dict):
                    raise ValueError('Invalid project links')
                production.view(state)
                try:
                    checked = production.plan(request, fields=False, single_seconds=math.inf)  # saved: the limit held when it was accepted
                    if [s['id'] for s in state['shots']] != [s['id'] for s in checked['preview']['shots']]:
                        raise JobError('internal_error', 'Saved shots differ from the current plan')
                    production.advance(deepcopy(state), deepcopy(record['children']), now=state['updated_at'])
                except (production.ProductionError, JobError) as error:
                    # A readable record that cannot advance yet is kept, never renamed away.
                    record['stalled'] = self._stalled(error)
                    logging.getLogger(_LOGGER_NAME).warning('Kept a readable production receipt stalled (%s)',
                                                        record['stalled']['code'])
                self.records[state['id']] = record
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OSError):
                try:
                    path.replace(path.with_name(path.name + '.bad-' + uuid.uuid4().hex))
                except OSError:
                    # A receipt that cannot be moved aside is left in place; the agent still starts.
                    logging.getLogger(_LOGGER_NAME).warning('Skipped an invalid production receipt that could not be renamed')
                else:
                    logging.getLogger(_LOGGER_NAME).warning('Isolated an invalid production receipt; other films remain available')

    def _stalled(self, error):
        code = error.code if isinstance(getattr(error, 'code', None), str) and error.code in errors.ERRORS else 'internal_error'
        return errors.with_reason(dict(code=code, message=errors.ERRORS[code][2], at=iso(self.jobs.clock())))

    def _save(self, record):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (record['state']['id'] + '.json')
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump(record, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        self.records[record['state']['id']] = record
        self.changed.notify_all()
        self._wake(record['state']['id'])

    def _wake(self, identity):
        """Tell asynchronous long-waiters on the event loop that a revision may have changed."""
        with self._waiter_lock:
            slots = list(self._waiters.get(identity, ()))
        for loop, event in slots:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:  # that loop has already closed
                pass

    def _record(self, identity):
        if identity not in self.records:
            raise JobError('not_found', 'The film does not exist')
        return self.records[identity]

    def _receipt(self, scope, payload, ref, client=None):
        if ref is None:
            return None, None
        schema.validate(schema.REF, ref)
        digest = hashlib.sha256(json.dumps(dict(scope=scope, body=payload), sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        for record in self.records.values():
            for old in record['receipts']:
                if old['key'] != ref or old.get('client') != client:
                    continue
                if old['digest'] != digest:
                    raise JobError('idempotency_conflict', 'Key already used')
                return digest, deepcopy(old['result'])
        return digest, None

    def _jobs(self, identity):
        return {row['parent']['ref']: row for row in self.jobs.rows()
                if row.get('parent', {}).get('production') == identity}

    def _children(self, record):
        children = deepcopy(record['children'])
        for ref, row in self._jobs(record['state']['id']).items():
            # Authoritative jobs override tombstones: a success may win a cancel race.
            children[ref] = dict(status=row['status'], result=deepcopy(row.get('result')),
                                 error=_safe_error(row.get('error')))
        return children

    def _count(self, record):
        state = record['state']
        refs = set(record['children']) | set(self._jobs(state['id']))
        unreserved = 0
        for shot in state['shots']:
            for take in shot['takes'] + [t for group in shot['pending'] for t in group]:
                if take['job']:
                    refs.add(take['job'])
                else:
                    unreserved += 1
                refs.update(row['job'] for row in take.get('stopped', []))
        refs.update(row['ref'] for row in state['joins'])
        return len(refs) + unreserved

    def allows(self, parent):
        """May Jobs still run the child that carries this parent? Registered as Jobs.parent_allowed."""
        try:
            identity, ref = parent['production'], parent['ref']
        except (KeyError, TypeError):
            return False
        with self.changed:
            record = self.records.get(identity)
            if record is None or ref in record['children']:
                return False
            state = record['state']
            if state['cancelled'] or state['status'] in ('finished', 'cancelled'):
                return False
            for shot in state['shots']:
                for take in shot['takes']:
                    if take['job'] == ref:
                        return (take['state'] in production.ACTIVE and not take['cancel_requested']
                                and not state.get('paused'))
            # A running join is not suspended by pause; only a current join may start.
            return any(join['ref'] == ref and join['state'] in production.ACTIVE for join in state['joins'])


    def start(self, request, *, by='agent', ref=None, local=True, client=None):
        _domain(production._actor, by)
        request = deepcopy(request)
        request.setdefault('director', by if by in ('agent', 'builtin') else 'agent')
        alias = request.pop('ref', None)
        if ref and alias and ref != alias:
            raise JobError('idempotency_conflict', 'Conflicting keys')
        ref = ref or alias
        single_seconds = self._single_seconds(request)  # May wait, so not under the lock.
        with self.changed:
            digest, replay = self._receipt('start', dict(request=request, by=by), ref, client)
            if replay is not None:
                return replay
            identity = 'd' + uuid.uuid4().hex[:12]
            state = _domain(production.new, identity, request, now=iso(self.jobs.clock()), single_seconds=single_seconds)
            self._screen_files(state['screenplay'])
            # new() only takes director, not the initiating actor. Attribution
            # belongs to this boundary, including the future in-process UI.
            for decision in state['decisions']:
                decision['by'] = by
            for shot in state['shots']:
                for take in shot['takes'] + [t for group in shot['pending'] for t in group]:
                    take['by'] = by
            record = dict(state=state, receipts=[], children={}, tasks={})
            if errors.SESSION.get():
                record['session'] = errors.SESSION.get()
            if self._count(record) > child_limit(record['state']):
                raise JobError('production_limit', 'Too many child jobs')
            cards = self._cards(state['screenplay'])
            if not local:
                self._material(state, local=False)
            self._preflight(None, record)
            self._prepare_estimates(record)
            if self.gate is not None:
                self.gate('start', by=by, estimate_seconds=self._progress(record)['estimate_seconds'],
                          shape=self._shape(state),
                          refs={},  # the film gets its ID only when the approved call repeats
                          beats=_beats(state['screenplay']),
                          question='Start shooting %s (%d shots)?' % (_quoted(state['title']), len(state['shots'])))
            result = self._view(record)
            if ref:
                record['receipts'].append(dict(key=ref, digest=digest, result=result,
                                               **({'client': client} if client else {})))
            if self.jobs.session_open is not None and record.get('session'):
                self.jobs.session_open(record['session'])  # Deleting a conversation checks for films under this same lock.
            self._save(record)
            if cards:
                self.jobs.cast.used(sorted(cards), identity)
            self._run(identity)
            return deepcopy(result)

    @staticmethod
    def _context_next(record, join=False):
        """What a caller should do about a failed child, in the context of this film."""
        state = record['state']
        if state.get('paused'):
            return 'Wait for the user to continue.'
        if state['cancelled'] or state['status'] in ('finished', 'cancelled'):
            return None
        return 'Finish the film again.' if join else 'Reshoot this shot.'

    def _view(self, record):
        value = production.view(record['state'])
        tasks = record.get('tasks', {})
        def contextual(error, join=False):
            error = errors.with_reason(deepcopy(error))
            if error and 'next' in error:
                action = self._context_next(record, join)
                if action:
                    error['next'] = action
                else:
                    del error['next']
            return error
        for shot, internal in zip(value['shots'], record['state']['shots']):
            for take, saved in zip(shot['takes'], internal['takes']):
                take['error'] = contextual(saved.get('error'))
                take['task'] = tasks.get(take['job'])
                take['qa'] = deepcopy(record.get('qa', {}).get(take['job']))
                # A spare take cleared SPARE_DAYS after the film was finished: its video is gone (_clear_spares).
                take['cleared'] = take['job'] in (record.get('spares_cleared') or {})
        if value['join'] is not None:
            ref = record['state']['current_join']
            join = next(j for j in record['state']['joins'] if j['ref'] == ref)
            value['join'].update(ref=ref, task=tasks.get(ref), error=contextual(join['error'], True))
        projects = record.get('projects') or {}
        for output in value['outputs']:
            output['project_id'] = (projects.get(output['job']) or {}).get('id')
            # The copy finished with the brand's end card (None without one), and the film's report: where the page
            # is, and in one line which shots are worth another look or what was not checked.
            output['finished'] = ((record.get('branded') or {}).get(output['job']) or {}).get('video')
            # True while the end card is being added (a minute or more for a long film): finished is null until then.
            output['finishing'] = (record['state'].get('id'), output['job']) in self._branding
            # The larger master copy (1080p unless the screenplay says otherwise), and True while it is being made.
            output['master'] = ((record.get('mastered') or {}).get(output['job']) or {}).get('video')
            output['mastering'] = (record['state'].get('id'), output['job']) in self._mastering
            report = (record.get('reports') or {}).get(output['job']) or {}
            output['report'] = dict(path=report.get('path'), state=report.get('state'), summary=report.get('summary'))
        value['stalled'] = errors.with_reason(deepcopy(record.get('stalled')))
        value['progress'] = self._progress(record)
        value['over_budget'] = self._elapsed_budget(value['progress'])
        error, _ = failure(value)
        value['error_zh'], value['error_en'] = (errors.failure_reason(error), errors.failure_reason_en(error)) if error else (None, None)
        return value

    def get(self, identity, *, since=None, wait=0, compact=True):
        schema.validate(schema.drama_schema('get'), dict(wait=wait, **({'since': since} if since is not None else {})))
        deadline = time.monotonic() + min(wait, MAX_WAIT)
        with self.changed:
            while self._record(identity)['state']['revision'] == since:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.changed.wait(remaining)
            return self._reply(identity, since, compact)

    def size(self, identity):
        """The width and height of a film: its first shot's canvas, or None for each when that cannot be told."""
        with self.changed:
            shape = self._shape(self._record(identity)['state'])
        return shape.get('width'), shape.get('height')

    def _reply(self, identity, since, compact):
        record = self._record(identity)
        changed = record['state']['revision'] != since
        if not changed and compact:
            progress = self._progress(record)
            value = dict(id=identity, revision=since, changed=False, status=record['state']['status'],
                        paused=deepcopy(record['state'].get('paused')), fraction=progress['fraction'],
                        elapsed_seconds=progress['elapsed_seconds'])
            state = record['state']
            join = next((j for j in state['joins'] if j['ref'] == state['current_join']), None)
            error, _ = failure(dict(stalled=record.get('stalled'), join=join, shots=state['shots']))
            if error:
                value.update(errors.reasons(error))
            return value
        return dict(self._view(record), changed=changed)

    async def get_async(self, identity, *, since=None, wait=0, compact=True):
        """Long wait on the event loop: no thread is held, and callers over the cap get the current state."""
        schema.validate(schema.drama_schema('get'), dict(wait=wait, **({'since': since} if since is not None else {})))
        def read():
            return asyncio.to_thread(self.get, identity, since=since, wait=0, compact=compact)
        wait = min(wait, MAX_WAIT)
        if since is None or wait <= 0:
            return await read()
        loop = asyncio.get_running_loop()
        slot = (loop, asyncio.Event())
        with self._waiter_lock:
            if sum(len(row) for row in self._waiters.values()) >= MAX_WAITERS:
                slot = None
            else:
                self._waiters.setdefault(identity, set()).add(slot)
        if slot is None:
            return await read()
        try:
            deadline = loop.time() + wait
            while True:
                slot[1].clear()  # A save after this read sets it again.
                result = await read()
                left = deadline - loop.time()
                if result['changed'] or left <= 0:
                    return result
                try:
                    await asyncio.wait_for(slot[1].wait(), left)
                except asyncio.TimeoutError:
                    pass
        finally:
            with self._waiter_lock:
                self._waiters.get(identity, set()).discard(slot)
                if not self._waiters.get(identity, True):
                    del self._waiters[identity]

    def delete(self, identity, *, by='user', ref=None, client=None):
        """Remove a finished or cancelled film: its record (script, shots, prompts) and the finished jobs of its takes,
        cut down to the whitelist. Only the user may; a film still being made is refused. The works stay in the library."""
        if by != 'user':
            raise JobError('not_allowed', 'Only the user may delete a film')
        with self.changed:
            record = self._record(identity)
            if record['state']['status'] not in ('finished', 'cancelled'):
                raise JobError('conflict', 'This film is still being made')
            children = [key for key, row in self.jobs.jobs.items()
                        if (row.get('parent') or {}).get('production') == identity]
            if any(self.jobs.jobs[key]['status'] not in DONE for key in children):
                raise JobError('conflict', 'This film still has work running')
            path = self.directory / (identity + '.json')
            path.unlink(missing_ok=True)
            self.records.pop(identity, None)
            self.jobs.forget_rows(children)
            self.changed.notify_all()
            return dict(id=identity, deleted=True)

    def delete_session(self, sid):
        """After a conversation is deleted: its finished films go too. Returns their ids."""
        with self.changed:
            gone = [identity for identity, record in self.records.items()
                    if record.get('session') == sid and record['state']['status'] in ('finished', 'cancelled')]
            for identity in gone:
                try:
                    self.delete(identity)
                except JobError:
                    pass
        return gone

    def list(self, *, status='all', limit=50):
        with self.changed:
            rows = sorted(self.records.values(), key=lambda r: (r['state']['updated_at'], r['state']['id']), reverse=True)
            if status == 'active':
                rows = [r for r in rows if r['state']['status'] not in ('finished', 'cancelled')]
            result = []
            for record in rows[:limit]:
                view = self._view(record)
                shot = next((s for s in view['shots'] if s['chosen'] is None), view['shots'][-1])
                result.append(dict(id=view['id'], title=view['title'], status=view['status'], revision=view['revision'],
                    shot=shot['index'], shots=len(view['shots']), next=view['todo'][0] if view['todo'] else None,
                    paused=view['paused'], stalled=view['stalled'], session=record.get('session'), error_zh=view['error_zh'], error_en=view['error_en']))
            return result

    def _mutate(self, action, identity, *, by, ref=None, client=None, limit=None, **values):
        with self.changed:
            record = self._record(identity)
            if action in ('choose', 'reshoot', 'finish'):
                _domain(production._editable, record['state'], by)
            if action in ('pause', 'resume') and by != 'user':
                _domain(production._pause_guard, record['state'], by)
            digest, replay = self._receipt(identity + ':' + action, dict(by=by, **values), ref, client)
            if replay is not None:
                return replay
            draft = deepcopy(record)
            state = draft['state']
            _domain(getattr(production, action), state, by=by, now=iso(self.jobs.clock()), **values, **(limit or {}))
            # The next advance is part of this operation: if it cannot run, nothing changes.
            self._preflight(record, draft)
            self._prepare_estimates(draft)
            result = self._view(draft)
            if action == 'reshoot':
                previous = {t['job'] for _, t in self._takes(record['state'])}
                estimates = [draft['estimates'].get(t['job'], {}).get('seconds')
                             for s, t in self._takes(state) if s['id'] == values['shot'] and t['job'] not in previous]
                known = bool(estimates) and all(e is not None for e in estimates)
                if known and sum(estimates) >= 600:
                    result['over_budget'] = dict(reason='reshoot', shot=values['shot'], estimate_seconds=sum(estimates))
                if self.gate is not None:
                    shot = next(s for s in state['shots'] if s['id'] == values['shot'])
                    self.gate('reshoot', by=by, estimate_seconds=sum(estimates) if known else None,
                              refs=dict(drama=identity, shot=shot['id']), shape=self._shape(state, shot['id']),
                              question='Reshoot shot %d of %s?' % (shot['index'], _quoted(state['title'])))
            if ref:
                draft['receipts'].append(dict(key=ref, digest=digest, result=result,
                                              **({'client': client} if client else {})))
            self._save(draft)
            self._run(identity)
            return deepcopy(result)

    def choose(self, identity, shot, take, *, by='agent', ref=None, **kwargs):
        return self._mutate('choose', identity, shot=shot, take=take, by=by, ref=ref, **kwargs)

    def reshoot(self, identity, shot, *, by='agent', ref=None, **kwargs):
        seconds = self._reshoot_seconds(identity, shot, kwargs.get('changes'))
        return self._mutate('reshoot', identity, shot=shot, by=by, ref=ref, limit=dict(single_seconds=seconds), **kwargs)

    def finish(self, identity, *, by='agent', ref=None, **kwargs):
        return self._mutate('finish', identity, by=by, ref=ref, **kwargs)

    def cancel(self, identity, *, by='agent', ref=None, client=None):
        return self._mutate('cancel', identity, by=by, ref=ref, client=client)

    def pause(self, identity, *, by, ref=None, client=None):
        return self._mutate('pause', identity, by=by, ref=ref, client=client)

    def resume(self, identity, *, by, ref=None, client=None):
        return self._mutate('resume', identity, by=by, ref=ref, client=client)

    def pause_session(self, session):
        paused = []
        with self.changed:
            for identity, record in list(self.records.items()):
                state = record['state']
                if (record.get('session') == session and not state.get('paused') and not state['cancelled']
                        and state['status'] not in ('finished', 'cancelled')):
                    try:
                        self.pause(identity, by='user')
                        paused.append(identity)
                    except JobError:
                        pass
        return paused
