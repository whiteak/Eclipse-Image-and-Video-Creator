"""Generation inputs, chains and saved video results."""

import asyncio
from copy import deepcopy
import json
import math
import os
import re
import stat
from pathlib import Path
import uuid
from . import spec as specs
from . import errors
from .length import single_frame_limit

from .jobs_support import (
    ACTIVE, chain_error, continuation_unavailable, DONE, JobError, length_problem, library_id,
    library_view, single_block,
)


class _GenerationMixin:

    # Inputs --------------------------------------------------------------------------------------------
    def job_video(self, identity):
        other = self.get(identity)
        if other['status'] != 'succeeded' or not (other.get('result') or {}).get('video'):
            raise JobError('no_video', 'Job %s has no finished video' % identity, job=identity)
        return self.port.output_path(other['result']['video']['file'])

    def source_video(self, item):
        if 'from_job' in item:
            return self.job_video(item['from_job'])
        if 'library' in item:
            return self.port.library_video(item['library'])
        return self.port.input_path(item['file'])

    def continued_work(self, spec):
        """The saved video a request continues, as the chain backend names it; None while it cannot be told."""
        try:
            return self.port.output_relative(self.source_video(spec['continue_from'])) if spec.get('continue_from') else None
        except Exception:
            return None

    def planned_parts(self, spec, rows=()):
        """Parts the unfinished job a request continues will have, from that job's own plan; None when not known."""
        from ..chain_plan import plan
        runner, total, seen = self.port.chain_runner(), 0, set()
        try:
            while True:
                identity = (spec.get('continue_from') or {}).get('from_job')
                source = next((r for r in rows if r['id'] == identity), None) or self.jobs.get(identity)
                if source is None or identity in seen or source['status'] not in ACTIVE:
                    return None
                seen.add(identity)
                spec = source['spec']
                if spec['kind'] != 'generate' or spec.get('refine_from') or source.get('editor'):
                    return None
                total += len(plan(spec['seconds'], max_frames=single_frame_limit(spec),
                                  continued=bool(spec.get('continue_from')))['blocks'])
                if not spec.get('continue_from'):
                    return total
                work = self.continued_work(spec)
                if work is not None:
                    with runner.lock:
                        return total + runner._work_parts(work, ())
                if 'from_job' not in spec['continue_from']:
                    return total + 1  # A source the backend has no record of counts as one part there.
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def media_file(self, row, item, name, *, target=None):
        """Resolve one media item to a file relative to ComfyUI input (frames, imports, edits)."""
        folder = 'freevideo/agent/' + row['id']
        if 'frame' in item:
            video = self.source_video(item)
            out = self.port.input_path(folder + '/' + name + '.png', create=True)
            self.port.extract_frame(video, out, item['frame'])
            relative = folder + '/' + name + '.png'
        elif 'from_job' in item or 'library' in item:
            video = self.source_video(item)
            relative = folder + '/' + name + video.suffix
            self.port.import_file(video, self.port.input_path(relative, create=True))
        elif 'path' in item:
            source = Path(item['path']).expanduser()
            if not source.is_absolute() or not source.is_file():
                raise JobError('invalid_media', 'Local file not found: %s' % item['path'])
            relative = folder + '/' + name + source.suffix.lower()
            self.port.import_file(source, self.port.input_path(relative, create=True))
        else:
            relative = item['file']
            if not self.port.input_path(relative).is_file():
                raise JobError('invalid_media', 'Upload the media file first: %s' % relative)
        if item.get('edit') is not None:
            edited = folder + '/' + name + '-edit.png'
            self.port.edit(relative, item['edit'], self.port.input_path(edited, create=True), target=target)
            relative = edited
        return relative

    @staticmethod
    def legacy_one_pass_note(spec):
        """The note for an unfinished two-pass job stored before the one-pass rule, else None."""
        base = spec.get('base_steps', 8)
        if (spec.get('sampling_note') is None and spec.get('two_pass') is True and not spec.get('preview')
                and not spec.get('refine_from') and type(base) is int and 1 <= base <= 32 and base != 8):
            from ..two_pass import one_pass_note
            return one_pass_note(base)
        return None  # a damaged stored value gets no note; the row is judged where it is used

    async def start_generation(self, row):
        def prepare():
            spec = row['spec']
            note = self.legacy_one_pass_note(spec)
            if note:
                # A job stored before the one-pass rule starts under it now, on a first start
                # and on a resume alike: keep what it runs as, so the note outlasts the run and
                # a reload (a stored request alone cannot tell, and a finished old job must
                # not gain a note).
                with self.lock:
                    spec['sampling_note'] = note
                self.touch(row)
            if row.get('resume_pending'):
                self.start_chain(row, resume=True)
                return
            node = 'fv' + row['id'][1:]
            if spec.get('refine_from'):
                ref = spec['refine_from']
                video = self.job_video(ref['from_job']) if 'from_job' in ref else self.port.library_video(ref['library'])
                graph = specs.upscale_prompt(node, self.port.output_relative(video))
            else:
                prompt = spec['prompt']
                if isinstance(prompt, dict):
                    other = self.get(prompt['from_job'])
                    prompt = (other.get('result') or {}).get('text')
                    if other['kind'] != 'enhance' or not prompt:
                        raise JobError('dependency_failed', 'Job %s produced no prompt text' % spec['prompt']['from_job'])
                target = (spec['width'], spec['height'])
                def resolve():
                    assets = []
                    for role in ('first', 'last'):
                        if role in spec['media']:
                            assets.append(dict(file=self.media_file(row, spec['media'][role], role, target=target),
                                               role=role))
                    for i, item in enumerate(spec['media'].get('middle', []), 1):
                        assets.append(dict(file=self.media_file(row, item, 'middle-%02d' % i, target=target),
                                           role='middle', seconds=item['at']))
                    for i, item in enumerate(spec['media'].get('references', []), 1):
                        asset = dict(file=self.media_file(row, item, 'reference-%02d' % i, target=target), role='reference')
                        for key in ('early_steps', 'voice_only', 'use', 'range', 'cast'):
                            if key in item:
                                asset[key] = item[key]
                        assets.append(asset)
                    return assets
                assets = resolve()
                graph = specs.comfy_prompt(spec, node, prompt=prompt, assets=assets)
                prompt = graph[node]['inputs']['text']
                with self.lock:
                    row['inputs'] = dict(media=assets, prompt_chars=len(prompt))
            if row.get('_cancel'):
                raise JobError('cancelled', 'Cancelled before it started')
            extra = {'extra_pnginfo': {'freevideo_agent': dict(job=row['id'], label=spec.get('label'),
                     project=spec.get('project'), client=row.get('client'), api_version=1)}}
            if spec.get('refine_from'):
                return graph, extra, node
            else:
                payload = dict(node=node, prompt=graph, seconds=spec['seconds'],
                               max_frames=single_frame_limit(spec),
                               client_id='agent:' + row['id'], extra_data=extra)
                if row.get('editor'):
                    payload.pop('seconds')
                    payload['blocks'] = deepcopy(row['editor']['blocks'])
                elif spec.get('continue_from'):
                    # Planned as a continuation, so the new video is as long as the request says.
                    payload.update(after=dict(work=self.port.output_relative(self.source_video(spec['continue_from']))),
                                   text=prompt, seed=spec['seed'])
                if spec.get('part_prompts') and 'seconds' in payload:
                    # Each part plays its own description, with the same LoRA trigger words the whole prompt gets.
                    from ..lora_triggers import apply_triggers
                    payload['texts'] = [apply_triggers(text, spec.get('loras', [])) for text in spec['part_prompts']]
                self.original_audio(payload, graph, node)
                self.start_chain(row, payload=payload)
        work = asyncio.create_task(asyncio.to_thread(prepare))
        try:
            submission = await asyncio.shield(work)
        except asyncio.CancelledError:
            # Dispatch cleanup must not clear the reservation while preparation is
            # still importing media or creating the durable chain on another thread.
            await asyncio.gather(work, return_exceptions=True)
            raise
        if submission is not None:
            graph, extra, node = submission
            prompt_id = await self.port.submit(graph, extra)
            def queued():
                self.touch(row, status='queued', comfy=dict(prompt_id=prompt_id, node=node), queued_at=self.clock())
            await asyncio.to_thread(queued)

    def original_audio(self, payload, graph, node):
        """An audio file used as it is sets the video's length, as in the editor: bind it before the chain is made."""
        from ..audio_use_request import graph_audio, prepare_chain
        from ..original_audio import AudioUseError
        try:
            if graph_audio(graph, node):
                payload.update(prepare_chain(payload, str(self.port.input_root)))
        except AudioUseError as error:
            raise JobError('invalid_media', error.message_en, details=dict(code=error.code))

    def start_chain(self, row, *, payload=None, resume=False):
        runner = self.require_runner()
        # UI create/resume uses this same lock. There is no check/submit gap.
        with self.lock, runner.lock:
            if row.get('_cancel') or row['status'] == 'cancelled':
                return
            scheduler = self.scheduler()
            if (scheduler is None and (any(r['state'] in ('queued', 'running', 'cancelling') or r['output_state'] == 'joining'
                    for r in runner.records.values()) or self.port.queue_busy())
                    or scheduler is not None and not scheduler.accepting()
                    or self.port.vlm_busy() or self.port.image_busy()):
                return
            # Submit and plan refuse this up front; the backend can still change before a queued or resumed job starts.
            if (any(b['state'] != 'done' and (b['after'] or b['before'])
                    for b in runner.records[row['chain_id']]['blocks']) if resume
                    else any(b['after'] for b in payload['blocks']) if row.get('editor')
                    else bool(row['spec'].get('continue_from')) or not single_block(row['spec'])) and not self.continuation_ready():
                raise continuation_unavailable()
            self.touch(row, chain_submission='creating', status='queued', queued_at=self.clock())
            from ..chain_plan import PlanError
            from ..chain_runner import ChainBusy, ChainPartTooShort, ChainTooLong
            try:
                if resume:
                    chain = runner.resume(row['chain_id'], client_id='agent:' + row['id'])
                else:
                    chain = runner.create(payload)
            except ChainBusy:
                if resume:
                    self.touch(row, status='waiting')
                    return
                raise
            except ChainTooLong as error:
                # Submit and plan refuse this up front; a source that was still being made can only be counted here.
                row['resume_pending'] = False
                self.finish(row, 'failed', error=errors.build(error.code, validation=True, message=str(error)))
                return
            except (PlanError, ChainPartTooShort) as error:
                row['resume_pending'] = False
                problem = length_problem(row['spec']['seconds'], bool(row['spec'].get('continue_from')),
                                         minimum=error.limit if isinstance(error, ChainPartTooShort) else None,
                                         frames=single_frame_limit(row['spec']))
                self.finish(row, 'failed', error=errors.validation([problem]))
                return
            except Exception:
                row['resume_pending'] = False
                if resume:
                    self.finish(row, 'interrupted', error=chain_error('interrupted',
                        'The backend did not complete this resume request.',
                        'POST /freevideo/agent/v1/jobs/%s/resume to retry.' % row['id'], retryable=True).view())
                else:
                    self.finish(row, 'failed', error=chain_error('chain_rejected',
                        'The continuous generation backend did not accept this request.',
                        'Change the generation parameters, then POST /freevideo/agent/v1/jobs to submit a new job.').view())
                return
            self.touch(row, chain_id=chain['id'], chain_submission='linked', resume_pending=False)
            if row.get('editor'):
                self.projects.attach(row, resumed=resume)
            self.poll_chain(row)

    def poll_chain(self, row):
        with self.lock:
            if row.get('cancelled_in_jobs') or row.get('resume_pending') and row['status'] == 'waiting':
                return
            try:
                if row.get('resume_pending'):
                    try:
                        chain = self.chain(row['chain_id'])
                    except (KeyError, JobError):
                        self.missing_chain(row)
                        return
                    row['resume_pending'] = False
                    if chain['state'] in ('failed', 'cancelled', 'interrupted'):
                        self.finish(row, 'interrupted', error=chain_error('interrupted',
                            'The previous resume request stopped before it could be confirmed.',
                            'POST /freevideo/agent/v1/jobs/%s/resume to retry.' % row['id'], retryable=True).view())
                        return
                    self.touch(row, chain_submission='linked')
                self._poll_chain(row)
            except Exception as error:
                self.poll_failure(row, error)

    def _poll_chain(self, row):
        try:
            chain = self.chain(row['chain_id'])
        except (KeyError, JobError):
            if row['status'] in ACTIVE:
                self.missing_chain(row)
            return
        state = chain['state']
        editor = row.get('editor')
        if editor:
            self.projects.deliver(row, chain)
        status = dict(queued='queued', running='running', cancelling='cancelling', cancelled='cancelled',
                      failed='failed', interrupted='interrupted', done='succeeded')[state]
        # A project generation fills each part from its own block; nothing is joined.
        if state == 'done' and chain['output_state'] != 'done' and not (editor and chain['output_state'] == 'none'):
            status = 'failed' if chain['output_state'] == 'failed' else 'running'
        if status in DONE:
            result = None
            output_error = None
            try:
                blocks = []
                for block in chain['blocks']:
                    identity, video = None, None
                    if block['output']:
                        try:
                            identity = library_id(block['output'])
                        except (JobError, TypeError, ValueError):
                            pass
                        if identity:
                            video = library_view(self.port, block['output'])
                    blocks.append(dict(id=block['id'], index=block['index'] + 1, state=block['state'],
                        library_id=identity, report_id=block['report_id'], video=video))
                result = dict(chain_id=chain['id'], output_state=chain['output_state'],
                    output_blocks=chain['output_blocks'], report_id=chain.get('last_report_id'), blocks=blocks)
                if editor:
                    result.update(editor_project=editor['project'], clip_ids=list(editor['ids']),
                                  revision=editor.get('revision'))
                elif chain.get('output') and chain['output_state'] == 'done':
                    self.saved_video(chain['output'])
                    result.update(self.generation_result(row, self.port.output_summary(chain['output'])))
                elif status == 'succeeded':
                    raise chain_error('invalid_output', 'The completed chain has no saved video.',
                                      'Restore its saved video and read this job again.')
            except Exception as exception:
                self.log_poll_failure(row, exception)
                status = 'failed'
                output_error = self.invalid_output(row)
            error = None
            if status != 'succeeded':
                code = ('join_failed' if state == 'done' and chain['output_state'] == 'failed' else
                        dict(failed='generation_failed', interrupted='interrupted', cancelled='cancelled')[status])
                error = chain_error(code, 'Generation %s; completed blocks are retained.' % status,
                    'POST /freevideo/agent/v1/jobs/%s/resume to retry unfinished work.' % row['id'],
                    details=[dict(field='/chain/state', got=state),
                             dict(field='/chain/output_state', got=chain['output_state'])], retryable=True).view()
                if output_error is not None:
                    error = output_error
                elif code == 'generation_failed':
                    error = self.generation_failure(row, chain)
            if row['status'] != status or row.get('result') != result or row.get('error') != error:
                self.finish(row, status, result=result, error=error)
        elif row['status'] != status:
            self.touch(row, status=status, **({'started_at': self.clock()} if status == 'running'
                                            and row.get('started_at') is None else {}))

    def poll_generation(self, row):
        prompt_id, node = row['comfy']['prompt_id'], row['comfy']['node']
        state = self.port.prompt_state(prompt_id)
        polled_at = self.clock()
        if state == 'running' and row['status'] == 'queued':
            self.touch(row, status='running', started_at=self.clock())
        history = None if state in ('running', 'pending') else self.port.history(prompt_id)
        status = (history or {}).get('status') or {}
        outputs = ((history or {}).get('outputs') or {}).get(node) or {}
        summary = (outputs.get('freevideo_summary') or [None])[0]
        diagnostics = row.setdefault('generation_poll_diagnostics', dict(count=0))
        previous = diagnostics.get('last')
        previous_state = tuple(previous.get(key) for key in
            ('queue_state', 'history_entry', 'history_success', 'freevideo_summary')) if isinstance(previous, dict) else None
        registered_before = diagnostics.get('video_registered_at')
        diagnostics['count'] += 1
        diagnostics['last'] = dict(time=polled_at, queue_state=state,
            history_entry=history is not None, history_success=status.get('status_str') == 'success',
            freevideo_summary=bool(summary))
        video = summary.get('video') if isinstance(summary, dict) else None
        if not isinstance(video, str):
            for entries in outputs.values():
                for entry in entries if isinstance(entries, list) else ():
                    if not isinstance(entry, dict) or not isinstance(entry.get('filename'), str):
                        continue
                    candidate = '/'.join(part for part in (entry.get('subfolder'), entry['filename']) if part)
                    if candidate.startswith('FreeVideo/'):
                        video = candidate
                        break
                if video:
                    break
        if isinstance(video, str) and not diagnostics.get('video_registered_at'):
            try:
                if self.saved_video(video):
                    diagnostics['video_registered_at'] = polled_at
            except (OSError, JobError, TypeError, ValueError):
                pass
        current_state = tuple(diagnostics['last'][key] for key in
            ('queue_state', 'history_entry', 'history_success', 'freevideo_summary'))
        changed = (previous_state != current_state or
                   registered_before != diagnostics.get('video_registered_at'))
        now = polled_at
        due = now - row.get('_generation_poll_saved_at', float('-inf')) >= 60
        should_publish = changed or due
        if should_publish:
            self.save(row)
            row['_generation_poll_saved_at'] = now
        if state in ('running', 'pending'):
            if should_publish:
                self.publish_generation_diagnostics(row, node)
            return
        if history is None:
            if state == 'missing' and self.clock() - row.get('queued_at', row['updated_at']) > 10:
                self.finish(row, 'cancelled' if row.get('_cancel') else 'failed',
                            error=dict(code='cancelled' if row.get('_cancel') else 'lost',
                                       message='The request left the ComfyUI queue without a result'))
            if should_publish:
                self.publish_generation_diagnostics(row, node)
            return
        if status.get('status_str') == 'success' and summary:
            self.finish(row, 'succeeded', result=self.generation_result(row, summary))
            if should_publish:
                self.publish_generation_diagnostics(row, node)
            return
        if status.get('completed') is False or status.get('status_str') == 'error' or not summary:
            error = self.port.generation_error(history, node)
            self.finish(row, 'cancelled' if error['code'] == 'cancelled' else 'failed', error=error)
        if should_publish:
            self.publish_generation_diagnostics(row, node)

    def publish_generation_diagnostics(self, row, node):
        if not hasattr(self.port, 'run_output'):
            return
        try:
            output = self.port.run_output(node)
            if output is None:
                return
            path = Path(output).parent / 'agent-generation-poll.json'
            value = dict(agent_generation_jobs=[dict(id=job['id'], status=job['status'],
                video_registered_at=job.get('generation_poll_diagnostics', {}).get('video_registered_at'),
                generation_poll_diagnostics=job.get('generation_poll_diagnostics'))
                for job in self.jobs.values() if job.get('kind') == 'generate'
                and job.get('generation_poll_diagnostics')])
            temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
            try:
                temporary.write_text(json.dumps(value, allow_nan=False), encoding='utf-8')
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, TypeError, ValueError, AttributeError):
            return

    def generation_result(self, row, summary):
        spec = row['spec']
        if not isinstance(summary, dict) or not isinstance(summary.get('video'), str):
            raise ValueError('Invalid video summary')
        for key in ('geometry', 'preview_geometry'):
            if summary.get(key) is not None and not isinstance(summary[key], dict):
                raise ValueError('Invalid video geometry')
            for field, value in (summary.get(key) or {}).items():
                if field in ('width', 'height', 'frames', 'seconds', 'fps') and value is not None and (
                        type(value) not in (int, float) or not math.isfinite(value) or value <= 0):
                    raise ValueError('Invalid video geometry field')
        video = summary['video']
        self.saved_video(video)
        geometry = summary.get('geometry') or {}
        result = dict(video=library_view(self.port, video),
                      library_id='/'.join(Path(video).parts[1:3]) if video.startswith('FreeVideo/') else None,
                      width=geometry.get('width'), height=geometry.get('height'), frames=geometry.get('frames'),
                      seconds=geometry.get('seconds'), seed=spec.get('seed'), preview=summary.get('preview', False),
                      reused=bool(summary.get('result_cache_hit')), request_seconds=summary.get('request_seconds'),
                      sample_seconds=summary.get('sample_seconds'), vram_peak_bytes=summary.get('vram_peak_bytes'),
                      reference_trims=summary.get('reference_trims') or [])
        if summary.get('preview') and summary.get('preview_geometry'):
            result.update(width=summary['preview_geometry'].get('width'),
                          height=summary['preview_geometry'].get('height'),
                          refine_hint='Submit {"refine_from": "%s"} for the full-resolution second pass' % row['id'])
        return result

    def saved_video(self, relative):
        identity = library_id(relative)
        path = self.port.library_video(identity)
        resolved = Path(path).resolve()
        root = self.port.output_root.resolve() / 'FreeVideo'
        if not resolved.is_relative_to(root) or resolved != self.port.output_path(relative).resolve():
            raise ValueError('Video is outside the library')
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError('Video is not a nonempty regular file')
        return resolved

    def generation_failure(self, row, chain):
        block = next((b for b in chain['blocks'] if b['state'] == 'failed'), None)
        reason = {}
        if block and block.get('prompt_id'):
            try:
                history = self.port.history(block['prompt_id'])
                if history:
                    reason = self.port.generation_error(history, chain['node'])
            except Exception as error:
                self.log_poll_failure(row, error)
        try:
            report_id = (self.prompt_progress(chain['node'], (block or {}).get('prompt_id')) or {}).get('report_id')
        except Exception:
            report_id = None
        code = reason.get('code', 'generation_failed')
        if code not in ('insufficient_memory', 'out_of_memory', 'generation_failed'):
            code = 'generation_failed'
        message = str(reason.get('message') or (block or {}).get('error') or
                      'Generation failed; completed blocks are retained.')
        for prefix in (str(self.port.output_root), str(Path.home())):
            message = message.replace(prefix, '<local>')
        prompt = row['spec'].get('prompt')
        if isinstance(prompt, str) and prompt:
            message = message.replace(prompt, '<prompt>')
        # Enhanced prompts may differ from the submitted prompt.
        if block:
            text = (block.get('inputs') or {}).get('text')
            if isinstance(text, str) and text:
                message = message.replace(text, '<prompt>')
        detail = dict(block=block['index'] + 1 if block else None, total=len(chain['blocks']))
        detail.update({key: reason[key] for key in ('alternatives', 'failure_kind', 'report') if key in reason})
        next_action = ('Lower the size or duration, then POST /freevideo/agent/v1/jobs to submit a new job.'
                       if code == 'insufficient_memory' else
                       'POST /freevideo/agent/v1/jobs/%s/resume to retry unfinished work.' % row['id'])
        if code == 'insufficient_memory' and reason.get('alternatives'):
            next_action = 'Use the alternatives in details to lower size or duration, then POST /freevideo/agent/v1/jobs.'
        failure = dict(chain_error(code, errors.ERRORS[code][2], next_action, details=[detail],
                           retryable=code != 'insufficient_memory').view(),
                    **errors.reasons(dict(code=code, message=message)))
        if isinstance(report_id, str) and re.fullmatch(r'[a-f0-9]{32}', report_id):
            failure['report_id'] = report_id
        return failure
