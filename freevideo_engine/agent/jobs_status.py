"""Job views, progress and estimates."""

from copy import deepcopy
import re
from . import errors, assets

from .jobs_support import (
    ACTIVE, DONE, GPU_KINDS, IMAGE_WAIT_NOTICES, iso, JobError, result_view, USER_STOP_NEXT,
    user_stop_notice,
)


class _StatusMixin:

    def queue_view(self):
        """Describe ownership/order without exposing studio workflows or prompts."""
        runner = self.port.chain_runner()
        entries, chains, prompts = [], [], {}
        if runner is not None:
            with runner.lock:
                order = runner.active_ids() + runner.queue
                order += [r['id'] for r in runner.records.values() if r['id'] not in order]
                records = [runner.records[identity] for identity in dict.fromkeys(order)]
                for record in records:
                    if record['state'] not in ('queued', 'running', 'cancelling'):
                        continue
                    client = record.get('client_id') or ''
                    entry = dict(owner='agent' if client.startswith('agent:') else 'ui',
                        state=record['state'], **({'job_id': client[6:]} if client.startswith('agent:') else {}))
                    chains.append((record['id'], entry))
                    for block in record['blocks']:
                        if block['prompt_id'] and block['state'] in ('queued', 'running'):
                            prompts[block['prompt_id']] = (record['id'], entry)
        for row in self.active():
            if row.get('comfy'):
                prompts[row['comfy']['prompt_id']] = (row['id'], dict(owner='agent', job_id=row['id'], state=row['status']))
        running, pending = self.port.snapshot()
        seen = set()
        for rows, state in ((running, 'running'), (pending, 'queued')):
            for prompt in rows:
                if prompt in prompts:
                    identity, entry = prompts[prompt]
                    if identity not in seen:
                        entries.append(dict(entry, state=state))
                        seen.add(identity)
                else:
                    entries.append(dict(owner='ui', state=state))
        # A joining chain still holds the generation turn without a ComfyUI prompt.
        entries = [entry for identity, entry in chains if identity not in seen] + entries
        known = {e.get('job_id') for e in entries}
        entries += [dict(owner='agent', job_id=r['id'], state=r['status'])
                    for r in sorted(self.active(), key=lambda r: r['created_at'])
                    if r['kind'] in GPU_KINDS + ('generate',) and r['id'] not in known]
        ahead = {e['job_id']: dict(count=i, agent=sum(x['owner'] == 'agent' for x in entries[:i]),
                                 ui=sum(x['owner'] == 'ui' for x in entries[:i]))
                 for i, e in enumerate(entries) if e.get('job_id')}
        return dict(entries=entries, ahead=ahead)

    def queue_note(self, row):
        """Where a waiting generation stands behind the work holding the GPU, and what a client does meanwhile."""
        try:
            queue = self.queue_view()
            ahead = queue['ahead'].get(row['id'])
            if not ahead or not ahead['count']:
                return {}
            seconds, known = 0., True
            for entry in queue['entries'][:ahead['count']]:
                other = self.jobs.get(entry.get('job_id'))
                remaining = (self.progress(other) if other else {}).get('remaining_seconds')
                if remaining is None:
                    known = False
                    break
                seconds += remaining
        except Exception:
            return {}
        value = dict(ahead=ahead['count'])
        if known:
            value['estimated_wait_seconds'] = int(seconds)
        return dict(queue=value, notice='%d job%s ahead on the GPU, which runs one generation at a time%s. This job starts by itself; '
                    'it is not stuck and does not need a new submit. Keep calling freevideo_wait with this ID until it ends, '
                    'even if that takes many minutes, and leave the other jobs alone.' % (
                        ahead['count'], '' if ahead['count'] == 1 else 's',
                        ', about %d s of work before it' % int(seconds) if known else ''))

    # Views ---------------------------------------------------------------------------------------------
    def view(self, row, *, detail=True):
        if row.get('chain_id') and row['status'] in ACTIVE:
            self.poll_chain(row)
        progress = self.progress(row) if row['status'] in ('queued', 'running', 'cancelling') else None
        spec = row['spec']
        result = dict(id=row['id'], kind=row['kind'], status=row['status'], label=spec.get('label'),
                      project=spec.get('project'), take=row.get('take'), client=row.get('client'),
                      created_at=iso(row['created_at']), started_at=iso(row.get('started_at')),
                      finished_at=iso(row.get('finished_at')), depends_on=row.get('depends_on', []))
        result['poll_after_ms'] = 500 if row['status'] in ACTIVE else None
        if row.get('parent'):
            result['parent'] = deepcopy(row['parent'])
        if row.get('chain_id'):
            result['chain_id'] = row['chain_id']
        if row['kind'] == 'generate':
            result.update(cancel_requested=row.get('cancel_requested', False), attempt=row.get('attempt', 1))
            note = spec.get('sampling_note')
            if (note is None and row['status'] not in DONE and spec.get('two_pass') and not spec.get('preview')
                    and not spec.get('refine_from')):
                # A job stored before the one-pass rule and not yet run: the engine applies it when it runs.
                # A finished one keeps what it did, which a stored request cannot tell.
                from ..two_pass import one_pass_note
                note = one_pass_note(spec.get('base_steps', 8))
            if note:
                result['notice'] = note
        if row['status'] == 'waiting':
            pending = [d for d in row.get('depends_on', ()) if self.jobs.get(d, {}).get('status') not in DONE]
            result['waiting_for'] = pending or row.get('waiting_for') or (['gpu'] if row['kind'] in GPU_KINDS + ('generate',) else [])
            if row['kind'] == 'image' and not pending and row.get('waiting_for'):
                # Only once it was really held back; a picture just submitted has not been looked at yet.
                result['notice'] = IMAGE_WAIT_NOTICES[row['waiting_for'][0]]
            elif detail and row['kind'] == 'generate' and not pending:
                result.update(self.queue_note(row))
        if row['status'] in ('queued', 'running', 'cancelling'):
            result['progress'] = progress
            if row.get('chain_id'):
                result['last_heartbeat_at'] = result['progress'].pop('last_heartbeat_at', None)
        elif row['status'] == 'succeeded' and row['kind'] in ('generate', 'image'):
            # A finished job reads as whole, so a client following the fraction sees it reach the end.
            result['progress'] = dict(phase='complete', fraction=1.)
        if row.get('result') is not None:
            result['result'] = result_view(row['result']) if row['kind'] == 'generate' else assets.public(row['result'])
        if row.get('error') is not None:
            result['error'] = row['error'] if row['error'].get('request_id') else errors.build(
                row['error'].get('code'), details=row['error'].get('details'), request=row.get('request_id'),
                kind=row['kind'], stage='terminal', resumable=not row['spec'].get('refine_from'))
            if row['kind'] == 'image':
                result['error'] = errors.build(result['error']['code'], kind='image', stage='terminal',
                    details=result['error'].get('details'), request=row.get('request_id'),
                    action_required=result['error']['code'] != 'cancelled', report_id=row['error'].get('report_id'),
                    memory=row['error'].get('memory'), image_stage=row['error'].get('stage'),
                    other_usage=row['error'].get('other_usage'))
            else:
                result['error'] = dict(result['error'], **errors.reasons(row['error']))
                report_id = row['error'].get('report_id')
                if isinstance(report_id, str) and re.fullmatch(r'[a-f0-9]{32}', report_id):
                    result['error']['report_id'] = report_id
            if result['error'].get('next'):
                result['error'] = dict(result['error'], next=errors.recovery(result['error']['code'], kind=row['kind'],
                    stage='terminal', resumable=not row['spec'].get('refine_from')).replace('{id}', row['id']))
        notice = user_stop_notice(row)
        result.update(notice)
        if notice and result.get('error'):
            result['error'] = dict(result['error'], next=USER_STOP_NEXT)
        if detail:
            result['spec'] = {k: v for k, v in spec.items() if k not in ('depends_on',)}
            if row.get('comfy'):
                result['comfy'] = row['comfy']
        return result

    def progress(self, row):
        if row.get('chain_id'):
            try:
                chain = self.chain(row['chain_id'])
            except Exception as error:
                if not isinstance(error, (KeyError, JobError)):
                    self.log_poll_failure(row, error)
                if row['status'] in ACTIVE:
                    self.missing_chain(row)
                return dict(phase='interrupted', last_heartbeat_at=None)
            try:
                message = chain.get('progress') or {}
                current = next((b for b in chain['blocks'] if b['id'] == chain.get('current')), None)
                value = dict(phase='joining' if chain['output_state'] == 'joining' else
                             message.get('timing_phase') or message.get('phase') or chain['state'],
                             block=dict(index=current['index'] + 1 if current else min(chain['done'] + 1, chain['count']),
                                        total=chain['count'], done=chain['done']),
                             last_heartbeat_at=iso(chain.get('last_heartbeat_at')))
                # How far the part being made has come, decoding and saving included (the step count stops at the
                # last step), and each part's frames: the overall fraction weighs the parts by them.
                if chain['count'] > 1:
                    if current and isinstance(current.get('fraction'), (int, float)):
                        value['block']['fraction'] = min(1., max(0., float(current['fraction'])))
                    frames = [(b.get('inputs') or {}).get('frames') for b in chain['blocks']]
                    if len(frames) == chain['count'] and all(type(f) is int and f > 0 for f in frames):
                        value['block']['frames'] = frames
                if value['phase'] == 'sampling' and message.get('done') is not None:
                    value['step'] = dict(done=message['done'], total=message.get('total'), **({'unit': message['unit']} if message.get('unit') else {}))
                for key in ('label', 'detail', 'fraction', 'elapsed_seconds', 'remaining_seconds'):
                    if message.get(key) is not None and (key != 'remaining_seconds' or message[key] > 0):
                        value[key] = message[key]
                return value
            except Exception as error:
                self.poll_failure(row, error)
                return dict(phase=row['status'], last_heartbeat_at=None)
        if row['kind'] == 'generate' and row.get('comfy'):
            position = self.port.position(row['comfy']['prompt_id'])
            if position:
                return dict(phase='queued', label='Waiting in the ComfyUI queue', queue_position=position)
            message = self.prompt_progress(row['comfy']['node'], row['comfy']['prompt_id'])
            if not message:
                return dict(phase='starting', label='Starting')
            overall = message.get('overall') or {}
            value = dict(phase=message.get('timing_phase') or message.get('phase') or 'running',
                         label=message.get('label'), detail=message.get('detail'))
            if value['phase'] == 'sampling' and message.get('done') is not None:
                value['step'] = dict(done=message['done'], total=message.get('total'), **({'unit': message['unit']} if message.get('unit') else {}))
            for key in ('fraction', 'elapsed_seconds', 'remaining_seconds', 'estimated'):
                if overall.get(key) is not None:
                    value[key] = overall[key]
            for key in ('retry', 'warning'):
                if message.get(key):
                    value[key] = message[key]
            return {k: v for k, v in value.items() if v is not None}
        return dict(phase=row.get('_phase') or ('running' if row['status'] == 'running' else 'queued'),
                    **({'detail': row['_detail']} if row.get('_detail') else {}))

    def estimate(self, row):
        """The engine's own timing of the current phase, for a page that moves its bar between two messages
        the way the creation panel does. Only keys the engine sent."""
        if row['status'] not in ('queued', 'running', 'cancelling'):
            return None
        try:
            if row.get('chain_id'):
                # A video in several parts has one bar over all of them; the engine times each part by itself.
                chain = self.chain(row['chain_id'])
                current = next((b for b in chain['blocks'] if b['id'] == chain.get('current')), {})
                message = self.prompt_progress(chain['node'], current.get('prompt_id')) or {} if chain['count'] == 1 and chain.get('node') else {}
            elif row['kind'] == 'generate' and row.get('comfy'):
                message = self.prompt_progress(row['comfy']['node'], row['comfy']['prompt_id']) or {}
            else:
                return None
        except Exception:
            return None
        value = {key: message[key] for key in ('age_seconds', 'phase', 'done', 'total', 'display_fraction',
                                               'step_elapsed_seconds', 'estimated_step_seconds') if message.get(key) is not None}
        overall = message.get('overall') if isinstance(message.get('overall'), dict) else {}
        overall = {key: overall[key] for key in ('fraction', 'estimated', 'status', 'phase_start_fraction', 'phase_weight',
                                                 'phase_seconds', 'phase_elapsed_seconds', 'sampling_time_weighted', 'remaining_source')
                   if overall.get(key) is not None}
        if overall:
            value['overall'] = overall
        return value or None
