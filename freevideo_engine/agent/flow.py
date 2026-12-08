"""Story flow for short films (fork addition): pacing and short cutaways, planned before anything is shot.

Separately made shots joined end to end read as a row of clips: every shot runs its full length and every cut jumps
straight from one face to the next. An editor joins them into one story by fitting each shot to its words and by laying
short cutaways over the joins, picture only, while the sound runs on: the listener's glance as a line ends, the place
before the first word, a phone's glow while someone books. plan() proposes exactly that for a short film; the page shows
the changes and the user keeps or drops them. Cutaways are shots "over" another shot (drama._check_laid): they are
filmed like any shot, then laid over their host when the cut is joined (media.lay_plans).

Nothing here names a brand or a cast: it reads only the screenplay's own fields."""
from copy import deepcopy
import math
import re

from . import drama

SHORT_FILM = 90.         # seconds: films up to this long get cutaways; pacing is offered for any length
WORDS_PER_SECOND = 2.6   # a clear, unhurried read ("says clearly and slowly")
LEAD, TAIL, BETWEEN = .6, 1., .4   # seconds before the first word, after the last, and between two lines
SLACK = 3.5              # a shot this much longer than its words is trimmed
CUTAWAY_SECONDS = 3      # filmed length of a cutaway (the video model settles in its first second)
CUTAWAY_SHOW = {'glance': 1.8, 'place': 1.6, 'phone': 1.8}   # seconds each kind is shown
EVERY = 10.              # at most one cutaway per this many seconds of film, and never more than MOST
MOST = 3

# Motion that needs time beyond the words. Starting states ("sits at a table", "turned toward the camera") are not
# motion: the voice sample "sits at a dressing table" kept 8 s for a 3 s line and mouthed the rest (8 Dec 2026).
MOVES = re.compile(r'\b(walk(s|ing|ed)?|enter(s|ing|ed)?|arriv(e|es|ing|ed)|sits? down|sitting down|sat down|stands? up|'
                   r'standing up|stood up|gets? up|turns? (to|toward|towards|around|away|back|and)|turning (to|toward|towards|around|away)|'
                   r'opens?|opening|clos(e|es|ing) (the|a|her|his)|steps?|stepping|cross(es|ing)|leav(e|es|ing)|approach(es|ing)?|'
                   r'pours?|pouring|lifts?|lifting|rais(e|es|ing)|hands? over|picks? up|dances?|dancing)\b', re.I)
PHONE = re.compile(r'\b(phone|smartphone|mobile|app|apps|booking|books?|booked|tap\w*|scroll\w*|swip\w*|screen|order\w*|'
                   r'reserv\w*)\b', re.I)


def _words(shot):
    return sum(len(str(line.get('line') or '').split()) for line in shot.get('lines') or () if isinstance(line, dict))


def needed(shot):
    """Seconds a shot's lines take at a clear pace, with a breath before and after; 0 for a shot with no lines."""
    lines = [l for l in shot.get('lines') or () if isinstance(l, dict)]
    if not lines:
        return 0.
    return LEAD + _words(shot) / WORDS_PER_SECOND + BETWEEN * (len(lines) - 1) + TAIL


def _half(value):
    return math.ceil(value * 2) / 2


def _name(play, key):
    person = (play.get('characters') or {}).get(key) or {}
    return person.get('name') or key


def _place(shot):
    """What tells two shots are in one place: the same scene, or the same sound bed (the script guide asks shots in one
    place to share it). None when the shot says neither."""
    if isinstance(shot.get('scene'), str) and shot['scene']:
        return 'scene:' + shot['scene']
    sound = shot.get('sound')
    return 'sound:' + ' '.join(sound.lower().split()) if isinstance(sound, str) and sound.strip() else None


def _solo(play, shot):
    """The one character in a shot, or None."""
    people = drama.cast(play, shot)
    return people[0] if len(people) == 1 else None


def _speaker(shot):
    who = {l.get('who') for l in shot.get('lines') or () if isinstance(l, dict)}
    return next(iter(who)) if len(who) == 1 else None


def pace(play, single_seconds=15):
    """[(index, old, new, why)]: shots whose length does not fit their words."""
    changes = []
    shots = play.get('shots') or []
    for i, shot in enumerate(shots):
        if drama.laid_over(shot) or shot.get('cuts') or not shot.get('lines'):
            continue
        seconds = drama.shot_seconds(play, shot)
        # Screens shown over the end of this shot need their time after the words.
        need = needed(shot) + sum(float(r.get('show', r.get('seconds', 3))) for r in play.get('screens') or ()
                                  if isinstance(r, dict) and r.get('over') == shot.get('id') and 'line' not in r)
        limit = min(15, single_seconds) if not shot.get('continue') else 15
        if seconds < need - .5 and seconds < limit:
            new = min(limit, _half(need))
            if new > seconds:
                changes.append((i, seconds, new, 'longer, so the line is not rushed'))
        elif (seconds > need + SLACK and not MOVES.search(str(shot.get('action') or ''))
              and not (i + 1 < len(shots) and shots[i + 1].get('continue'))):
            new = max(4, _half(need + 1.5))
            if new < seconds:
                changes.append((i, seconds, new, 'shorter: the words take about %d s, the rest would be people standing still'
                                % round(need)))
    return changes


