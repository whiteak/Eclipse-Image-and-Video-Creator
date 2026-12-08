"""Job receipts, storage and deletion."""

from copy import deepcopy
import json
import logging
import math
import os
import re
import uuid
from . import spec as specs
from . import errors

from .jobs_support import (
    _LOGGER_NAME, ACTIVE, CAST_AGAIN, chain_error, DONE, forget_record, GPU_KINDS, ManagedByProduction,
    RECORD_RETENTION, USER_STOP_NEXT,
)


class _RecordsMixin:

    # Records -------------------------------------------------------------------------------------------
    def load(self):
        self.unreadable = 0
        if not self.directory.is_dir():
            return
        # One atomic batch receipt is the commit point. Later per-job records
        # override its initial rows. A crash never exposes a partial submission.
        initial = {}
        unreadable_ids, unreadable_batches = set(), set()

        def readable(row):
            return (isinstance(row, dict) and specs.JOB_ID.fullmatch(str(row.get('id')))
                    and row.get('kind') in ('generate', 'assemble', 'export', 'listen', 'voice_lines', 'image_edit') + GPU_KINDS
                    and row.get('status') in ACTIVE + DONE and isinstance(row.get('spec'), dict)
                    and type(row.get('created_at')) in (int, float) and math.isfinite(row['created_at'])
                    and (self._receipts is None or (type(row.get('_receipt_revision', 0)) is int
                         and row.get('_receipt_revision', 0) >= 0)))

        for path in sorted(self.directory.glob('b*.json')):
            if not re.fullmatch(r'b[0-9a-f]{32}', path.stem):
                continue
            try:
                batch = json.loads(path.read_text(encoding='utf-8'))
                if not isinstance(batch, dict) or not isinstance(batch.get('jobs'), list):
                    raise ValueError
            except FileNotFoundError:
                continue
            except (OSError, ValueError, KeyError, TypeError):
                unreadable_batches.add(path)
                logging.getLogger(_LOGGER_NAME).warning('Skipped an unreadable batch file')
                continue
            bad = False
            for row in batch['jobs']:
                if readable(row):
                    initial[row['id']] = row
                else:
                    bad = True
                    identity = row.get('id') if isinstance(row, dict) else None
                    if isinstance(identity, str) and specs.JOB_ID.fullmatch(identity):
                        unreadable_ids.add(identity)
                    else:
                        # No task id can be recovered: count this receipt once.
                        unreadable_batches.add(path)
            if bad:
                logging.getLogger(_LOGGER_NAME).warning('Skipped an unreadable batch file')
        records = list(initial.values())
        for path in sorted(self.directory.glob('j*.json')):
            if not specs.JOB_ID.fullmatch(path.stem):
                continue
            try:
                row = json.loads(path.read_text(encoding='utf-8'))
                if not readable(row) or row['id'] != path.stem:
                    raise ValueError
                records.append(row)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                unreadable_ids.add(path.stem)
                logging.getLogger(_LOGGER_NAME).warning('Skipped an unreadable job file')
        if self._receipts is not None:
            for path in sorted(self.directory.glob('j*.pending')):
                try:
                    row = json.loads(path.read_text(encoding='utf-8'))
                    if readable(row) and path.name.startswith(str(row.get('id')) + '.'):
                        records.append(row)
                except (OSError, ValueError):
                    continue  # An interrupted staging write is not a receipt.
            latest = {}
            for row in records:
                if not isinstance(row, dict) or not specs.JOB_ID.fullmatch(str(row.get('id'))):
                    continue
                revision = row.get('_receipt_revision', 0)
                if type(revision) is not int or revision < 0:
                    continue
                self._receipts.revision = max(self._receipts.revision, revision)
                previous = latest.get(row['id'])
                if previous is None or revision >= previous.get('_receipt_revision', 0):
                    latest[row['id']] = row
            records = list(latest.values())
        for row in records:
            if readable(row):
                if row.get('status') == 'running' and row['kind'] in ('assemble', 'export', 'listen', 'voice_lines', 'image_edit') + GPU_KINDS:
                    # This process restarted while the work ran in it; nothing continues it.
                    self.finish(row, 'failed', error=dict(code='interrupted',
                                message='ComfyUI restarted while this job ran; submit it again'), save=False)
                row['_restored'] = True
                if row['kind'] == 'generate' and row['status'] in ACTIVE:
                    # Waiting, queued or running when the process restarted: this process runs it
                    # under the one-pass rule, however it is started again. A finished job is left.
                    note = self.legacy_one_pass_note(row['spec'])
                    if note:
                        row['spec']['sampling_note'] = note
                if row['kind'] == 'generate' and not row['spec'].get('refine_from'):
                    # Before device-aware Agent planning, every accepted job used the unknown limit.
                    row['spec'].setdefault('single_max_frames', None)
                self.jobs[row['id']] = row
        self.unreadable = len(unreadable_batches) + len(unreadable_ids - self.jobs.keys())
        self.purge_records()
        for row in self.jobs.values():
            if (row['kind'] != 'generate' or row['spec'].get('refine_from')
                    or row['status'] in DONE and not row.get('resume_pending')
                    or row.get('cancelled_in_jobs')):
                continue
            try:
                if row.get('chain_id') or row.get('chain_submission'):
                    runner = self.port.chain_runner()
                    if runner is not None and not row.get('chain_id'):
                        with runner.lock:
                            record = next((r for r in runner.records.values()
                                           if r.get('client_id') == 'agent:' + row['id']), None)
                            if record is not None:
                                row['chain_id'] = record['id']
                    if row.get('chain_id'):
                        self.poll_chain(row)
                        continue
                    self.finish(row, 'interrupted', error=chain_error('interrupted',
                        'Generation stopped before its chain receipt could be recovered.',
                        'POST /freevideo/agent/v1/jobs/%s/resume to continue this job.' % row['id'],
                        retryable=True).view(), save=False)
                elif row['status'] in ('queued', 'running', 'cancelling'):
                    self.finish(row, 'interrupted', error=chain_error('interrupted',
                        'This generation has no durable chain receipt.',
                        'POST /freevideo/agent/v1/jobs/%s/resume to create its chain.' % row['id'],
                        retryable=True).view(), save=False)
            except Exception as error:
                self.poll_failure(row, error)
        for row in self.jobs.values():
            if row.get('_restored'):
                row.pop('_restored')
                try:
                    self.save(row)
                except OSError as error:
                    self.log_poll_failure(row, error)

    def save(self, row):
        if self._receipts is not None:
            with self.lock:
                self._receipts.save(row)
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / (row['id'] + '.json')
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex[:8] + '.tmp')
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump({k: v for k, v in row.items() if not k.startswith('_')}, stream, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)

    def retry_pending(self):
        if self._receipts is not None:
            self._receipts.retry()

    def close(self):
        self.productions.close()
        if self._receipts is not None:
            self._receipts.close()

    def touch(self, row, **changes):
        with self.lock:
            row.update(changes, updated_at=self.clock())
            self.save(row)

    def finish(self, row, status, *, result=None, error=None, save=True):
        if error is not None:
            error = errors.capture_other_usage(error)
            code = error.get('code', 'internal_error')
            report_id = error.get('report_id')
            if code == 'invalid_json' and row['kind'] in ('vlm', 'enhance'):
                code = 'vlm_invalid_json'
            failure_reasons = errors.reasons(dict(error, code=code))
            if code != error.get('code') or not error.get('request_id') or row['kind'] == 'image':
                error = errors.build(code, details=error.get('details'),
                    request=row.get('request_id'), action_required=code != 'cancelled',
                    kind=row['kind'], stage='terminal', resumable=not row['spec'].get('refine_from'),
                    report_id=error.get('report_id'), memory=error.get('memory'), image_stage=error.get('stage'),
                    other_usage=error.get('other_usage'))
                if row['kind'] == 'image':
                    failure_reasons = {k: error[k] for k in errors.REASON_KEYS if k in error}
        if error is not None:
            error = {k: v for k, v in error.items() if k not in errors.REASON_KEYS}
            error = dict(error, request_id=row.get('request_id') or error['request_id'], **failure_reasons)
            if row['kind'] != 'image' and isinstance(report_id, str) and re.fullmatch(r'[a-f0-9]{32}', report_id):
                error['report_id'] = report_id
            if error.get('next'):
                error['next'] = errors.recovery(error['code'], kind=row['kind'], stage='terminal',
                    resumable=not row['spec'].get('refine_from')).replace('{id}', row['id'])
                owner = (row.get('parent') or {}).get('production')
                if owner and '/resume' in error['next']:
                    error['next'] = ManagedByProduction(owner).view()['next']
                card = (row.get('parent') or {}).get('cast')
                if card and '/resume' in error['next']:
                    error['next'] = CAST_AGAIN % card
            if row.get('cancelled_by') == 'user' and status == 'cancelled':
                error['next'] = USER_STOP_NEXT
        if row['status'] == status and row.get('error') == error and row.get('finished_at') is not None:
            if result is not None and row.get('result') != result:
                row['result'] = result
                if save:
                    self.save(row)
            elif save:
                self.retry_pending()
            return
        if row['kind'] == 'generate' and row.get('spec', {}).get('release_gpu_after') is True:
            # The agent runs another model on this card next, so the card is free before the job reads as done.
            from ..resident_process import OWNER
            try:
                OWNER.release_idle('agent_requested')
            except Exception:
                pass
        row.update(status=status, finished_at=self.clock(), updated_at=self.clock())
        if result is not None:
            row['result'] = result
        if error is not None:
            row['error'] = error
        else:
            row.pop('error', None)
        if save:
            self.save(row)

    # Privacy: a conversation's finished jobs go with it, and the prompt and pictures of a job whose work was deleted
    # for good go with the work. Running and waiting jobs are never touched.
    PROMPT_FIELDS = ('prompt', 'negative_prompt', 'scene', 'text', 'lines', 'description')
    MEDIA_FIELDS = ('media', 'images', 'people', 'scene_image', 'image', 'source', 'edit', 'mask')

    def _rewrite_batches(self, change):
        """Apply ``change(row) -> row or None`` to the first copy of each job kept in the batch files; a batch left
        empty goes."""
        for path in sorted(self.directory.glob('b*.json')):
            if not re.fullmatch(r'b[0-9a-f]{32}', path.stem):
                continue
            try:
                batch = json.loads(path.read_text(encoding='utf-8'))
                rows = batch.get('jobs') if isinstance(batch, dict) else None
                if not isinstance(rows, list):
                    continue
                kept = [changed for changed in (change(deepcopy(row)) if isinstance(row, dict) else row for row in rows)
                        if changed is not None]
                if kept == rows:
                    continue
                if not kept:
                    path.unlink(missing_ok=True)
                    continue
                temporary = path.with_name(path.name + '.' + uuid.uuid4().hex[:8] + '.tmp')
                try:
                    with temporary.open('x', encoding='utf-8') as stream:
                        json.dump(dict(batch, jobs=kept), stream, allow_nan=False)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
            except (OSError, ValueError, TypeError):
                logging.getLogger(_LOGGER_NAME).warning('Could not update a batch file for a deletion')

    def purge_records(self, retention=RECORD_RETENTION):
        """Finished tasks older than the retention are cut down to forget_record's whitelist; running and waiting
        ones, and ones a film still names, are never touched. Returns the ids changed."""
        now = self.clock()
        stale = [identity for identity, row in self.jobs.items()
                 if row['status'] in DONE and not row.get('resume_pending') and not row.get('work_deleted')
                 and type(row.get('finished_at', row.get('updated_at'))) in (int, float)
                 and row.get('finished_at', row.get('updated_at')) <= now - retention]
        return self.forget_rows(stale)

    def forget_rows(self, identities):
        """Cut the given finished tasks down to forget_record's whitelist, in memory, in their files and in their
        batch receipts. Active tasks are skipped."""
        changed = []
        with self.lock:
            for identity in identities:
                row = self.jobs.get(identity)
                if row is None or row['status'] not in DONE or row.get('resume_pending'):
                    continue
                kept = forget_record(row)
                kept.update({key: value for key, value in row.items() if key.startswith('_')})
                row.clear()
                row.update(kept)
                changed.append(identity)
                try:
                    self.save(row)
                except OSError:
                    logging.getLogger(_LOGGER_NAME).warning('Could not update a finished task for forgetting')
            if changed:
                wanted = set(changed)
                self._rewrite_batches(lambda row: forget_record(row) if row.get('id') in wanted else row)
        return changed

    def forget_children_of(self, parent_key, parent_value):
        """After a card is deleted: forget its finished tasks (those whose parent names it)."""
        with self.lock:
            return self.forget_rows([identity for identity, row in self.jobs.items()
                                     if isinstance(row.get('parent'), dict) and row['parent'].get(parent_key) == parent_value])

    def session_folders(self, sid):
        """Folders under input/freevideo/agent that a conversation's own jobs made or named: each job's folder, the
        upload and media-tool folders in its specs and results, and its image-editing sessions."""
        from .sessions import FOLDER_NAMED
        found = set()
        with self.lock:
            for identity, row in self.jobs.items():
                if row.get('session') == sid and row['status'] in DONE and not row.get('resume_pending'):
                    found.add('freevideo/agent/' + identity)
                    found.update(FOLDER_NAMED.findall(json.dumps(row, default=str)))
        return found

    def text_outside_session(self, sid):
        """What every other conversation's jobs, every film and every character card say, to tell whether a folder is
        still named once this conversation is gone."""
        with self.lock:
            rows = [row for row in self.jobs.values() if row.get('session') != sid or row['status'] not in DONE]
            return json.dumps([rows, list(self.productions.records.values()),
                               [record['card'] for record in self.cast.records.values()]], default=str)

    def forget_session(self, sid):
        """After its conversation is deleted: remove the finished jobs that ran in it, unless a film still names them.
        Returns their ids."""
        with self.lock:
            films = json.dumps(list(self.productions.records.values()), default=str)
            gone = {identity for identity, row in self.jobs.items()
                    if row.get('session') == sid and row['status'] in DONE and not row.get('resume_pending')
                    and identity not in films}
            for identity in gone:
                self.jobs.pop(identity, None)
                for path in [self.directory / (identity + '.json'), *self.directory.glob(identity + '.*.pending')]:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
            if gone:
                self._rewrite_batches(lambda row: None if row.get('id') in gone else row)
        return sorted(gone)

    def forget_works(self, names):
        """Cut down to the whitelist (forget_record) the finished jobs whose result names a work deleted for good (a run
        id or a picture's file name); the job stays as a record that it ran. Returns the ids changed."""
        names = [name for name in names if isinstance(name, str) and len(name) >= 8]
        if not names:
            return []

        with self.lock:
            hit = [identity for identity, row in self.jobs.items()
                   if row['status'] in DONE and not row.get('work_deleted')
                   and any(name in json.dumps(row.get('result'), default=str) for name in names)]
            return self.forget_rows(hit)

    def save_batch(self, rows):
        self.retry_pending()
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / ('b' + uuid.uuid4().hex + '.json')
        temporary = path.with_suffix('.tmp')
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump(dict(jobs=rows), stream, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
