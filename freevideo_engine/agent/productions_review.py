"""Take checks, spare cleanup and review media."""

from copy import deepcopy
import logging
import math
from pathlib import Path
import tempfile
import threading
import time
from . import production, schema, spec, take_qa
from .jobs import JobError

from .productions_support import (
    _domain, _LOGGER_NAME, DEFAULT_MASTER, MASTERS, SHEET_LEAST, SHEET_MOST, spare_days, written_lines,
)


class _ReviewMixin:

    def _clear_spares(self, identity):
        """Delete the takes a finished film does not use, SPARE_DAYS after it was last finished (Jason, 6 Dec 2026: the
        lower-scoring takes should not keep taking up space). Kept: each shot's chosen take and every take any join of
        the film used (whole or in pieces). The wait leaves time to pick another take or reshoot in Change the film; a
        new join starts the wait again. FREEVIDEO_SPARE_DAYS sets the days, 'off' never clears."""
        record = self._record(identity)
        state = record['state']
        days = spare_days()
        if days is None or state['status'] != 'finished' or not state['outputs']:
            return
        play = state['screenplay']
        join = state['outputs'][-1]['job']
        brand, master = play.get('brand'), MASTERS.get(play.get('master', DEFAULT_MASTER))
        if (isinstance(brand, str) and brand and join not in (record.get('branded') or {})) \
                or (master and join not in (record.get('mastered') or {})) or self._branding or self._mastering:
            return   # not finished yet: the end card and master read the chosen takes
        mark = record.get('spares_since') or {}
        if mark.get('join') != join:
            with self.changed:
                if identity not in self.records:
                    return
                draft = deepcopy(self._record(identity))
                draft['spares_since'] = dict(join=join, at=time.time())
                self._save(draft)
            return
        if time.time() - mark['at'] < days * 86400:
            return
        kept = {t['job'] for s in state['shots'] for t in s['takes'] if t.get('take') == s.get('chosen')}
        for row in state['joins']:
            kept.update(row.get('takes') or ())
            for pieces in (row.get('pieces') or {}).values():
                kept.update(piece.get('job') for piece in pieces or () if isinstance(piece, dict))
        cleared, refused = record.get('spares_cleared') or {}, record.get('spares_kept') or {}
        spare = [(t['job'], t['library_id']) for s in state['shots'] for t in s['takes']
                 if t.get('library_id') and t['job'] not in kept and t['job'] not in cleared and t['job'] not in refused]
        if not spare or identity in self._clearing:
            return
        self._clearing.add(identity)
        threading.Thread(target=self._clear_run, daemon=True, name='clear-' + identity, args=(identity, spare)).start()

    def _clear_run(self, identity, spare):
        from ..comfy_library import delete_video
        done, kept_back, freed = {}, {}, 0
        for job, library in spare:
            try:
                freed += delete_video(self.jobs.port.output_root, library).get('freed_bytes') or 0
                done[job] = time.time()
            except Exception as error:  # noqa: BLE001 - one try: a take in use or with other files in it stays
                kept_back[job] = (getattr(error, 'reason', None) or type(error).__name__)[:60]
        with self.changed:
            self._clearing.discard(identity)
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft['spares_cleared'] = dict(draft.get('spares_cleared') or {}, **done)
            draft['spares_kept'] = dict(draft.get('spares_kept') or {}, **kept_back)
            self._bump(draft)
            self._save(draft)
        if not done:
            return
        self._noted(identity, dict(action='finish', shot=None, reason=(
            'Cleared %d spare take%s the film does not use (%.0f MB).' % (len(done), '' if len(done) == 1 else 's',
                                                                          freed / 1e6))[:400]))

    def _inspect_takes(self, identity):
        """Start the picture and sound check of each finished take that has none; it runs off the lock.

        Only the built-in director reads the result, so films run by an agent are left alone.
        """
        record = self._record(identity)
        if record['state']['director'] != 'builtin':
            return
        for shot in record['state']['shots']:
            for take in shot['takes']:
                job = take['job']
                if (take['state'] != 'succeeded' or take['stale']
                        or job in record.get('qa', {}) or (identity, job) in self._inspecting):
                    continue
                if not take['library_id']:
                    # Nothing to open: pass it as unchecked, or the judge would wait on it forever.
                    draft = deepcopy(self._record(identity))
                    draft.setdefault('qa', {})[job] = dict(error='NoVideo', problems=[], notes=[], ok=True)
                    self._bump(draft)
                    self._save(draft)
                    continue
                self._inspecting.add((identity, job))
                lines = written_lines(record['state'], shot['id'])
                made = take.get('spec') or {}
                prompt = made.get('prompt')
                # A prompt that is not text (taken from another job) says nothing about its cuts.
                planned = [t for t in spec.cut_times(prompt) if t > 0] if isinstance(prompt, str) else None
                given = made.get('media') or {}
                threading.Thread(target=self._inspect, daemon=True, args=(
                    identity, job, take['library_id'], shot.get('seconds'), lines, planned,
                    self._frame_file(given.get('first')), self._frame_file(given.get('last')))).start()

    def _frame_file(self, item):
        """The file of a given frame image that sits in the input folder, else None (other sources are not checked)."""
        name = item.get('file') if isinstance(item, dict) else None
        if not isinstance(name, str):
            return None
        try:
            return self.jobs.port.input_path(name)
        except (OSError, ValueError, TypeError):
            return None

    def _inspect(self, identity, job, library, seconds, lines, planned=None, first=None, last=None):
        try:
            with self.jobs.cpu:
                try:
                    # An opening jump (the first frames flash or blend before the take settles) shows at every cut of a
                    # film, so it is cut away before the take is checked; the original stays beside it. Two-person takes
                    # already had this; one-person takes joined with it left in.
                    from ..report_card import trim_film_take
                    trim_film_take(self.jobs.port.output_root, self.jobs.port.input_root, library)
                except Exception as error:  # noqa: BLE001 - an untrimmed take is still a take
                    logging.getLogger(_LOGGER_NAME).warning('A film take was not trimmed (%s)', type(error).__name__)
                if lines:
                    try:
                        # Off unless FREEVIDEO_FILM_SYNC_MATCH is set (report_card.film_sync_match): a voice measured
                        # clearly off the lips is moved onto them, so a good take is not lost to a short delay.
                        from ..report_card import sync_film_take
                        sync_film_take(self.jobs.port.output_root, self.jobs.port.input_root, library)
                    except Exception as error:  # noqa: BLE001 - the take is judged as it is
                        logging.getLogger(_LOGGER_NAME).warning('A film take kept its lip sync (%s)', type(error).__name__)
                if not lines:
                    try:
                        # A shot with no lines that came out talking has the voice taken out of its sound (the models
                        # talk whatever the prompt says); the check below then hears whether any talking is left.
                        from ..report_card import hush_film_take
                        hush_film_take(self.jobs.port.output_root, self.jobs.port.input_root, library)
                    except Exception as error:  # noqa: BLE001 - the take is judged as it is
                        logging.getLogger(_LOGGER_NAME).warning('A film take kept its talking (%s)', type(error).__name__)
                result = take_qa.check(self.jobs.port.library_video(library), seconds=seconds,
                                       lines=lines, transcribe=self.transcribe, planned=planned, first=first, last=last)
                try:
                    # Report Card (fork addition): faces under the card's bar, walking back or a return to the
                    # opening shot fail the take, so the judge picks among the rest or reshoots once.
                    from ..report_card import for_take
                    problems, notes = for_take(self.jobs.port.output_root, self.jobs.port.input_root, library,
                                               planned=planned, seen=result.get('cuts'))
                    result = dict(result, problems=result['problems'] + problems, notes=result['notes'] + notes,
                                  ok=result['ok'] and not problems)
                except Exception as error:  # noqa: BLE001 - the Report Card is extra evidence, never a blocker
                    logging.getLogger(_LOGGER_NAME).warning('Report Card not added to a take check (%s)', error)
                    # Said on the take, so the film's summary can tell which shots went unchecked.
                    result = dict(result, notes=result['notes'] + ['Faces not checked: the Report Card could not run (%s)'
                                                                   % type(error).__name__])
        except Exception as error:  # noqa: BLE001 - a failed check must not block the film; the judge sees it as unchecked
            logging.getLogger(_LOGGER_NAME).warning('A take could not be checked (%s)', type(error).__name__)
            result = dict(error=type(error).__name__, problems=[], notes=[], ok=True)
        result = self._face_pass(library, result, planned)
        with self.changed:
            self._inspecting.discard((identity, job))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('qa', {})[job] = result
            self._bump(draft)
            self._save(draft)

    def _face_pass(self, library, result, planned):
        """A take that failed only because a face fell under the bar has those faces redrawn from the card photos
        (face_detail.film_pass, a few minutes a face on the GPU) and is checked again, so a take that is right but for
        the likeness is kept instead of reshot. Runs off the CPU lock; any failure leaves the check as it was."""
        face = getattr(self.jobs.port, 'face_pass', None)
        problems = result.get('problems') or []
        if (face is None or result.get('error') or not problems
                or not all("'s face " in str(p) and ', under ' in str(p) for p in problems)):
            return result
        from ..face_detail import film_switch
        if not film_switch():
            return result
        try:
            note = face(library)
            if not note:
                return result
            with self.jobs.cpu:
                from ..report_card import for_take
                again, notes = for_take(self.jobs.port.output_root, self.jobs.port.input_root, library,
                                        planned=planned, seen=result.get('cuts'))
            kept = [p for p in result['problems'] if "'s face " not in str(p)]
            faces = [n for n in result['notes'] if "'s face " not in str(n)]
            return dict(result, problems=kept + again, notes=faces + notes + [note], ok=not (kept + again))
        except Exception as error:  # noqa: BLE001 - the take is judged as filmed
            logging.getLogger(_LOGGER_NAME).warning('The face pass did not run on a take (%s)', error)
            return dict(result, notes=result['notes'] + ['Face pass could not run (%s)' % type(error).__name__])


    def sheet(self, identity, shot, *, frames=None):
        """Return bytes in process; HTTP converts these to inline image content.

        Without a count each take shows one frame per second: H3 may caption a spoken line for only a
        second or so, which a sparser sheet steps over.
        """
        from . import media
        if frames is not None:
            schema.validate(schema.drama_schema('sheet'), dict(frames=frames))
        with self.changed:
            record = self._record(identity)
            row = _domain(production._shot, record['state'], shot)
            takes = [(t['take'], t['library_id'], t.get('seconds')) for t in row['takes']
                     if t['state'] == 'succeeded' and not t['stale']]
            parent = production._parent(record['state'], row)
            previous = parent['library_id'] if parent else None
        result = dict(takes=[], previous=None)
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.jobs.cpu, tempfile.TemporaryDirectory(dir=self.directory) as folder:
            for number, library, seconds in takes:
                if not library:
                    raise JobError('no_video', 'Take has no saved video')
                output = Path(folder) / ('take-%d.jpg' % number)  # media never overwrites a finished file
                count = frames or min(SHEET_MOST, max(SHEET_LEAST, math.ceil(seconds or 0)))
                media.contact_sheet(self.jobs.port.library_video(library), output, count=count, columns=min(4, count))
                result['takes'].append(dict(take=number, image=output.read_bytes()))
            if previous:
                output = Path(folder) / 'previous.png'
                self.jobs.port.extract_frame(self.jobs.port.library_video(previous), output, 'last')
                result['previous'] = output.read_bytes()
        return result

    def segments(self, identity, shot):
        """The picture cuts of each usable take of a shot, with each part checked: what the director needs to
        take the best part of every cut from different takes."""
        from . import cut_pick
        with self.changed:
            record = self._record(identity)
            row = _domain(production._shot, record['state'], shot)
            takes = [(t['take'], t['library_id'], t.get('seconds'), spec.cut_times((t.get('spec') or {}).get('prompt')),
                      (record.get('qa') or {}).get(t['job'])) for t in row['takes']
                     if t['state'] == 'succeeded' and not t['stale']]
        result = []
        with self.jobs.cpu:
            for number, library, seconds, expected, qa in takes:
                if not library or not (qa or {}).get('ok', False):
                    continue
                path = self.jobs.port.library_video(library)
                wanted = [t for t in expected if t > 0]
                if not wanted:
                    continue  # no numbered cuts in the prompt: this take is only ever used whole
                cuts = cut_pick.detect_cuts(path, wanted)
                if None in cuts:
                    continue  # A cut the prompt asks for is not in this take: its parts cannot be matched to the others.
                total = float(seconds) if seconds else None
                if total is None:
                    continue
                bounds = [0.0] + cuts + [total]
                checks = [cut_pick.segment_qa(path, bounds[i], bounds[i + 1])['ok'] for i in range(len(bounds) - 1)]
                result.append(dict(take=number, path=str(path), cuts=cuts, seconds=total, qa=checks))
        return result

    def segments_view(self, identity, shot):
        """What an agent needs to take the best part of every cut from different takes: for each usable take its
        cuts, length and the check of each part, and how every join between two takes would sound at each cut.
        Parts and joins use take numbers; finish takes {shot: [{take, start, end}]} (or choose takes pieces)."""
        from . import cut_pick
        rows = self.segments(identity, shot)
        takes = [dict(take=r['take'], cuts=r['cuts'], seconds=r['seconds'], parts_ok=r['qa']) for r in rows]
        joins = []
        with self.jobs.cpu:
            for a in rows:
                for b in rows:
                    if a['take'] == b['take'] or len(a['cuts']) != len(b['cuts']):
                        continue
                    for k, (end, start) in enumerate(zip(a['cuts'], b['cuts'])):
                        try:
                            heard = cut_pick.seam(a['path'], end, b['path'], start)
                        except Exception:  # noqa: BLE001 - an unreadable sound is no join to recommend
                            continue
                        joins.append(dict(cut=k + 1, out_of=a['take'], into=b['take'], penalty=heard['penalty'],
                                          in_speech=heard['in_speech'], level_step_db=heard['level_db']))
        return dict(shot=shot, takes=takes, joins=joins,
                    rule='A join is not allowed inside speech (in_speech) and a part with parts_ok false is not used.')
