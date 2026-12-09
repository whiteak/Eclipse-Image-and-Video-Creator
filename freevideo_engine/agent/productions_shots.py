"""Shot dispatch, cast and continuity."""

from copy import deepcopy
import logging
from . import drama, spec, errors
from .jobs import DONE, JobError

from .productions_support import (
    _LOGGER_NAME, _on_frames, ensemble_shot, join_finish, laid_ids, child_limit, MAX_CHILDREN, MAX_GENERATION,
    overlays, pictures_each,
)

CLOSE_SHINE = 1.   # share of the skin-shine roll-off a chest-up close-up gets (Jason, 8 Dec 2026)


class _ShotsMixin:

    def _execute(self, identity, action):
        """Carry out one action; True when it changed a child, a receipt or a tombstone."""
        record = self._record(identity)
        children = self._jobs(identity)
        if 'cancel' in action:
            ref = action['cancel']
            changed = False
            if ref not in record['children']:
                draft = deepcopy(record)
                draft['children'][ref] = dict(status='cancelled', result=None, error=None)
                self._save(draft)  # tombstone before calling Jobs, even with no child
                changed = True
            child = children.get(ref)
            if child and child['status'] not in DONE:
                before = child['status']
                self.jobs.cancel(child['id'])
                changed = changed or child['status'] != before
            return changed
        item = deepcopy(action.get('submit') or action['join'])
        ref = item.pop('ref')
        if ref in children or ref in record['children']:
            return False
        if ref in record.get('submitting', ()):
            # Marked in an earlier run, but Jobs has no such child: whether it was accepted is unknown.
            failure = errors.build('submit_interrupted')
        else:
            try:
                if len(set(children) | set(record['children'])) >= child_limit(record['state']):
                    raise JobError('production_limit', 'Too many child jobs')
                if 'join' in action:
                    parts = item.get('pieces') or {}
                    shots = {t['job']: s['id'] for s in record['state']['shots'] for t in s['takes']}
                    clips, speaking, strip, room = [], [], [], []
                    # A film whose end card brings its own music has one score: a shot's own score goes too (it differs
                    # at every cut and would play under the film's). Music the words put in the room stays: a piano
                    # tune the script asked for was taken out (2 Dec 2026).
                    scored = self._own_score(record['state']['screenplay'])
                    quiet = {s.get('id'): drama.no_music(s) or (scored and not drama.music_in_scene(s))
                             for s in record['state']['screenplay'].get('shots') or ()}
                    spoken = {s.get('id'): bool(s.get('lines')) for s in record['state']['screenplay'].get('shots') or ()}
                    written_shots = {s.get('id'): s for s in record['state']['screenplay'].get('shots') or ()}
                    laid, clip_shots, words = laid_ids(record['state']), [], []
                    for r in item['takes']:
                        if shots.get(r) in laid:
                            continue   # shown over its host shot below, picture only
                        rows = parts.get(shots.get(r))
                        added = ([dict(from_job=children[x['job']]['id'], **_on_frames(x['start'], x['end'])) for x in rows]
                                 if rows else [children[r]['id']])
                        clips += added
                        speaking += [spoken.get(shots.get(r), False)] * len(added)
                        strip += [quiet.get(shots.get(r), False)] * len(added)
                        # Under the film's own score a shot with no lines and no music in its scene keeps only room
                        # tone, without asking the detector: the arrival take's made-up music was missed and played under
                        # the score (6 Dec 2026).
                        room += [bool(scored and not spoken.get(shots.get(r)) and quiet.get(shots.get(r))
                                      and not drama.music_in_scene(written_shots.get(shots.get(r)) or {}))] * len(added)
                        clip_shots += [shots.get(r)] * len(added)
                        # A whole take with lines ends shortly after its last word (no silent mouthing after the line,
                        # 8 Dec 2026), unless the next shot carries straight on from its last frame.
                        written = written_shots.get(shots.get(r)) or {}
                        ids = [s.get('id') for s in record['state']['screenplay'].get('shots') or ()]
                        following = (record['state']['screenplay']['shots'][ids.index(shots.get(r)) + 1]
                                     if shots.get(r) in ids and ids.index(shots.get(r)) + 1 < len(ids) else {})
                        count = sum(len(str(l.get('line') or '').split()) for l in written.get('lines') or () if isinstance(l, dict))
                        words += [count if count and not rows and not written.get('cuts') and not following.get('continue')
                                  and record['state']['screenplay'].get('keep_lengths') is not True else 0] * len(added)
                    laying = overlays(record['state'], item['takes'], clip_shots)
                    for row in laying:
                        if 'job_ref' in row['source']:
                            row['source'] = dict(from_job=children[row['source']['job_ref']]['id'])
                    finish = join_finish(record['state'], item)
                    item = dict(kind='assemble', clips=clips, transition=item['transition'],
                                transition_seconds=finish.pop('transition_seconds', None)
                                or record['state']['screenplay'].get('transition_seconds', .5),
                                # An option, not a default (Jason, 7 Dec 2026): skin colour evened out across the shots only when the film asks.
                                match_skin=record['state']['screenplay'].get('match_skin') is True,
                                # Also an option (Jason, 7 Dec 2026: "How do we fix the shiny skin?"): shine on skin rolled off.
                                # Chest-up close-ups get CLOSE_SHINE of it (they were left out at first, likeness -0.01 to -0.04,
                                # until a promo of only close-ups kept all its shine, 8 Dec 2026).
                                **({'skin_shine': True, 'skin_shine_clips': [CLOSE_SHINE if drama.close_framed(written_shots.get(s) or {}) else True for s in clip_shots]}
                                   if record['state']['screenplay'].get('skin_shine') is True else {}),
                                # Which clips have lines: room tone is set under the dialogue, not beside or over it.
                                **({'speaking': speaking} if any(speaking) else {}),
                                # Shots that asked for no music: a score the model added anyway is taken out.
                                **({'strip_music': strip} if any(strip) else {}),
                                **({'room_tone': room} if any(room) else {}),
                                **({'speech_words': words} if any(words) else {}),
                                # A film with an end card is saved once more by the finisher, so its join is kept finer.
                                master=isinstance(record['state']['screenplay'].get('brand'), str),
                                # Screens and cutaways laid over their host shots, picture only (media.assemble).
                                **({'overlays': [{k: v for k, v in row.items() if k != 'id'} for row in laying]} if laying else {}),
                                **finish)
                else:
                    take = next(t for s in record['state']['shots'] for t in s['takes'] if t['job'] == ref)
                    if take['generation'] > MAX_GENERATION:
                        raise JobError('reshoot_limit', 'Too many generations')
                    if item.get('continue_from'):
                        source = children[item['continue_from']['ref']]
                        item['continue_from'] = dict(from_job=source['id'])
                    resolved = self._cast(record['state'], take, item)
                    self._addons(record['state'], take, item)
                spec.check(item, local=True)  # The same policy as Jobs.submit for in-process callers.
                marker = deepcopy(self._record(identity))
                marker['submitting'] = list(marker.get('submitting', [])) + [ref]
                if 'submit' in action:
                    shot = next(s for s in marker['state']['shots'] if any(t['job'] == ref for t in s['takes']))
                    marker.setdefault('estimates', {})[ref] = self._take_estimate(marker['state'], shot, take, item)
                else:
                    try:
                        marker['join_estimate'] = self._join_estimate(marker['state'])
                    except Exception:
                        marker['join_estimate'] = dict(seconds=None, basis=None, reason='unavailable')
                if 'submit' in action and resolved['cast_reference'] is not None:
                    # The board shows which revision of each card this take used.
                    saved = next(t for s in marker['state']['shots'] for t in s['takes'] if t['job'] == ref)
                    saved.update(cast=dict(resolved['cards']), cast_reference=resolved['cast_reference'],
                                 cast_omitted=list(resolved['omitted']),
                                 cast_voice_omitted=list(resolved['voice_omitted']),
                                 cast_missing=list(resolved['missing']),
                                 cast_pictures_each=pictures_each(resolved))
                self._save(marker)  # Durable before Jobs may accept it.
                self.jobs.submit(item, client='production:' + identity, parent=dict(production=identity, ref=ref))
            except spec.SpecError as error:
                failure = errors.validation(error.errors)
            except JobError as error:
                failure = error.view()
            else:
                return True
        draft = deepcopy(self._record(identity))
        draft['children'][ref] = dict(status='failed', result=None, error=failure)
        marked = [r for r in draft.get('submitting', []) if r != ref]
        if marked:
            draft['submitting'] = marked
        else:
            draft.pop('submitting', None)
        self._save(draft)
        return True

    def _cast(self, state, take, item):
        """Read the cast cards now, at submission: later takes and reshoots use the cards as they are then."""
        play = state['screenplay']
        shot = next(s for s in state['shots'] if any(t['job'] == take['job'] for t in s['takes']))
        resolved = self._carry(play, play['shots'][shot['index'] - 1], self._current(play), item,
                               continues=shot['continues'])
        if resolved['cast_reference'] is None:
            return resolved
        if resolved.get('first_lora') and self._first_with_lora(item, resolved):
            item['metadata'] = dict(item.get('metadata') or {}, cast=dict(resolved['cards']),
                                    cast_reference=resolved['cast_reference'], first_lora=True)
            return resolved
        if resolved['references']:
            # A storyboard's first and last frames stay with the shot; a continuation's first (from_job) is not
            # carried here, as before.
            frames = {k: v for k, v in (item.get('media') or {}).items()
                      if k in ('first', 'last') and not (isinstance(v, dict) and 'from_job' in v)}
            item['media'] = dict(frames, references=self._own(item) + deepcopy(resolved['references']))
            if ensemble_shot(resolved, shot, item) and resolved.get('photos'):
                self._neutral(item, resolved, self._current(play))
            if ensemble_shot(resolved, shot, item):
                try:   # made once on first use (hybrid_cache); without its model files the shot stays on the usual model
                    from ..ensemble import build_package
                    build_package()
                    item['media']['model'] = 'ensemble'
                except (ImportError, OSError, ValueError) as error:
                    logging.getLogger(_LOGGER_NAME).warning('Ensemble model not used for a film shot: %s', error)
        if resolved['prefix']:
            item['prompt'] = drama.with_cast(item['prompt'], resolved)
        item['metadata'] = dict(item.get('metadata') or {}, cast=dict(resolved['cards']),
                                cast_reference=resolved['cast_reference'])
        return resolved

    def _addons(self, state, take, item):
        """18+ add-ons the script names for this shot (adult.film_loras), added to the take's LoRAs at submission, so
        the switch as it is now decides. A shot with add-ons is made by the usual model from its cast pictures: the
        several-faces model takes no LoRAs (specs)."""
        from .. import adult
        play = state['screenplay']
        shot = next(s for s in state['shots'] if any(t['job'] == take['job'] for t in s['takes']))
        rows = adult.film_loras(play, play['shots'][shot['index'] - 1])
        if rows:
            have = {str(row.get('name') if isinstance(row, dict) else row) for row in item.get('loras') or ()}
            item['loras'] = list(item.get('loras') or ()) + [row for row in rows if row['name'] not in have]

    def _first_with_lora(self, item, resolved):
        """A close (or waist-up) shot of one cast member with a start picture (drama first_lora): the picture as a hard first
        frame and the card's linked LoRA, with no reference pictures. With her face picture beside it the picture became
        only a soft guide, and the take opened hips-up on a smeared face and stayed hips-up (7 Dec 2026). The card's
        trimmed words go in the prompt. False (nothing changed) when the card has no usable LoRA link."""
        first = (item.get('media') or {}).get('first')
        people = resolved.get('people') or []
        if not isinstance(first, dict) or 'from_job' in first or len(people) != 1:
            return False
        from ..lora_studio.cast_loras import read_links
        link = read_links(self.jobs.port.input_root).get(people[0]['card'])
        if not isinstance(link, dict) or not isinstance(link.get('lora'), str) or not link['lora']:
            return False
        strength = link.get('strength', 1.0)
        item['media'] = dict(first=dict(first))
        item['loras'] = [dict(name=link['lora'], strength=float(strength) if type(strength) in (int, float) and strength else 1.)]
        subject = (resolved.get('subjects') or [{}])[0]
        words = []
        trigger = link.get('trigger_words') or link.get('trigger')
        trigger = trigger.strip().rstrip('.,') if isinstance(trigger, str) else ''
        name, description = subject.get('name'), (subject.get('description') or '').strip().rstrip('.')
        # Waist-up (drama 'waist', 10 Dec 2026): the words keep what a waist-up frame shows, as chest-up keeps its part.
        waist = drama.SHOT_SIZES['medium_waist'] if resolved.get('waist') else None
        if waist is not None:
            description = (drama.visible_only(description, waist) or '').strip().rstrip('.')
        # The trigger sits inside a sentence about the person: on its own ("scrlttv woman.") the video model read it out
        # as speech, made-up talking in every take of a shot (8 Dec 2026).
        if name and description:
            words.append('%s%s is %s.' % (name, ', a %s,' % trigger if trigger else '', description))
        elif trigger:
            words.append('%s is a %s.' % (name or 'The person on screen', trigger))
        trim = (lambda text: drama.visible_only(text, waist)) if waist is not None else drama.above_chest
        suffix = trim(link.get('prompt_suffix')) if isinstance(link.get('prompt_suffix'), str) else None
        if suffix:
            words.append(suffix.strip().rstrip('.') + '.')
        if waist is not None:
            # The hold sentence also tells the LoRA recipe (cast_loras.recipe) to trim its wardrobe words the same way.
            words.append('The video starts exactly on the first frame, with the same framing, set, light, clothes and '
                         'face. ' + waist['hold'])
        else:
            words.append('The video starts exactly on the first frame, with the same framing, set, light, clothes and face, '
                         'and %s.' % drama.CLOSE_RETENTION)
        head = 'integrated_multimodal_description: '
        prompt = item.get('prompt') or ''
        item['prompt'] = (head + ' '.join(words) + ' ' + prompt[len(head):]) if prompt.startswith(head) else ' '.join(words + [prompt])
        return True

    def _neutral(self, item, resolved, cards):
        """'photos' mode (drama.CAST_PICTURES): the first frame and each person's front view go in as copies with the
        colour taken out of their dark pixels, as the Ensemble shot does (a plum cast in dark clothes otherwise comes out
        as a purple dress). A picture that is not a plain input file is left as it is."""
        from ..ensemble import neutral_copy
        fronts = set()
        for person in resolved.get('people') or ():
            for row in (cards.get(person['card']) or {}).get('images') or ():
                if row.get('label') == 'front' and isinstance((row.get('media') or {}).get('file'), str):
                    fronts.add(row['media']['file'])
        media = item['media']
        first = media.get('first') if isinstance(media.get('first'), dict) else None
        if first is not None and isinstance(first.get('file'), str):
            fronts.add(first['file'])
        made = {}
        for row in [first] + list(media.get('references') or ()):
            if isinstance(row, dict) and row.get('file') in fronts:
                try:
                    made.setdefault(row['file'], neutral_copy(self.jobs.port.input_root, row['file']))
                    row['file'] = made[row['file']]
                except (OSError, ValueError) as error:
                    logging.getLogger(_LOGGER_NAME).warning('A reference picture kept its colours: %s', error)

    @staticmethod
    def _own(item):
        """The pictures the shot itself names; the cast cards are added after them."""
        return deepcopy(((item or {}).get('media') or {}).get('references') or [])

    def _carry(self, play, shot, cards, item, *, continues):
        """The cast a shot carries: each person's sheet and face close-up on every device (one picture a person when
        a continuing shot has several people). Plan previews and submissions both come here, so they agree."""
        return drama.cast_references(play, shot, cards, continues=continues)

    def _current(self, play):
        """Cards as they are now; a card deleted since the film started is None (the shot uses text)."""
        cast = getattr(self.jobs, 'cast', None)
        identities = {p['card'] for p in (play.get('characters') or {}).values()
                      if isinstance(p, dict) and isinstance(p.get('card'), str)}
        return {i: cast.snapshot(i) if cast is not None else None for i in identities}
