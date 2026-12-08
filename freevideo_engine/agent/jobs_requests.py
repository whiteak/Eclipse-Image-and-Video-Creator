"""Job submission, cancellation, continuation and replay."""

import hashlib
from copy import deepcopy
import json
import logging
import os
import secrets
from . import spec as specs
from . import schema, errors

from .jobs_support import (
    _LOGGER_NAME, _Warmed, ACTIVE, CAST_AGAIN, chain_error, continuation_problems,
    continuation_unavailable, cut_problems, DONE, JobError, ManagedByProduction, middle_problems,
    original_audio_problems, part_prompt_problems, parts_problems, replace, single_block,
    user_stop_notice,
)


class _RequestsMixin:

    def idempotency(self, scope, value, key=None, client=None):
        alias = value.get('ref')
        if key is not None:
            schema.validate(schema.REF, key)
        if alias is not None:
            schema.validate(schema.REF, alias)
        if key is not None and alias is not None and key != alias:
            raise specs.SpecError(schema.diagnostic('/ref', 'equal to Idempotency-Key when both are supplied', alias))
        key = key or alias
        payload = {k: v for k, v in value.items() if k != 'ref'}
        digest = hashlib.sha256(json.dumps(dict(scope=scope, body=payload), sort_keys=True,
                                            separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        if key is None:
            return None, None
        # Keys belong to the client that sent them: separate Agents (or conversations with their own client
        # name) pick the same natural refs, and one must not be refused for another's earlier request.
        for row in self.jobs.values():
            for receipt in row.get('receipts', []):
                if receipt['key'] == key and receipt.get('client') == client:
                    if receipt['digest'] != digest:
                        raise JobError('idempotency_conflict', 'Key already used')
                    return receipt, [self.jobs[i] for i in receipt['jobs'] if i in self.jobs]
        return dict(key=key, digest=digest, scope=scope, **({'client': client} if client else {})), None

    def submit(self, value, *, client=None, takes=1, parent=None, editor=None):
        payload = dict(value, **({'takes': takes} if takes != 1 else {}))
        return self.submit_request(payload, client=client, parent=parent, editor=editor)[0]

    def warm_capabilities(self, inputs):
        """Before Jobs.lock: each row waits here (length.WAIT_SECONDS at most) for a size asked for the first time."""
        from .routes import substitute
        names = {}
        for raw in inputs:
            item = substitute({k: v for k, v in raw.items() if k not in ('ref', 'takes')}, names)
            if isinstance(raw.get('ref'), str):
                names[raw['ref']] = specs.new_id()  # Stands in for the id this row gets under the lock.
            try:
                specs.normalize(item, port=self.port)
            except Exception:
                pass  # The locked pass reports it, in batch order.

    def submit_request(self, value, *, client=None, key=None, parent=None, editor=None):
        batch = isinstance(value, dict) and 'jobs' in value
        schema.validate(schema.batch_schema(local=True) if batch else schema.job_schema(local=True), value)
        schema.preflight_submission(value)
        if key is not None or value.get('ref') is not None:
            with self.lock:
                _, replay = self.idempotency('submit', value, key, client)
                if replay is not None:
                    return replay, True
        inputs = value['jobs'] if batch else [value]
        self.warm_capabilities(inputs)
        with self.lock:
            # Another submit may have committed the same key while its tables warmed.
            receipt, replay = self.idempotency('submit', value, key, client)
            if replay is not None:
                return replay, True
            names, rows, problems = {}, [], []
            for i, raw in enumerate(inputs):
                prefix = '/jobs/%d' % i if batch else ''
                ref = raw.get('ref') if batch else None
                if ref in names:
                    problems.append(schema.diagnostic(prefix + '/ref', 'a unique batch name', ref))
                item = {k: v for k, v in raw.items() if k not in ('ref', 'takes')}
                # Batch refs refer only to preceding rows; self/forward/cyclic
                # references are rejected before any receipt is written.
                from .routes import substitute
                item = substitute(item, names)
                try:
                    normalized = specs.normalize(item, port=_Warmed(self.port))
                    self.resolve_image_cast(normalized)
                except specs.SpecError as error:
                    problems.extend(schema.prefix_diagnostic(e, prefix) for e in error.errors)
                    continue
                known = set(self.jobs) | {r['id'] for r in rows}
                for dependency in normalized['depends_on']:
                    if dependency not in known:
                        problems.append(schema.diagnostic(prefix + '/after', 'existing jobs or earlier batch refs', dependency))
                problems.extend(original_audio_problems(normalized, self.port.input_root, prefix, editor=editor))
                problems.extend(continuation_problems(normalized, prefix, editor=editor))
                problems.extend(parts_problems(normalized, self.port.chain_runner(), prefix, editor=editor,
                                               work=self.continued_work(normalized),
                                               planned=self.planned_parts(normalized, rows)))
                problems.extend(cut_problems(normalized, normalized.get('seconds'), prefix, editor=editor))
                problems.extend(middle_problems(normalized, prefix))
                problems.extend(part_prompt_problems(normalized, prefix))
                try:
                    self.port.check(normalized)
                except specs.SpecError as error:
                    problems.extend(schema.prefix_diagnostic(e, prefix) for e in error.errors)
                takes = raw.get('takes', 1)
                for take in range(takes):
                    spec = deepcopy(normalized)
                    if take:
                        spec['seed'] = (secrets.randbelow(specs.MAX_SEED + 1) if spec['seed_random'] else
                                        (spec['seed'] + take) % (specs.MAX_SEED + 1))
                    stamp = self.clock()
                    row = dict(id=specs.new_id(), kind=spec['kind'], status='waiting', spec=spec, client=client,
                               take=take + 1 if takes > 1 else None, created_at=stamp, updated_at=stamp,
                               started_at=None, finished_at=None, depends_on=spec['depends_on'],
                               request_id=errors.request_id())
                    rows.append(row)
                    if errors.SESSION.get():
                        row['session'] = errors.SESSION.get()
                    if parent is not None:
                        row['parent'] = deepcopy(parent)
                    if editor is not None:
                        # A project generation (projects.Projects.generate): its own blocks, filled into the project.
                        row['editor'] = deepcopy(editor)
                    if ref and take == 0:
                        names[ref] = row['id']
            if len(rows) > 64:
                problems.append(schema.diagnostic('/jobs', 'at most 64 jobs after expanding takes', len(rows)))
            if problems:
                raise specs.SpecError(problems)
            chains = [r for r in rows if r['kind'] == 'generate' and not r['spec'].get('refine_from')]
            if chains:
                self.require_runner()
                for row in chains:
                    if row.get('editor'):
                        if any(block['after'] for block in row['editor']['blocks']) and not self.continuation_ready():
                            raise continuation_unavailable()
                        continue
                    self.require_continuation(row['spec'])
                    if row['spec'].get('continue_from') and not self.continuation_ready():
                        raise continuation_unavailable()
            if receipt:
                receipt['jobs'] = [r['id'] for r in rows]
                rows[0]['receipts'] = [receipt]
            if self.session_open is not None and rows and rows[0].get('session'):
                self.session_open(rows[0]['session'])  # Deleting a conversation checks for work under this same lock.
            self.save_batch(rows)
            self.jobs.update({r['id']: r for r in rows})
            return rows, False

    def get(self, identity):
        row = self.jobs.get(identity) if isinstance(identity, str) else None
        if row is None:
            raise KeyError(identity)
        if row.get('chain_id') and row['status'] in ACTIVE:
            with self.lock:
                self.poll_chain(row)
        return row

    def rows(self):
        """Every job, as a copy of the list: readers run on worker threads while another may add a batch."""
        return list(self.jobs.values())

    def list(self, *, status=None, project=None, kind=None, limit=50):
        rows = sorted(self.rows(), key=lambda r: r['created_at'], reverse=True)
        rows = [r for r in rows if (not status or r['status'] in status) and (not kind or r['kind'] == kind)
                and (not project or r['spec'].get('project') == project)]
        return rows[:limit]

    def cancel(self, identity, *, by=None):
        row = self.get(identity)
        with self.lock:
            if row['status'] in DONE:
                return row
            if by == 'user':
                # Save before contacting an executor, including jobs still being dispatched.
                self.touch(row, cancelled_by='user')
            if row['kind'] == 'generate' and not row['spec'].get('refine_from'):
                row['_cancel'] = True
                row['cancel_requested'] = True
                if row['status'] == 'waiting' or not row.get('chain_id'):
                    row['resume_pending'] = False
                    row['cancelled_in_jobs'] = True
                    self.finish(row, 'cancelled', error=chain_error('cancelled',
                        'Generation was cancelled before it started.',
                        'POST /freevideo/agent/v1/jobs/%s/resume to continue.' % row['id']).view())
                else:
                    row['resume_pending'] = False
                    self.touch(row, status='cancelling')
                    try:
                        self.chain(row['chain_id'])
                        self.require_runner().cancel(row['chain_id'])
                    except (KeyError, JobError):
                        self.missing_chain(row)
                        return row
                    self.poll_chain(row)
                return row
            if row['status'] == 'waiting' or row.get('_dispatching'):
                row['_cancel'] = True
                if row['status'] == 'waiting' and not row.get('_dispatching'):
                    self.finish(row, 'cancelled', error=dict(code='cancelled', message='Cancelled before it started'))
                return row
            row['_cancel'] = True
        if row['kind'] == 'generate' and row.get('comfy'):
            state = self.port.cancel(row['comfy']['prompt_id'], row['comfy']['node'])
            if state == 'cancelled':
                self.finish(row, 'cancelled', error=dict(code='cancelled', message='Removed from the queue'))
        elif row['kind'] == 'image' and row.get('_image'):
            self.port.image_cancel(row['_image'])
        elif row['kind'] in ('vlm', 'enhance') and row.get('_vlm'):
            self.port.vlm_cancel(row['_vlm'])
        return row

    def continuation_ready(self):
        """Whether this backend can make a video longer than one block."""
        runner = self.port.chain_runner()
        if runner is None:
            return False
        if getattr(runner.host, 'fake', False):
            return True
        from ..comfy_chain import continuation_available
        return continuation_available() and os.environ.get('FREEVIDEO_CHAIN_INDEPENDENT') != '1'

    def require_continuation(self, spec):
        if not single_block(spec) and not self.continuation_ready():
            raise continuation_unavailable()

    def require_runner(self):
        runner = self.port.chain_runner()
        if runner is None:
            raise chain_error('chain_unavailable', 'The continuous generation backend is unavailable.',
                              'Start Eclipse with the continuous generation backend enabled, then retry.',
                              retryable=True)
        return runner

    def chain(self, identity):
        runner = self.require_runner()
        try:
            return runner.get(identity)
        except KeyError:
            return runner.load(identity)

    def missing_chain(self, row):
        row['resume_pending'] = False
        self.finish(row, 'interrupted', error=chain_error('chain_missing',
            'The chain receipt for this job is unavailable.',
            'Restore its chain receipt, then POST /freevideo/agent/v1/jobs/%s/resume.' % row['id'],
            retryable=True).view())

    def log_poll_failure(self, row, error):
        # Exception text/tracebacks can contain prompts and absolute paths.
        logging.getLogger(_LOGGER_NAME).warning('Agent job %s could not be polled (%s)', row['id'], type(error).__name__)

    def invalid_output(self, row):
        return chain_error('invalid_output', 'The chain finished but its saved output is invalid or unavailable.',
            'Restore the saved output, then POST /freevideo/agent/v1/jobs/%s/resume.' % row['id'], retryable=True).view()

    def poll_failure(self, row, error):
        self.log_poll_failure(row, error)
        if not row.get('chain_id'):
            # Not a chain fault. One backend hiccup must not end the job; a lasting one must not hold the queue.
            count, last = row.get('_poll_failures', (0, None))
            count = count + 1 if last == self.ticks - 1 else 1
            row['_poll_failures'] = count, self.ticks
            if count >= 5 and row['status'] in ACTIVE:
                self.finish(row, 'failed', error=chain_error('internal_error',
                    'This job stopped after repeated internal errors.',
                    'POST /freevideo/agent/v1/jobs to submit it again.', retryable=True).view())
            return
        try:
            chain = self.chain(row['chain_id'])
            terminal = chain['state'] not in ('queued', 'running', 'cancelling') and chain['output_state'] != 'joining'
        except Exception:
            # A broken view can still have a valid terminal state in the runner.
            try:
                runner = self.require_runner()
                with runner.lock:
                    record = runner.records.get(row.get('chain_id'))
                    terminal = record is not None and record.get('state') not in ('queued', 'running', 'cancelling') \
                        and record.get('output_state') != 'joining'
            except Exception:
                record, terminal = None, False
            if record is None and row['status'] in ACTIVE:
                self.missing_chain(row)
                return
        if terminal:
            row['resume_pending'] = False
            try:
                self.finish(row, 'failed', error=self.invalid_output(row))
            except OSError as failure:
                self.log_poll_failure(row, failure)

    def runner_busy(self):
        runner = self.port.chain_runner()
        if runner is None:
            return False
        with runner.lock:
            return any(r['state'] in ('queued', 'running', 'cancelling') or r['output_state'] == 'joining'
                       for r in runner.records.values())

    def scheduler(self):
        get = getattr(self.port, 'scheduler', None)
        return get() if callable(get) else None

    def prompt_progress(self, node, prompt_id):
        if self.scheduler() is not None:
            return self.port.progress(node, prompt_id=prompt_id)
        return self.port.progress(node)

    def resume(self, identity, *, key=None, value=None, replay_result=False, client=None):
        value = value or {}
        schema.validate(schema.contracts()['POST', '/jobs/{id}/resume']['body'], value)
        with self.lock:
            # Checked before any receipt replay: a film's child is never resumed on its own.
            owner = ((self.jobs.get(identity) or {}).get('parent') or {}).get('production')
            if owner:
                raise ManagedByProduction(owner)
            card = ((self.jobs.get(identity) or {}).get('parent') or {}).get('cast')
            if card:
                raise chain_error('not_resumable', 'Reference pictures are not resumed on their own.', CAST_AGAIN % card)
            receipt, replay = self.idempotency('resume:' + identity, value, key, client)
            if replay is not None:
                return (replay[0], True) if replay_result else replay[0]
            try:
                row = self.jobs[identity]
            except KeyError:
                raise chain_error('not_found', 'No job has this ID.',
                                  'GET /freevideo/agent/v1/jobs to find an existing job ID.') from None
            if (row['kind'] != 'generate' or row['spec'].get('refine_from')
                    or row['status'] not in ('failed', 'interrupted', 'cancelled')):
                raise chain_error('not_resumable', 'Only failed, interrupted or cancelled generation jobs can resume.',
                    'GET /freevideo/agent/v1/jobs/%s; wait for active jobs, or POST /jobs for a new generation.' % identity,
                    details=[dict(field='/status', allowed=['failed', 'interrupted', 'cancelled'], got=row['status'])])
            runner = self.require_runner()
            if row.get('chain_id'):
                try:
                    chain = self.chain(row['chain_id'])
                except KeyError:
                    raise chain_error('chain_missing', 'The saved chain receipt is unavailable.',
                                      'Restore the chain receipt and retry resume, or submit a new job.') from None
                for block in chain['blocks']:
                    if block['state'] == 'done':
                        try:
                            self.saved_video(block['output'])
                        except (JobError, OSError, ValueError, TypeError):
                            raise chain_error('source_missing', 'A completed block is no longer in the library.',
                                              'Restore the completed block before resuming, or submit a new job.') from None
                if (chain['state'] == 'done' and chain['output_state'] == 'done'
                        and (row.get('error') or {}).get('code') == 'invalid_output'):
                    # Retry validation of repaired artifacts without replaying completed work.
                    candidate = deepcopy(row)
                    self.poll_chain(candidate)
                    if receipt:
                        candidate.setdefault('receipts', []).append(dict(receipt, jobs=[identity]))
                    self.save(candidate)
                    replace(row, candidate)
                    return (row, False) if replay_result else row
            original = row
            row = deepcopy(row)
            if receipt:
                row.setdefault('receipts', []).append(dict(receipt, jobs=[identity]))
            row.pop('error', None)
            row.pop('_cancel', None)
            row.pop('cancelled_by', None)
            self.touch(row, status='waiting', resume_pending=bool(row.get('chain_id')), cancel_requested=False,
                       cancelled_in_jobs=False,
                       chain_submission='linked' if row.get('chain_id') else None,
                       finished_at=None, attempt=row.get('attempt', 1) + 1)
            replace(original, row)
            return (original, False) if replay_result else original

    def again(self, row):
        """How a conversation card offers a finished job again, or None for one that runs or succeeded.

        'continue' resumes a video and keeps its finished parts, 'retry' runs the same request from its start,
        and 'resend' leaves it to the agent: the page says the user's words again. A video the user stopped only
        goes on from its finished parts: nothing starts it over."""
        if row['status'] not in ('failed', 'interrupted', 'cancelled'):
            return None
        stopped = row['kind'] in ('generate', 'assemble') and bool(user_stop_notice(row))
        parent = row.get('parent') or {}
        if parent.get('production') or parent.get('cast'):
            return None if stopped else 'resend'
        if row['kind'] == 'image':
            return 'retry'
        if row['kind'] != 'generate' or row['spec'].get('refine_from'):
            return None if stopped else 'resend'
        try:
            blocks = self.chain(row['chain_id'])['blocks'] if row.get('chain_id') else ()
        except (KeyError, JobError, OSError, ValueError):
            blocks = ()
        if any(block.get('state') == 'done' for block in blocks):
            return 'continue'
        return None if stopped else 'retry'

    def run_again(self, identity):
        """The user's Retry on a conversation card: the same job again, in the same card."""
        row = self.get(identity)
        way = self.again(row)
        if way in ('continue', 'retry') and row['kind'] == 'generate':
            return self.resume(identity)
        if way != 'retry':
            raise chain_error('not_resumable', 'Only failed, interrupted or cancelled videos and pictures run again.',
                              'Say it to the agent again.')
        with self.lock:
            if row['status'] not in ('failed', 'interrupted', 'cancelled'):
                raise chain_error('not_resumable', 'This picture is already running.', 'Wait for it to finish.')
            # A picture has nothing finished to keep: its request, seed included, starts over.
            dropped = ('error', 'result', '_cancel', 'cancelled_by', '_image', '_phase', 'waiting_for')
            candidate = deepcopy({k: v for k, v in row.items() if k not in dropped})
            candidate.update(status='waiting', started_at=None, finished_at=None, updated_at=self.clock(),
                             attempt=row.get('attempt', 1) + 1)
            self.save(candidate)
            replace(row, candidate)
            return row
