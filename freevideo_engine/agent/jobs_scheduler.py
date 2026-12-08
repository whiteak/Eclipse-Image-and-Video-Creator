"""Job dispatch and scheduling."""

import asyncio
import logging
from . import spec as specs

from .jobs_support import _LOGGER_NAME, ACTIVE, GPU_KINDS, JobError


class _SchedulerMixin:

    # Scheduling ----------------------------------------------------------------------------------------
    def active(self):
        return [r for r in self.rows() if r['status'] in ACTIVE]

    def stop_session(self, session):
        """The user stopped a work session: cancel its agent jobs and pause its films. Returns what was stopped."""
        stopped = dict(jobs=[], dramas=[])
        for row in [r for r in self.active() if r.get('session') == session]:
            try:
                self.cancel(row['id'])
                stopped['jobs'].append(row['id'])
            except (KeyError, JobError):
                pass
        stopped['dramas'] = self.productions.pause_session(session)
        return stopped

    async def tick(self):
        rows = []
        def advance():
            self.retry_pending()
            with self.lock:
                rows.extend(self._tick())
                self.productions.tick()
            return self.cast.pending()
        work = asyncio.create_task(asyncio.to_thread(advance))
        try:
            try:
                pending = await asyncio.shield(work)
            except asyncio.CancelledError:
                # The worker still owns any reservations it made. Let it finish before
                # handing them back to the loop, even if this HTTP caller disconnected.
                await asyncio.gather(work, return_exceptions=True)
                raise
        finally:
            for row in rows:
                asyncio.ensure_future(self.dispatch(row))
        # Picking frames for a card's reference pictures decodes video: done off the lock. A card that
        # cannot be landed records it on the card; it never fails the request that ticked.
        if pending:
            await asyncio.to_thread(self.cast.tick)

    def _tick(self):
        """Advance every unfinished job once, oldest first; safe to call often.

        The GPU takes turns: local image and VLM jobs start only with no video ahead
        of them or in ComfyUI's queue, and a video never overtakes an earlier GPU job.
        """
        dispatches = []
        generation_ahead = vlm_ahead = False
        self.ticks += 1
        for row in sorted(self.active(), key=lambda r: r['created_at']):
            try:
                kind, status = row['kind'], row['status']
                if status in ('queued', 'running', 'cancelling') or row.get('_dispatching'):
                    if kind == 'generate' and row.get('chain_id'):
                        self.poll_chain(row)
                    elif kind == 'generate' and row.get('comfy'):
                        self.poll_generation(row)
                    elif kind == 'image' and row.get('_image'):
                        self.poll_image(row)
                    elif kind in ('vlm', 'enhance') and row.get('_vlm'):
                        self.poll_vlm(row)
                    if row['status'] in ACTIVE:
                        generation_ahead |= kind == 'generate'
                        vlm_ahead |= kind in GPU_KINDS
                    continue
                if self.parent_refused(row):
                    continue
                if self.ready(row) != 'ready':
                    continue
                if kind == 'generate':
                    scheduler = self.scheduler()
                    if (scheduler is None and generation_ahead or vlm_ahead
                            or self.port.vlm_busy() or self.port.image_busy()):
                        generation_ahead = True
                        continue
                    generation_ahead = True
                    if scheduler is not None:
                        if not scheduler.accepting():
                            continue
                    elif not row['spec'].get('refine_from') and (self.runner_busy() or self.port.queue_busy()):
                        continue
                elif kind in GPU_KINDS:
                    chain_busy = self.runner_busy()
                    video_busy = generation_ahead or chain_busy or self.port.queue_busy()
                    image_busy = self.port.image_busy()
                    busy = video_busy or vlm_ahead or image_busy or self.port.vlm_busy()
                    vlm_ahead = True
                    if busy:
                        if kind == 'image':
                            code = 'busy_video' if video_busy else 'busy'
                            if not self.wait_image(row, code,
                                    waiting_for='video' if video_busy else 'image' if image_busy else 'gpu'):
                                self.finish(row, 'failed', error=dict(code=code))
                        continue
                row['_dispatching'] = True
                dispatches.append(row)
            except Exception as error:
                self.poll_failure(row, error)
                if row['status'] in ACTIVE:
                    generation_ahead |= row['kind'] == 'generate'
                    vlm_ahead |= row['kind'] in GPU_KINDS
        return dispatches

    def parent_refused(self, row):
        """Ask the owning executor once whether this job may still run; if not, record it as cancelled."""
        gate = self.parent_allowed
        if gate is None or not row.get('parent'):
            return False
        if gate(row['parent']):
            return False
        self.finish(row, 'cancelled', error=JobError('cancelled', 'Cancelled before it started').view())
        return True

    def ready(self, row):
        for dependency in row.get('depends_on', ()):
            other = self.jobs.get(dependency)
            status = other['status'] if other else 'failed'
            if status in ACTIVE:
                return 'dependency'
            if status != 'succeeded':
                self.finish(row, 'failed', error=dict(code='dependency_failed', job=dependency,
                            message='Job %s did not succeed (%s), so this job cannot run' % (dependency, status)))
                return 'failed'
        return 'ready'

    async def dispatch(self, row):
        def check():
            if row.get('_cancel'):
                raise JobError('cancelled', 'Cancelled before it started')
            with self.lock:
                # The scheduler reserved this row earlier (or the process restarted
                # since): ask the owner again immediately before any work starts.
                if self.parent_allowed is not None and row.get('parent') and not self.parent_allowed(row['parent']):
                    raise JobError('cancelled', 'Cancelled before it started')

        def run():
            self.touch(row, status='running', started_at=self.clock())
            if row['kind'] == 'export':
                from .projects import run_export
                result = run_export(self.port, row)
            elif row['kind'] == 'listen':
                from .projects import run_listen
                result = run_listen(self.port, row)
            elif row['kind'] == 'image_edit':
                from .images import run_render
                result = run_render(self, row)
            elif row['kind'] == 'music':
                from .music import run_music
                result = run_music(self, row)
            elif row['kind'] == 'stems':
                from .stems import run_stems
                result = run_stems(self, row)
            elif row['kind'] == 'finish_sound':
                from .sound import run_finish_sound
                result = run_finish_sound(self, row)
            elif row['kind'] == 'voice_lines':
                from .voice import run_voice_lines
                result = run_voice_lines(self, row)
            elif row['kind'] == 'voice':
                from .voice import run_voice_replace
                result = run_voice_replace(self, row)
            elif row['kind'] == 'voice_say':
                from .voice import run_voice_say
                result = run_voice_say(self, row)
            else:
                result = self.run_assemble(row)
            return result

        failure = None
        succeeded = False
        result = None
        try:
            await asyncio.to_thread(check)
            if row['kind'] == 'generate':
                await self.start_generation(row)
            elif row['kind'] == 'image':
                await asyncio.to_thread(self.start_image, row)
            elif row['kind'] in ('vlm', 'enhance'):
                await asyncio.to_thread(self.start_vlm, row)
            else:
                result = await asyncio.to_thread(run)
                succeeded = True
        except JobError as error:
            if row['kind'] != 'image' or not self.wait_image(row, error.code):
                failure = ('cancelled' if error.code == 'cancelled' else 'failed', error.view())
        except specs.SpecError as error:
            failure = ('failed', dict(code='invalid_request', message=str(error), details=error.errors))
        except Exception as error:  # noqa: BLE001 - a job must always end with a reason
            # The request_id in the user's message is searched in the log: record the cause under it.
            logging.getLogger(_LOGGER_NAME).exception('agent job %s (%s) failed unexpectedly, request %s',
                                                  row.get('id'), row.get('kind'), row.get('request_id'))
            failure = ('failed', dict(code='internal_error', message='%s: %s' % (
                type(error).__name__, str(error)[:2000])))
        finally:
            def settle():
                with self.lock:
                    try:
                        if failure is not None:
                            status, reason = failure
                            self.finish(row, status, error=reason)
                        elif succeeded:
                            self.finish(row, 'succeeded', result=result)
                    finally:
                        row.pop('_dispatching', None)
            await asyncio.to_thread(settle)
