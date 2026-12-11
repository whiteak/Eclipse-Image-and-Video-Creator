"""Director lifecycle and production advancement."""

from copy import deepcopy
import logging
import threading
import time
from . import production, errors
from .jobs import iso

from .productions_support import _JobDirectorAdapter, _JobTools, _LOGGER_NAME, DirectorAdapter


class _DirectorMixin:

    def tick(self):
        with self.changed:
            for identity in list(self.records):
                self._run(identity)
                self._direct(identity)

    def close(self, wait=2.0):
        """Stop the built-in directors; a question already queued is cancelled by its own wait.

        Each director is given a short while to finish the step it is on, so nothing writes after the close.
        """
        self._closed.set()
        deadline = time.monotonic() + wait
        for thread, _ in list(self._directors.values()):
            if thread is not None and thread is not threading.current_thread():
                thread.join(max(0.0, deadline - time.monotonic()))

    def _directing(self, identity):
        """Whether the built-in director should be choosing for this film now."""
        record = self.records.get(identity)
        if record is None or self._closed.is_set():
            return False
        state = record['state']
        return (state['director'] == 'builtin' and not state.get('paused') and not state['cancelled']
                and state['status'] in ('shooting', 'needs_choice', 'ready'))

    def _direct(self, identity):
        """Keep one built-in director running for a film that chose it, through pauses and restarts.

        The director keeps no state of its own: it reads the film each time, so a new thread picks up where the
        last one left off. One that gave up is started again only after the film changes.
        """
        if not self._directing(identity) or self.records[identity].get('stalled'):
            return
        thread, gave_up = self._directors.get(identity, (None, None))
        if thread is not None and thread.is_alive():
            return
        if gave_up is not None and gave_up == self.records[identity]['state']['revision']:
            return
        thread = threading.Thread(target=self._director, args=(identity,), daemon=True, name='director-' + identity)
        self._directors[identity] = (thread, None)
        thread.start()

    def _noted(self, identity, step):
        """One choice, reshoot or join of the built-in director as a finished step of the film's conversation."""
        session = (self.records.get(identity) or {}).get('session')
        if self.note is None or not session:
            return
        refs = dict(drama=identity, **({'shot': step['shot']} if step.get('shot') else {}))
        if step['action'] == 'choose':
            chosen = next((s.get('chosen') for s in self.records[identity]['state']['shots'] if s['id'] == step['shot']), None)
            if type(chosen) is int:
                refs['take'] = chosen
        try:
            self.note(session, dict(type='step', tool='freevideo_drama_' + step['action'], summary=step['reason'],
                                    state='done', refs=refs))
        except Exception as error:  # noqa: BLE001 - a conversation that is gone or full never stops the film
            logging.getLogger(_LOGGER_NAME).warning('A step of the built-in director was not written to the conversation: %s',
                                                getattr(error, 'code', None) or type(error).__name__, exc_info=True)

    def _director(self, identity):
        from . import builtin_director
        stop = lambda: not self._directing(identity)
        ask = builtin_director.JobAsk(_JobTools(self.jobs, 'production:' + identity, stop, self._closed), stop=stop)
        gave_up = None
        try:
            for step in builtin_director.run(_JobDirectorAdapter(self), identity, ask=ask, stop=stop):
                if step['action'] == 'error':
                    gave_up = step['reason']
                else:
                    self._noted(identity, step)
        except Exception as error:  # noqa: BLE001 - a director that fails leaves the film to the user
            gave_up = type(error).__name__
        if gave_up is not None:
            logging.getLogger(_LOGGER_NAME).warning('The built-in director stopped (%s); it starts again when the film changes',
                                                gave_up)
        with self.changed:
            record = self.records.get(identity)
            if gave_up is not None and record is not None:
                self._directors[identity] = (None, record['state']['revision'])
            else:
                self._directors.pop(identity, None)

    def _bump(self, draft):
        draft['state']['revision'] += 1
        draft['state']['updated_at'] = iso(self.jobs.clock())

    def _run(self, identity):
        """Advance one film; a failure stalls only that film and is retried on the next tick."""
        try:
            self._advance(identity)
        except Exception as error:  # noqa: BLE001 - one film must never stop the others
            logging.getLogger(_LOGGER_NAME).warning('A film could not advance (%s); other films continue',
                                                type(error).__name__)
            stalled = self._stalled(error)
            record = self._record(identity)
            if (record.get('stalled') or {}).get('code') != stalled['code']:
                draft = deepcopy(record)
                draft['stalled'] = stalled
                self._bump(draft)
                self._save(draft)
        else:
            record = self._record(identity)
            if record.get('stalled'):
                draft = deepcopy(record)
                del draft['stalled']
                self._bump(draft)
                self._save(draft)

    def _interrupted(self, identity):
        """A submission marked before a restart whose child Jobs never recorded: accepted or not is unknown."""
        record = self._record(identity)
        children = self._jobs(identity)
        lost = [r for r in record.get('submitting', []) if r not in children and r not in record['children']]
        if not lost:
            return
        draft = deepcopy(record)
        for ref in lost:
            draft['children'][ref] = dict(status='failed', result=None, error=errors.build('submit_interrupted'))
        marked = [r for r in draft['submitting'] if r not in lost]
        if marked:
            draft['submitting'] = marked
        else:
            draft.pop('submitting', None)
        self._save(draft)

    def _advance(self, identity):
        self._interrupted(identity)
        record = self._record(identity)
        draft = deepcopy(record)
        actions = production.advance(draft['state'], self._children(record), now=iso(self.jobs.clock()))
        self._prepare_estimates(draft)
        if draft != record:
            self._save(draft)
        # Terminal films may still have unacknowledged cancels or older joins.
        for action in actions:
            self._execute(identity, action)
        record = self._record(identity)
        draft = deepcopy(record)
        tasks = {ref: row['id'] for ref, row in self._jobs(identity).items()}
        if tasks != record.get('tasks', {}):
            draft['tasks'] = tasks
            # Task links are an executor-owned part of the public board, so
            # they also wake since/revision readers even before jobs run.
            self._bump(draft)
        # A submission marker is only needed until the child or its rejection receipt exists.
        marked = [r for r in record.get('submitting', []) if r not in tasks and r not in record['children']]
        if marked != record.get('submitting', []):
            if marked:
                draft['submitting'] = marked
            else:
                draft.pop('submitting', None)
        over_budget = self._elapsed_budget(self._progress(draft)) is not None
        if over_budget != record.get('elapsed_over_budget', False):
            draft['elapsed_over_budget'] = over_budget
            self._bump(draft)  # Wake since/wait readers when the elapsed reminder appears or clears.
        if draft != record:
            self._save(draft)
        self._projects(identity)
        self._sound(identity)
        self._brand(identity)
        self._master(identity)
        self._notify(identity)
        self._film_report(identity)
        self._inspect_takes(identity)
        self._clear_spares(identity)


    def adapter(self):
        return DirectorAdapter(self)
