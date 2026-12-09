"""Production planning and time estimates."""

from copy import deepcopy
from datetime import datetime
import logging
import math
from statistics import median
from . import drama, production, schema, spec
from .jobs import JobError, iso, parts_problems
from .forecast import generation_estimate
from .length import WAIT_SECONDS, capability_table, single_frame_limit
from .. import chain_plan

from .productions_support import (
    _domain, _LOGGER_NAME, ensemble_shot, MaterialRejected, child_limit, MAX_CHILDREN, MAX_GENERATION, pictures_each,
    ProductionFailure, READY_SECONDS, screen_source,
)


class _PlanningMixin:

    def _material(self, state, *, local=True):
        """The submission material policy applied to the planned shots before anything runs.

        In-process callers may name local files; external HTTP callers may not."""
        problems, placeholder = [], 'j000000000000'
        for shot in state['shots']:
            takes = shot['takes'] + [t for group in shot['pending'] for t in group]
            if not takes:
                continue
            item = deepcopy(takes[0]['spec'])
            item.pop('ref', None)
            continued = bool(item.get('continue_from'))
            if continued:
                item['continue_from'] = dict(from_job=placeholder)
            prefix = '/screenplay/shots/%d' % (shot['index'] - 1)
            try:
                normalized = spec.check(item, local=local)
            except spec.SpecError as error:
                for row in error.errors:
                    if not row.get('_safe'):
                        problems.append(schema.problem_diagnostic(prefix, 'has unsupported material'))
                        continue
                    old, new = row['path'], prefix + row['path']
                    problems.append(dict(row, path=new, field=prefix + row.get('field', old),
                        message=row['message'].replace(old, new, 1), next=row['next'].replace(old, new, 1)))
                continue
            if continued or shot['continues']:
                # The same length rule as at submission, with this computer's single-run limit rather than the
                # 15 s default: a shot that cannot be cut into parts of at least 5 s is refused here instead of
                # starting a film in which that shot never gets a job. A shot not yet submitted carries no parent.
                try:
                    pinned = spec.normalize(dict(item, continue_from=dict(from_job=placeholder)), port=self.jobs.port)
                except spec.SpecError:
                    pinned = None  # Its other problems are reported where they are found.
                if pinned is not None:
                    problems.extend(parts_problems(pinned, None, prefix))
            for dependency in normalized['depends_on']:
                if not (continued and dependency == placeholder) and dependency not in self.jobs.jobs:
                    problems.append(schema.diagnostic(prefix + '/first', 'a job that exists on this server', dependency))
        if problems and not local:
            raise MaterialRejected(problems)
        if problems:
            _domain(production._invalid, problems)

    def _single_seconds(self, request):
        """The longest shot this machine generates at once for the film's size and quality; unknown keeps 15 s."""
        play = request.get('screenplay') if isinstance(request, dict) else None
        try:
            probe = dict(prompt='x', aspect=play.get('aspect', '9:16'), quality=play.get('quality', 'medium'), seconds=15)
            if play.get('megapixels'):
                probe['megapixels'] = play['megapixels']
            probe = spec.normalize(probe, port=self.jobs.port)
            # Pictures and cards make the shot a reference generation, which has its own limit.
            table = capability_table(self.jobs.port, probe, wait=WAIT_SECONDS, task='ref2va')
            waiting = table.get('status') == 'computing' and drama.needs_machine_limit(play)
            if waiting:
                table = capability_table(self.jobs.port, probe, wait=READY_SECONDS, task='ref2va')
                waiting = table.get('status') == 'computing'
            if not waiting:
                return chain_plan.single_seconds(single_frame_limit(probe, table=table))
        except Exception:  # A film that does not normalize is reported by its own checks.
            return chain_plan.BLOCK_SECONDS
        # A limit not worked out yet is not a low limit: the same request can succeed in a moment.
        raise JobError('capabilities_computing', 'Capabilities are being worked out',
                       retry_after_seconds=table.get('retry_after_seconds'))

    def _reshoot_seconds(self, identity, shot, changes):
        """The limit for a shot that changes; a reshoot with no changes keeps what was accepted. Call without the lock."""
        if not changes or not isinstance(changes, dict):
            return math.inf
        with self.changed:
            state = deepcopy(self._record(identity)['state'])
        try:
            state['screenplay']['shots'][production._shot(state, shot)['index'] - 1].update(changes)
        except production.ProductionError:  # production.reshoot reports it.
            return math.inf
        return self._single_seconds(dict(screenplay=state['screenplay']))

    def _screen_files(self, play):
        """Every screen's recording or picture must be on this computer before anything is shot."""
        problems = []
        for j, item in enumerate(play.get('screens') or ()):
            source = screen_source(item)
            try:
                if 'library' in source:
                    self.jobs.port.library_video(source['library'])
                elif not self.jobs.port.input_path(source['file']).is_file():
                    raise ValueError
            except Exception:  # noqa: BLE001 - any failure to find it is the same answer
                problems.append(dict(path='/screenplay/screens/%d/screen' % j,
                                     message='must be a recording or picture on this computer: add "%s" on the Check step'
                                     % str(source.get('file') or source.get('library')).split('/')[-1][:120]))
        _domain(production._invalid, problems)

    def plan(self, request, *, local=True):
        single_seconds = self._single_seconds(request)
        result = _domain(production.plan, {k: v for k, v in request.items() if k != 'ref'},
                         single_seconds=single_seconds)
        self._screen_files(result['request']['screenplay'])
        state = _domain(production.new, 'dplanpreview', result['request'], now=iso(self.jobs.clock()),
                        single_seconds=single_seconds)
        play = result['request']['screenplay']
        with self.changed:
            cards = self._cards(play)
        self._material(state, local=local)
        problems = []
        for i, (row, source, shot) in enumerate(zip(result['preview']['shots'], play['shots'], state['shots'])):
            # The same resolution a take gets when it is submitted, with the cards as they are now.
            first = next((t for s, t in self._takes(state) if s is shot), None)
            resolved = self._carry(play, source, cards, first and first['spec'], continues=shot['continues'])
            row['prompt'] = drama.with_cast(row['prompt'], resolved)
            row.update(ensemble=ensemble_shot(resolved, shot, first and first['spec']), cast_reference=resolved['cast_reference'], cast=resolved['people'],
                       cast_omitted=resolved['omitted'], cast_voice_omitted=resolved['voice_omitted'],
                       cast_missing=resolved['missing'], cast_pictures_each=pictures_each(resolved),
                       references=len(resolved['references']) + resolved['own_pictures'])
            try:
                spec._text(row['prompt'], '/screenplay/shots/%d/prompt' % i, 20000)
            except spec.SpecError as error:
                problems.extend(error.errors)
        _domain(production._invalid, problems)
        try:   # what the finished film would show, said before anything is shot (film_warnings.py)
            from . import film_warnings
            from ..report_card.checkers import ready
            faces, speech = ready()   # really started once, not only found: a broken one fails on every take
            result['preview']['warnings'] = film_warnings.warnings(play, cards, faces=faces, speech=speech)
            try:
                from ..disk_space import free_bytes
                room = film_warnings.disk_warning(play, free_bytes(self.jobs.port.output_root))
            except (OSError, ValueError, AttributeError):
                room = None
            if room:
                result['preview']['warnings'].append(room)
            if isinstance(play.get('brand'), str):
                from ..finish import brands
                if play['brand'] not in [row['id'] for row in brands(self.jobs.port.input_root)]:
                    result['preview']['warnings'].append('The end card "%s" is not on this computer, so the film will '
                                                         'finish without it.' % play['brand'])
                else:
                    from ..finish import card_fits
                    aspect = play.get('aspect', '9:16')
                    if not card_fits(self.jobs.port.input_root, play['brand'], aspect):
                        result['preview']['warnings'].append(
                            'The end card "%s" was drawn for another picture shape, so on this %s film it will be shown '
                            'smaller. Add a card for this shape to the brand to fill the frame.' % (play['brand'], aspect))
        except Exception as error:  # noqa: BLE001 - advice only: the plan stands without it
            logging.getLogger(_LOGGER_NAME).warning('Film warnings not made (%s)', type(error).__name__)
        preview = dict(state=state, estimates={})
        with self.changed:
            self._prepare_estimates(preview)
            result['estimate'] = dict(seconds=self._progress(preview)['estimate_seconds'])
        return result

    @staticmethod
    def _takes(state):
        for shot in state['shots']:
            for take in shot['takes'] + [t for group in shot['pending'] for t in group]:
                yield shot, take

    def _take_estimate(self, state, shot, take, item=None):
        """Forecast a submission intent, or its final resolved material at dispatch."""
        try:
            item = deepcopy(take['spec'] if item is None else item)
            if shot['continues']:
                item['continue_from'] = dict(from_job='j000000000000')
            if item.get('continue_from', {}).get('ref'):
                item['continue_from'] = dict(from_job='j000000000000')
            resolved = self._carry(state['screenplay'], state['screenplay']['shots'][shot['index'] - 1],
                                   self._current(state['screenplay']), item, continues=shot['continues'])
            if resolved['references']:
                item['media'] = dict(references=self._own(item) + deepcopy(resolved['references']))
            estimate, revision = generation_estimate(self.jobs.port, spec.normalize(item, port=self.jobs.port))
            return dict(estimate, revision=revision)
        except Exception:  # Timing is optional; a forecast failure must not reject a film or job.
            return dict(seconds=None, basis=None, reason='unavailable')

    def _shape(self, state, only=None):
        """Size and length of what a confirmation asks to make: the first shot's canvas, every shot's seconds added up."""
        try:
            rows = []
            for shot in state['shots']:
                take = next((t for s, t in self._takes(state) if s is shot and not t['stale'] and t['state'] != 'cancelled'), None)
                if take is None or only not in (None, shot['id']):
                    continue
                item = deepcopy(take['spec'])
                if shot['continues']:
                    item['continue_from'] = dict(from_job='j000000000000')
                rows.append(spec.normalize(item, port=self.jobs.port))
            if not rows:
                return {}
            return dict(width=rows[0]['width'], height=rows[0]['height'], seconds=round(sum(row['seconds'] for row in rows), 3))
        except Exception:  # The card is complete without it; a failure here must not reject a film.
            return {}

    def _own_score(self, play):
        """Whether the film's brand preset lays music over the whole film."""
        if not isinstance(play.get('brand'), str):
            return False
        try:
            from ..finish import brand
            return bool(brand(self.jobs.port.input_root, play['brand'])[1].get('music'))
        except Exception:  # noqa: BLE001 - an unknown or unreadable preset finishes without music
            return False

    def _join_estimate(self, state, previous=None):
        """Use only successful local joins with the same input geometry and transition."""
        shapes = []
        for shot in state['shots']:
            take = production._chosen(shot) or next((t for s, t in self._takes(state)
                if s is shot and not t['stale'] and t['state'] != 'cancelled' and not t['cancel_requested']), None)
            if take is None:
                return dict(seconds=None, basis=None, reason='no_matching_estimate')
            item = deepcopy(take['spec'])
            item.pop('continue_from', None)
            normalized = spec.normalize(item, port=self.jobs.port)
            shapes.append([normalized[k] for k in ('width', 'height', 'frames')])
        current = next((j for j in state['joins'] if j['ref'] == state['current_join']), None)
        transition = current['transition'] if current else state['screenplay'].get('transition', 'cut')
        seconds = state['screenplay'].get('transition_seconds', .5)
        look = current.get('look', 'none') if current else state['screenplay'].get('look', 'none')
        signature = dict(shapes=shapes, transition=transition, transition_seconds=seconds, look=look)
        if previous and previous.get('signature') == signature and previous.get('ref') == state['current_join']:
            return previous
        samples = []
        for row in self.jobs.rows():
            if row['kind'] != 'assemble' or row['status'] != 'succeeded':
                continue
            saved = row['spec']
            if saved.get('transition', 'cut') != transition or saved.get('width') or saved.get('height'):
                continue
            if (saved.get('look') or 'none') != look:   # a look grades every frame, which takes longer
                continue
            if saved.get('audio', True) is not True or (
                    transition != 'cut' and saved.get('transition_seconds', .5) != seconds):
                continue
            if any(set(clip) != {'from_job'} for clip in saved['clips']):
                continue
            inputs = [self.jobs.jobs.get(c.get('from_job'), {}).get('spec', {}) for c in saved['clips']]
            if [[s.get(k) for k in ('width', 'height', 'frames')] for s in inputs] != shapes:
                continue
            start, end = row.get('started_at'), row.get('finished_at')
            if (type(start) in (int, float) and type(end) in (int, float)
                    and math.isfinite(end - start) and end > start):
                samples.append(end - start)
        return dict(signature=signature, ref=state['current_join'], seconds=median(samples) if samples else None,
                    basis='matching_local_joins' if samples else None,
                    **({} if samples else {'reason': 'no_matching_estimate'}))

    def _prepare_estimates(self, record):
        """Save planned takes before replying; final material is frozen before Jobs.submit."""
        estimates = record.setdefault('estimates', {})
        for shot, take in self._takes(record['state']):
            if take['job'] and take['job'] not in estimates:
                estimates[take['job']] = self._take_estimate(record['state'], shot, take)
        # A choice or changed screenplay can change the inputs to the final join.
        previous = record.get('join_estimate', {})
        try:
            record['join_estimate'] = self._join_estimate(record['state'], previous)
        except Exception:  # Optional forecasts cannot make an otherwise valid operation fail.
            record['join_estimate'] = dict(seconds=None, basis=None, reason='unavailable')

    def _elapsed(self, state):
        def stamp(value):
            return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
        ended = next((d['at'] for d in reversed(state['decisions'])
                      if d['action'] == state['status']), state['updated_at'])
        end = stamp(ended) if state['status'] in ('finished', 'cancelled') else self.jobs.clock()
        paused, stopped = None, 0.
        for decision in state['decisions']:
            if decision['action'] not in ('paused', 'resumed', 'cancelled'):
                continue
            at = min(end, stamp(decision['at']))
            if decision['action'] == 'paused' and paused is None:
                paused = at
            elif decision['action'] in ('resumed', 'cancelled') and paused is not None:
                stopped += max(0., at - paused)
                paused = None
        if paused is not None:
            stopped += max(0., end - paused)
        return round(max(0., end - stamp(state['created_at']) - stopped), 3)

    def _progress(self, record):
        state = record['state']
        children = self._jobs(state['id'])
        completed, running, fractions, estimates = 0, [], [], []
        def fraction(row, status):
            if status in ('succeeded', 'failed', 'interrupted'):
                return 1.
            value = (self.jobs.progress(row) or {}).get('fraction') if row and status == 'running' else None
            return min(1., max(0., value)) if type(value) in (int, float) and math.isfinite(value) else 0.
        waiting = set()  # built-in shots whose first live take is still going: the others are withdrawn once it is chosen
        for shot, take in self._takes(state):
            child = children.get(take['job'])
            status = child['status'] if child and take['state'] != 'paused' else take['state']
            if take['stale'] or status == 'cancelled' or (take['cancel_requested'] and status != 'succeeded'):
                continue
            if state['director'] == 'builtin':
                if shot['id'] in waiting:
                    continue
                if status not in ('succeeded', 'failed', 'interrupted'):
                    waiting.add(shot['id'])
            part = fraction(child, status)
            completed += status in ('succeeded', 'failed', 'interrupted')
            fractions.append(part)
            estimates.append(record.get('estimates', {}).get(take['job'], {}).get('seconds'))
            if status == 'running':
                running.append(dict(shot=shot['id'], take=take['take'], fraction=part))
        current = next((j for j in state['joins'] if j['ref'] == state['current_join']), None)
        child = children.get(state['current_join'])
        joined = bool(current and (child['status'] if child else current['state']) == 'succeeded')
        join_fraction = fraction(child, child['status'] if child else current['state']) if current else 0.
        fractions.append(join_fraction)
        estimates.append(record.get('join_estimate', {}).get('seconds'))
        known = all(type(e) in (int, float) and math.isfinite(e) and e > 0 for e in estimates)
        total = sum(estimates) if known else None
        overall = sum(e * f for e, f in zip(estimates, fractions)) / total if known else sum(fractions) / len(fractions)
        remaining = sum(e * (1. - f) for e, f in zip(estimates, fractions)) if known else None
        if state['status'] == 'finished':
            overall, remaining = 1., 0. if known else None
        return dict(takes=dict(completed=completed, total=len(fractions) - 1),
                    shots=dict(completed=sum(production._chosen(s) is not None for s in state['shots']),
                               total=len(state['shots'])), running=running,
                    join=dict(completed=joined, fraction=join_fraction), fraction=overall,
                    elapsed_seconds=self._elapsed(state), estimate_seconds=total, remaining_seconds=remaining)

    @staticmethod
    def _elapsed_budget(progress):
        if progress['estimate_seconds'] is not None and progress['elapsed_seconds'] > 1.5 * progress['estimate_seconds']:
            return dict(reason='elapsed', elapsed_seconds=progress['elapsed_seconds'],
                        estimate_seconds=progress['estimate_seconds'])
        return None

    def _cards(self, play):
        """The current cards of a new film; every characters.<key>.card must be in the library. Hold the lock."""
        cards = self._current(play)
        rows = [schema.diagnostic('/screenplay/characters/?/card', 'a card ID listed by GET /freevideo/agent/v1/cast',
                                  identity) for identity, card in sorted(cards.items()) if card is None]
        if rows:
            raise ProductionFailure(production.ProductionError('invalid_screenplay',
                'A character names a card that is not in the cast library.', problems=rows, details={'problems': rows}))
        return cards

    def _preflight(self, before, draft):
        """Run the next advance on a copy: a failure, or a new generation over the limit, rejects the whole operation."""
        preview = deepcopy(draft)
        _domain(production.advance, preview['state'], self._children(preview), now=iso(self.jobs.clock()))
        for old, new in zip(before['state']['shots'] if before else [], preview['state']['shots']):
            if self._generations(new) > MAX_GENERATION and self._generations(new) > self._generations(old):
                raise JobError('reshoot_limit', 'Too many generations')
        if self._count(preview) > max(child_limit(preview['state']), self._count(before) if before else 0):
            raise JobError('production_limit', 'Too many child jobs')

    @staticmethod
    def _generations(shot):
        # Reconnects waiting for a pause to end already own their next generation.
        return shot['generation'] + sum(1 for group in shot['pending'] if group and group[0]['job'] is None)