def _cutaway(play, kind, host, *, person=None, speaker=None, place_from=None, number=1):
    """One cutaway shot laid over `host` (a screenplay shot)."""
    shot = dict(id='cutaway-%d-%s' % (number, kind), seconds=CUTAWAY_SECONDS, takes=1, over=host['id'],
                show=CUTAWAY_SHOW[kind], camera='Still camera, a very slow push in.')
    if kind == 'glance':
        who, to = _name(play, person), _name(play, speaker)
        shot.update(framing='close-up, head and shoulders',
                    action='%s listens to %s, who is just off camera: eyes resting on %s beside the lens, a small slow '
                           'nod, then a soft closed-lip smile.' % (who, to, to),
                    line=len(host.get('lines') or ()) or 1, at=.8)
        source = place_from or host
        for key in ('scene', 'continuity'):
            if source.get(key):
                shot[key] = deepcopy(source[key])
    elif kind == 'place':
        detail = _set_words(play, host)
        shot.update(framing='close-up detail',
                    action='A close detail of the place, nobody in it: %s. One real, recognisable everyday object from '
                           'this place, in its natural colours and the same light as the place, a slow gentle movement.' % detail.rstrip('. '),
                    at=0)
        if host.get('scene'):
            shot['scene'] = host['scene']
    else:   # phone
        shot.update(framing='extreme close-up',
                    action='A hand holds a smartphone with its screen turned away from the camera, so only the soft glow '
                           'of the screen shows, lighting the fingers; the thumb taps gently once.')
        if host.get('scene'):
            shot['scene'] = host['scene']
    return shot


def _set_words(play, shot):
    """What the script says the shot's place is (its continuity set, the film's, or its scene), '' when nothing."""
    continuity = shot.get('continuity') if isinstance(shot.get('continuity'), dict) else {}
    film = play.get('continuity') if isinstance(play.get('continuity'), dict) else {}
    scenes = play.get('scenes') if isinstance(play.get('scenes'), dict) else {}
    words = continuity.get('set') or film.get('set') or scenes.get(shot.get('scene')) or ''
    return words.strip() if isinstance(words, str) else ''


def cutaways(play):
    """[(shot, host index, place_from index, kind, why)] for a short film; none for a film that already lays shots."""
    shots = play.get('shots') or []
    if any(s.get('over') is not None for s in shots):
        return []
    filmed = [(i, s) for i, s in enumerate(shots) if not drama.laid_over(s)]
    total = sum(drama.shot_seconds(play, s) for _, s in filmed)
    if not filmed or total > SHORT_FILM:
        return []
    most = min(MOST, max(1, int(total // EVERY)))
    screened = {r.get('over') for r in play.get('screens') or () if isinstance(r, dict)}
    used, found = set(), []

    def add(kind, i, why, **extra):
        if len(found) < most and i not in used:
            used.add(i)
            found.append((kind, i, why, extra))

    # A glance from the listener as a line ends: the two shots then play as one conversation, not two clips.
    for (i, a), (j, b) in zip(filmed, filmed[1:]):
        speaker, listener = _speaker(a), _solo(play, b)
        if (speaker and listener and listener != speaker and _solo(play, a) == speaker and not b.get('continue')
                and _place(a) and _place(a) == _place(b)):
            add('glance', i, '%s glances at %s as the line ends, so their two shots play as one conversation'
                % (_name(play, listener), _name(play, speaker)), person=listener, speaker=speaker, place_from=j)
    # A phone's glow while someone books: only when the film has no real screens to show instead.
    if not play.get('screens'):
        for i, shot in filmed:
            words = ' '.join(str(shot.get(k) or '') for k in ('action', 'idea')) + ' ' + ' '.join(
                str(l.get('line') or '') for l in shot.get('lines') or () if isinstance(l, dict))
            if PHONE.search(words):
                add('phone', i, 'the phone\'s glow while "%s" plays, without drawing a made-up screen' % shot['id'])
                break
    # The place before the first word of a new place: the voice starts over it, then the cut finds the speaker.
    for k, (i, shot) in enumerate(filmed):
        before = filmed[k - 1][1] if k else None
        if shot.get('continue') or i in screened:
            continue
        # Never the film's first picture (a promo opened on an abstract glowing shape, 6 Dec 2026), and only where the
        # script says what the place is, so the detail is something real from it.
        if before is not None and _place(before) != _place(shot) and _set_words(play, shot):
            add('place', i, 'a detail of the place opens shot "%s", so the cut into it does not jump' % shot['id'])
            break   # one new-place opener is enough
    return found


def plan(play, single_seconds=15):
    """{screenplay, changes: [plain words], added: [{id, host, kind}]} for a smoother film, or None when it needs nothing.

    The screenplay is a changed copy: shots fitted to their words and cutaways appended (laid over their hosts, so their
    place in the list does not matter and no shot continues one)."""
    if not isinstance(play, dict) or not isinstance(play.get('shots'), list):
        return None
    new = deepcopy(play)
    changes, added = [], []
    for i, old, seconds, why in pace(new, single_seconds):
        new['shots'][i]['seconds'] = seconds
        changes.append(dict(kind='pace', shot=new['shots'][i]['id'],
                            text='Shot "%s": %g s to %g s, %s.' % (new['shots'][i]['id'], old, seconds, why)))
    taken = {s.get('id') for s in new['shots']} | {s.get('id') for s in new.get('screens') or () if isinstance(s, dict)}
    for number, (kind, i, why, extra) in enumerate(cutaways(new), 1):
        host = new['shots'][i]
        place_from = new['shots'][extra.pop('place_from')] if 'place_from' in extra else None
        shot = _cutaway(new, kind, host, place_from=place_from, number=number, **extra)
        while shot['id'] in taken:
            shot['id'] += '-x'
        taken.add(shot['id'])
        new['shots'].append(shot)
        added.append(dict(id=shot['id'], host=host['id'], kind=kind,
                          place=(place_from or host)['id']))
        changes.append(dict(kind='cutaway', shot=shot['id'], text='A %g s cutaway over shot "%s": %s.'
                            % (shot['show'], host['id'], why)))
    if not changes:
        return None
    return dict(screenplay=new, changes=changes, added=added)
