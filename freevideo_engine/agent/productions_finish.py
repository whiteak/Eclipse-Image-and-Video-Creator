"""Scoring, branding, mastering and editor delivery."""

from copy import deepcopy
import hashlib
import logging
from pathlib import Path
import threading
import time
from . import production
from .jobs import JobError

from .productions_support import (
    _LOGGER_NAME, DEFAULT_MASTER, laid_ids, MASTER_UPSCALERS, MASTER_WAIT, MASTERS, SCORE_EXTRA, score_words,
)


def card_choices(play):
    """The film's own captions and end card choices for finish_take: caption style, end card motion, app line, and
    the script's spoken lines (so the captions use its wording). Only what the screenplay sets."""
    found = {}
    for key, name in (('caption_style', 'captions'), ('end_card_motion', 'reveal'), ('app_line', 'app_line')):
        if isinstance(play.get(key), str):
            found[name] = play[key]
    if found.get('captions') not in (None, 'off'):
        found['lines'] = [line['line'] for shot in play.get('shots') or () if isinstance(shot, dict)
                          for line in (shot.get('lines') if isinstance(shot.get('lines'), list) else ())
                          if isinstance(line, dict) and isinstance(line.get('line'), str)]
    return found


class _FinishMixin:

    def _sound(self, identity):
        """With screenplay.finish_sound: the editor's own sound finish (sound.run_finish_sound: dialogue evened, the
        score under speech, -18 LUFS with a -1 dBTP ceiling, room tone in digital silence) on the film's editor project,
        then an export of it as the mixed copy. Before (11 Dec 2026) films never used it: every cut changed room sound
        and voice level together. One try per joined film, kept in the record (sounded) so a restart does not repeat it;
        the plain join stays as it is. A film with a brand gets no score here: its end card brings its own."""
        record = self._record(identity)
        play = record['state']['screenplay']
        if play.get('finish_sound') is not True:
            return
        for output in record['state']['outputs'][-1:]:   # only the latest cut (see _brand)
            join = output['job']
            step = (record.get('sounded') or {}).get(join) or {}
            if step.get('done') or not output.get('library_id'):
                continue
            project = ((record.get('projects') or {}).get(join) or {}).get('id')
            if not project:
                if ((record.get('projects') or {}).get(join) or {}).get('done'):
                    self._sounded(identity, join, dict(done=True, library_id=None, error='no editor project'))
                continue
            try:
                if not step:
                    value = dict(revision=self.jobs.projects.get(project)['project']['revision'])
                    words = score_words(play)
                    if words and not (isinstance(play.get('brand'), str) and play['brand']):
                        value['music'] = dict(caption=words)
                    job = self.jobs.projects.finish_sound(project, value, jobs=self.jobs)['job']['id']
                    self._sounded(identity, join, dict(stage='sound', job=job))
                    continue
                row = self.jobs.get(step['job'])
                if row['status'] not in ('succeeded', 'failed', 'cancelled', 'interrupted'):
                    continue
                if row['status'] != 'succeeded':
                    raise RuntimeError('%s %s' % (step['stage'], row['status']))
                if step['stage'] == 'sound':
                    value = dict(revision=self.jobs.projects.get(project)['project']['revision'])
                    job = self.jobs.projects.export(project, value, jobs=self.jobs)['job']['id']
                    self._sounded(identity, join, dict(stage='export', job=job))
                    continue
                library = (row.get('result') or {}).get('library_id')
                self._sounded(identity, join, dict(done=True, library_id=library))
                threading.Thread(target=self._noted, daemon=True, name='film-sound-' + identity, args=(
                    identity, dict(action='finish', shot=None, reason='Finished the film\'s sound (even dialogue, steady room sound, score under speech).'))).start()
            except Exception as error:  # noqa: BLE001 - the plain join is there either way
                logging.getLogger(_LOGGER_NAME).warning('A film\'s sound was not finished (%s)', type(error).__name__)
                self._sounded(identity, join, dict(done=True, library_id=None, error=str(error)[:200] or type(error).__name__))
                threading.Thread(target=self._noted, daemon=True, name='film-sound-' + identity, args=(
                    identity, dict(action='finish', shot=None, reason='The film\'s sound could not be finished; the plain join is ready.'))).start()

    def _sounded(self, identity, join, value):
        with self.changed:
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('sounded', {})[join] = value
            self._bump(draft)
            self._save(draft)

    def _mixed(self, record, join):
        """(waiting, library id of the mixed copy or None): waiting while a film that asked for its sound finished has
        not got it yet, so the end card and master start from the mixed copy."""
        if record['state']['screenplay'].get('finish_sound') is not True:
            return False, None
        step = (record.get('sounded') or {}).get(join) or {}
        return not step.get('done'), step.get('library_id')

    def _brand(self, identity):
        """Finish every joined film with its screenplay's brand preset (end card, look, sound), off the lock.

        The film asked for it once (screenplay.brand), so nobody has to open the film and finish it by hand. One try
        per joined film: the MP4 without the card stays either way."""
        record = self._record(identity)
        name = record['state']['screenplay'].get('brand')
        if not isinstance(name, str) or not name:
            return
        words = score_words(record['state']['screenplay'])
        # Only the latest cut: a cut joined again (another take chosen) would otherwise score, card and master the cut it
        # replaces too, while the new one waits (6 Dec 2026).
        for output in record['state']['outputs'][-1:]:
            join = output['job']
            if join in (record.get('branded') or {}) or (identity, join) in self._branding or not output.get('library_id'):
                continue
            waiting, mixed = self._mixed(record, join)
            if waiting:
                continue      # the sound finish first: the end card goes on the mixed copy
            score = (record.get('scored') or {}).get(join)
            if words and score is None:
                # The film's own score is composed first, then played under the film in place of the preset's music.
                if not self._scoring:   # one score at a time across every film
                    self._scoring.add((identity, join))
                    threading.Thread(target=self._score_run, daemon=True, name='score-' + identity,
                                     args=(identity, join, output['library_id'], words)).start()
                continue
            self._branding.add((identity, join))
            threading.Thread(target=self._brand_run, daemon=True, name='brand-' + identity,
                             args=(identity, join, mixed or output['library_id'], name, (score or {}).get('audio'),
                                   card_choices(record['state']['screenplay']))).start()

    def _score_run(self, identity, join, library, words):
        """Compose the film's own score (ACE-Step, MIT) as long as the film and its end card: <output>/finished/<film>-score.wav."""
        try:
            from ..report_card import take_folder
            from . import media
            from .music import _compose
            from ..music import service
            video = take_folder(self.jobs.port.output_root, library) / 'video.mp4'
            seconds = float(media.inspect(video).get('seconds') or 0) + SCORE_EXTRA
            if seconds > service.MAX_SECONDS:
                raise ValueError('the film is longer than the music model can score in one piece')
            out = Path(self.jobs.port.output_root) / 'finished' / ('%s-score.wav' % str(library).replace('/', '-'))
            out.parent.mkdir(parents=True, exist_ok=True)
            row = {'spec': {'caption': words}}
            seed = int(hashlib.sha256(join.encode()).hexdigest()[:8], 16)
            _compose(self.jobs, row, service, out, round(seconds * 24), seed, (), lambda name, fraction=None: None, 2.)
            saved = dict(done=True, audio=str(out), words=words)
            note = 'Composed the film\'s own score (%s).' % words[:120]
        except Exception as error:  # noqa: BLE001 - the end card goes on with the preset's own music
            logging.getLogger(_LOGGER_NAME).warning('A film score was not composed (%s)', type(error).__name__)
            saved = dict(done=True, audio=None, error=str(error)[:200] or type(error).__name__)
            note = 'The film\'s score could not be composed (%s); the end card uses the brand music.' % saved['error']
        with self.changed:
            self._scoring.discard((identity, join))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('scored', {})[join] = saved
            self._bump(draft)
            self._save(draft)
        self._noted(identity, dict(action='finish', shot=None, reason=note[:400]))

    def _brand_run(self, identity, join, library, name, music=None, choices=None):
        try:
            from ..finish import finish_take
            with self.jobs.cpu:
                made = finish_take(self.jobs.port.output_root, self.jobs.port.input_root, library, name,
                                   **({'music': music} if music else {}), **(choices or {}))
            saved = dict(done=True, video=made['video'], card_start=made.get('card_start'))
            words = 'Finished with the %s end card: %s' % (name, made['video'])
        except Exception as error:  # noqa: BLE001 - the joined film is there either way
            logging.getLogger(_LOGGER_NAME).warning('A film was not finished with its brand (%s)', type(error).__name__)
            saved = dict(done=True, video=None, error=str(error)[:200] or type(error).__name__)
            words = 'The %s end card could not be added (%s). The film without it is ready.' % (name, saved['error'])
        with self.changed:
            self._branding.discard((identity, join))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('branded', {})[join] = saved
            self._bump(draft)
            self._save(draft)
        self._noted(identity, dict(action='finish', shot=None, reason=words[:400]))

    def _master(self, identity):
        """Make every joined film's master copy, larger frame by frame (MASTERS), off the lock: from the copy with the end
        card when the film has a brand (once that copy exists), else from the join. One try per joined film; the
        smaller film stays either way."""
        record = self._record(identity)
        play = record['state']['screenplay']
        long_side = MASTERS.get(play.get('master', DEFAULT_MASTER))
        if not long_side:
            return
        if not record.get('master_from'):
            # A film seen for the first time: cuts joined before master copies existed are left as they are. At the first
            # start with this feature every old film began a master at once (35 films, 140 upscale processes, the PC out
            # of memory, 6 Dec 2026); only cuts joined from now on get one.
            with self.changed:
                if identity not in self.records:
                    return
                draft = deepcopy(self._record(identity))
                # The first-sight test once read 'mastered is None', which missed films an earlier start had already
                # touched (some got an error entry), so it is its own mark now; masters already made are kept.
                kept = draft.get('mastered') or {}
                draft['mastered'] = {o['job']: kept[o['job']] if (kept.get(o['job']) or {}).get('video')
                                     else dict(done=True, video=None, skipped='joined before master copies')
                                     for o in draft['state']['outputs']}
                draft['master_from'] = time.time()
                self._save(draft)
            return
        if self._mastering:
            return   # one master at a time across every film; the next one starts on a later look
        branded, brand = record.get('branded') or {}, play.get('brand')
        for output in record['state']['outputs'][-1:]:   # only the latest cut (see _brand)
            join = output['job']
            if join in (record.get('mastered') or {}) or not output.get('library_id'):
                continue
            if isinstance(brand, str) and brand and join not in branded:
                continue   # the end card first, so the master carries it
            waiting, mixed = self._mixed(record, join)
            if waiting:
                continue   # the sound finish first, so the master carries it
            source = (branded.get(join) or {}).get('video')
            if not source and mixed:
                from ..report_card import take_folder
                source = str(take_folder(self.jobs.port.output_root, mixed) / 'video.mp4')
            self._mastering.add((identity, join))
            threading.Thread(target=self._master_run, daemon=True, name='master-' + identity,
                             args=(identity, join, output['library_id'], source, long_side,
                                   MASTER_UPSCALERS.get(play.get('master', DEFAULT_MASTER)))).start()
            return

    def _notify(self, identity):
        """A phone notice (keeping.notify, only when the user set an address) once a joined film is fully ready (its end
        card and master copy done) and once each time it stops and needs a look. Films already there when this first
        runs are marked as told, so an update sends nothing about old films."""
        from .. import keeping
        record = self._record(identity)
        play, told = record['state']['screenplay'], record.get('notified')
        brand, master = play.get('brand'), MASTERS.get(play.get('master', DEFAULT_MASTER))
        ready = [o['job'] for o in record['state']['outputs']
                 if not (isinstance(brand, str) and brand and o['job'] not in (record.get('branded') or {}))
                 and not (master and o['job'] not in (record.get('mastered') or {}))]
        stall = record.get('stalled')
        stop = ('stopped:' + str((stall or {}).get('code') or (stall or {}).get('message') or 'stalled'))[:80] if stall else None
        keys = ready + ([stop] if stop else [])
        if told is None:
            fresh = {}
        else:
            fresh = {key: True for key in keys if key not in told}
            if not fresh:
                return
            title = record['state'].get('title') or play.get('title') or 'Your film'
            for key in fresh:
                keeping.notify('Eclipse', ('%s has stopped and needs a look.' % title) if key == stop
                               else ('%s is ready.' % title))
        with self.changed:
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft['notified'] = dict(draft.get('notified') or {}, **({key: True for key in keys} if told is None else fresh))
            self._save(draft)

    def _gpu_busy(self):
        port = self.jobs.port
        return any(getattr(thing, name, lambda: False)() for thing, name in (
            (self.jobs, 'runner_busy'), (port, 'queue_busy'), (port, 'image_busy'), (port, 'vlm_busy')))

    def _master_run(self, identity, join, library, source, long_side, upscaler=None):
        from ..report_card import take_folder
        label = '4k' if long_side >= 3840 else '%dp' % round(long_side * 9 / 16)
        if upscaler:
            label += '-quick'
        try:
            video = Path(source) if source else take_folder(self.jobs.port.output_root, library) / 'video.mp4'
            out = Path(self.jobs.port.output_root) / 'finished' / ('%s-%s.mp4' % (
                video.stem if source else str(library).replace('/', '-'), label))
            out.parent.mkdir(parents=True, exist_ok=True)
            waited = 0.
            while self._gpu_busy() and waited < MASTER_WAIT and not self._closed.is_set():
                time.sleep(15)
                waited += 15
            if self._gpu_busy():
                raise RuntimeError('the graphics card stayed busy')
            from ..comfy_bridge import upscale_file

            def closing():
                if self._closed.is_set():
                    raise InterruptedError('Eclipse is closing')
            made = upscale_file(video, out, long_side=long_side, interrupted=closing,
                                **({'upscaler': upscaler} if upscaler else {}))
            saved = dict(done=True, video=str(out), size='%dx%d' % (made['width'], made['height']), seconds=made.get('seconds'))
            words = 'Master copy made at %s: %s' % (saved['size'], out)
            if made.get('fallback_reason') and not upscaler:
                # Kandinsky could not run, so a fallback made it: softer, and said so instead of passing unnoticed.
                saved['fallback'] = str(made['fallback_reason'])[:200]
                words += ('. Made with the fallback upscaler, which looks softer, because Kandinsky Video SR could '
                          'not run (%s).' % saved['fallback'])
            words += self._master_shimmer(out, video, saved)
        except Exception as error:  # noqa: BLE001 - the film is there either way
            if type(error).__name__ == 'NotUpscalable':
                saved = dict(done=True, video=None, skipped='already this size or larger')
                words = 'No master copy was needed: the film is already %s or larger.' % label
            else:
                logging.getLogger(_LOGGER_NAME).warning('A film master was not made (%s)', type(error).__name__)
                saved = dict(done=True, video=None, error=str(error)[:200] or type(error).__name__)
                words = 'The %s master could not be made (%s). The film itself is ready.' % (label, saved['error'])
        with self.changed:
            self._mastering.discard((identity, join))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('mastered', {})[join] = saved
            self._bump(draft)
            self._save(draft)
        self._noted(identity, dict(action='finish', shot=None, reason=words[:400]))

    @staticmethod
    def _master_shimmer(master, source, saved):
        """11 Dec 2026 (spec 12, the part kept): single upscaled takes got the shimmer check, film masters never did,
        though a master is what gets sold. Same measure, against the file it was made from; advice only, nothing is
        redone. Returns the words to add to the master's note."""
        from ..report_card import shimmer
        try:
            extra = shimmer.added(master, source)
        except Exception as error:  # noqa: BLE001 - the master is made either way
            return '. Shimmer not checked (%s).' % type(error).__name__
        found = shimmer.flags(extra)
        if not found:
            return ''
        saved['shimmer'] = dict(worst=round(max(extra.values()), 3), first=found[0]['t'])
        return ('. Fine detail crawls in the master from %.1f s; the 1080p master or the film itself may look better.'
                % found[0]['t'])

    def _film_look(self, identity, join, record):
        """With FREEVIDEO_FILM_LOOK: has the picture reader look at each shot's kept take once the film is joined (the
        graphics card is free then), so a wrong pose, an extra person or bad hands show in the film's report. Nothing is
        reshot. True while this is still to do or running; False when done, switched off or not available."""
        from ..report_card import film_look_on
        if not film_look_on() or join in (record.get('looked') or {}):
            return False
        if (identity, join) in self._looking:
            return True
        service = getattr(getattr(self.jobs.port, 'server', None), '_freevideo_prompt_vlm', None)
        kept = [(take['job'], take['library_id']) for shot in record['state']['shots'] for take in shot['takes']
                if take.get('take') == shot.get('chosen') and take.get('library_id')]
        if service is None or not kept:
            return False
        self._looking.add((identity, join))
        threading.Thread(target=self._film_look_run, daemon=True, name='film-look-' + identity,
                         args=(identity, join, service, kept)).start()
        return True

    def _film_look_run(self, identity, join, service, kept):
        from ..report_card import look_film_take
        found, failed = {}, None
        for job, library in kept:
            for attempt in range(40):      # the reader waits its turn behind a render or another reader job
                try:
                    found[job] = look_film_take(service, self.jobs.port.output_root, self.jobs.port.input_root, library)
                    break
                except ValueError as error:
                    if str(error) != 'busy' or attempt == 39:
                        failed = str(error)[:120]
                        break
                    time.sleep(15)
                except Exception as error:  # noqa: BLE001 - the film is finished either way
                    failed = type(error).__name__
                    break
            if failed:
                break
        with self.changed:
            self._looking.discard((identity, join))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            for job, answer in found.items():
                if answer and job in draft.get('qa', {}) and isinstance(draft['qa'][job], dict):
                    qa = draft['qa'][job]
                    qa['problems'] = list(qa.get('problems') or []) + answer[0]
                    qa['notes'] = list(qa.get('notes') or []) + answer[1]
            draft.setdefault('looked', {})[join] = dict(done=True, takes=len(found), **({'error': failed} if failed else {}))
            self._bump(draft)
            self._save(draft)
            self._film_report(identity)

    def _continuity(self, identity, join, record):
        """The continuity check (colour, brightness, cut to cut inside a scene, crossed line, eye-lines) on the kept takes
        in film order, once per joined film, off the lock (it runs the face checker). It never reshoots anything: it
        only goes in the film report (11 Dec 2026; before, it ran only when picked by hand in the library). True while it
        is still to do or running."""
        if join in (record.get('continuity') or {}):
            return False
        if (identity, join) in self._continuing:
            return True
        written = {s.get('id'): s for s in record['state']['screenplay'].get('shots') or () if isinstance(s, dict)}
        kept = [(take['library_id'], (written.get(shot['id']) or {}).get('scene'))
                for shot in record['state']['shots'] if shot['id'] in written and 'screen' not in written[shot['id']]
                and written[shot['id']].get('over') is None
                for take in shot['takes'] if take.get('take') == shot.get('chosen') and take.get('library_id')]
        if len(kept) < 2:
            return False
        self._continuing.add((identity, join))
        threading.Thread(target=self._continuity_run, daemon=True, name='film-continuity-' + identity,
                         args=(identity, join, kept)).start()
        return True

    def _continuity_run(self, identity, join, kept):
        from ..report_card.continuity import check
        try:
            found = check(self.jobs.port.output_root, self.jobs.port.input_root, [k for k, _ in kept],
                          scenes=[s if isinstance(s, str) else None for _, s in kept])
            saved = dict(done=True, flags=found.get('flags') or [], notes=found.get('notes') or [])
        except Exception as error:  # noqa: BLE001 - the film is finished either way
            saved = dict(done=True, flags=[], notes=['Continuity not checked: %s' % type(error).__name__])
        try:
            # One voice per character across the film (report_card.voices): each kept take's speaker vectors against
            # the character's first kept shot (each take is already checked against the card's voice clip). Advice only.
            from ..report_card import saved as saved_report
            from ..report_card.voices import film_lines
            shots = [('Shot %d' % number, (saved_report(self.jobs.port.output_root, library) or {}).get('voices') or {})
                     for number, (library, _) in enumerate(kept, 1)]
            saved['flags'] += [dict(check='voice', advice=True, text=line) for line in film_lines(shots, {})]
        except Exception:  # noqa: BLE001 - advice only
            pass
        with self.changed:
            self._continuing.discard((identity, join))
            if identity not in self.records:
                return
            draft = deepcopy(self._record(identity))
            draft.setdefault('continuity', {})[join] = saved
            self._bump(draft)
            self._save(draft)
            self._film_report(identity)

    def _film_report(self, identity):
        """Save film-report.html beside every joined film, once: each shot's kept take, its scores and what was not
        checked (film_report.py). A failure leaves the film as it is."""
        record = self._record(identity)
        for output in record['state']['outputs']:
            join = output['job']
            if join in (record.get('reports') or {}) or not output.get('library_id'):
                continue
            if self._film_look(identity, join, record):
                continue      # the kept takes are being read first; the report is written when that is done
            if self._continuity(identity, join, record):
                continue      # the continuity check first; the report is written when it is done
            try:
                from . import film_report
                view = self._view(record)
                folder = Path(self.jobs.port.library_video(output['library_id'])).parent
                path = folder / 'film-report.html'
                path.write_text(film_report.page(record['state'].get('title') or record['state'].get('id'), view['shots'],
                                                 (record.get('continuity') or {}).get(join)), encoding='utf-8')
                state, summary = film_report.verdict(film_report.rows(view['shots']))
                saved = dict(done=True, path=str(path), state=state, summary=summary)
            except Exception as error:  # noqa: BLE001 - the film is finished either way
                logging.getLogger(_LOGGER_NAME).warning('A film report was not saved (%s)', type(error).__name__)
                saved = dict(done=True, path=None)
            draft = deepcopy(self._record(identity))
            draft.setdefault('reports', {})[join] = saved
            self._bump(draft)
            self._save(draft)
            record = self._record(identity)
            if saved['path']:   # off the lock, as the end card's note is: the conversation has a lock of its own
                threading.Thread(target=self._noted, daemon=True, name='film-report-' + identity, args=(
                    identity, dict(action='finish', shot=None, reason=('Film report saved: %s' % saved['path'])[:400]))).start()

    def _projects(self, identity):
        """Open every finished film as an editing project too, cut at its shots; the MP4 stays as it was.

        One try per film: a computer whose editor cannot run (or any other failure) keeps only the MP4."""
        record = self._record(identity)
        for output in record['state']['outputs']:
            join = output['job']
            if (record.get('projects') or {}).get(join, {}).get('done') or not output.get('library_id'):
                continue
            try:
                project = self._project(record, output)
                saved = dict(id=project['id'], done=True)
            except Exception as error:  # noqa: BLE001 - the film is finished either way
                logging.getLogger(_LOGGER_NAME).warning('A finished film was not opened as a project (%s)',
                                                    getattr(error, 'code', type(error).__name__))
                saved = dict(id=None, done=True)
            draft = deepcopy(self._record(identity))
            draft.setdefault('projects', {})[join] = saved
            self._bump(draft)
            self._save(draft)
            record = self._record(identity)

    def _project(self, record, output):
        """Create (or find again by its key) the project of one output and cut it where each shot begins."""
        from .. import comfy_editor
        projects, state, join = self.jobs.projects, record['state'], output['job']
        source = 'work:' + output['library_id']
        info = comfy_editor.sources(projects.root, [source])[source]
        if info['missing'] or not info['frames']:
            raise JobError('source_missing', 'The finished film is not available.')
        name = (state.get('title') or '').strip() or state['id']
        project = projects.create(dict(project=dict(name=name, width=info['width'], height=info['height'])),
                                  ref='film:' + join)['project']
        def picture():
            return sorted((c for c in project['tracks'][0]['clips']), key=lambda c: c['start'])
        def edit(operations):
            return projects.operations(project['id'], dict(revision=project['revision'], operations=operations))['project']
        if not picture():
            project = edit([dict(op='insert', source=source, at=0)])
        shots = self._shot_frames(record, join, info['frames'])
        if len(picture()) == 1 and len(shots) > 1:
            clip = picture()[0]
            # From the last cut back: the left part keeps its id, so each cut still names the same clip.
            cuts = [f for f, _ in shots[1:] if clip['start'] < f < clip['start'] + clip['frames']]
            if cuts:
                project = edit([dict(op='split', clip_ids=[clip['id']], frame=f) for f in reversed(cuts)])
        notes = [dict(op='note', clip_ids=[c['id']], text=text)
                 for c, (_, text) in zip(picture(), shots) if text and not c.get('note')]
        if notes and len(picture()) == len(shots):
            project = edit(notes)
        return project

    def _shot_frames(self, record, join, frames):
        """[(first frame, note)] of each shot in the joined film, from the assembly's own clip list.

        A crossfade is cut in its middle. Without that list the film is one part with no note."""
        state = record['state']
        saved = next((j for j in state['joins'] if j['ref'] == join), None)
        result = (self._children(record).get(join) or {}).get('result') or {}
        clips = result.get('clips') if isinstance(result, dict) else None
        if saved is None or not isinstance(clips, list):
            return [(0, '')]
        if len(state['shots']) != len(saved['takes']):
            return [(0, '')]
        laid = laid_ids(state)   # shown over another shot, not clips of their own
        written = {s.get('id'): s for s in state['screenplay']['shots']}
        joined = [(shot, written.get(shot['id']) or {}) for shot in production.join_shots(state, saved)
                  if shot['id'] not in laid]
        counts = [len((saved.get('pieces') or {}).get(shot['id']) or ()) or 1 for shot, _ in joined]
        if sum(counts) != len(clips):
            return [(0, '')]
        starts = [round(float(clip.get('output_start') or 0) * 24) for clip in clips]
        rows, index = [], 0
        for (_, shot), count in zip(joined, counts):
            first = starts[index]
            if index:  # where the previous clip still shows: half of that overlap goes to each side
                first += max(0, starts[index - 1] + int(clips[index - 1].get('frames') or 0) - first) // 2
            if not 0 <= first < frames:
                return [(0, '')]
            # The screenplay as last reshot; a note is one line of at most 120 characters.
            text = ' '.join(str(shot.get('action') or shot.get('idea') or '').split())
            rows.append((first, text[:120]))
            index += count
        return rows
