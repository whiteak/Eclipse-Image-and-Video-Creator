"""Take Report Card (fork addition, plan step 1.1): checks a saved take and writes video.report-card.json beside it.

Checks, all on the CPU and none of them downloading anything:
- faces: every cast character in the take scored once a second against its card pictures (insightface buffalo_l,
  run by faces.py in its own process), with a pass bar per card (card "face_bar", default 0.72);
- frame-0 pop: the first frames jump far more than the rest of the take;
- flicker: brightness pumps up and down for a frame or two;
- cuts: a hard jump to another picture in the middle of a take (a restart);
- back to the start: the picture drifts away from the opening frame and then returns to it;
- walking back: a character moves one way and then comes back (from the face boxes).
- speech: the prompt's spoken lines heard (faster-whisper), digits in lines, and the lip-sync offset (speech.py).
- exposure: blown-out white, murky dark, washed-out blacks, flat contrast or grey colour across most of the take
  (film_look.exposure). These are advice: they never fail a take, since a dark or pale picture may be the style.
"""
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_BAR = 0.72
MIN_FACE_PX = 80          # Smaller faces are listed but not scored, as in the promo checks.
SAME_PERSON = 0.3         # Under this a face is someone else (another person, or a face with no card).
WORST_SECOND = .62       # A passing face under this at its worst second is pointed out (not failed): it broke for a moment.
FACE_DIP = 'at its worst second'
VOICE_SOUND = re.compile(r'(?:ha|hah|heh|hee)(?:[- ]?(?:ha|he|ho|hee|heh|hah))*h?|(?:he|ho)(?:[- ]?(?:ha|he|ho|hee|heh))+|a*h+m+|m+h*m*|[uo]+h+|a+h+|u+m+|aw+|o+h*|e+h+|pf+t*|sh+|wo+w|whoa|phew|ugh+|huh')   # a laugh, sigh or hum the hearing wrote as a word
UNSCRIPTED_WORDS = 3     # Words heard in a shot with no lines before it counts as talking (fewer may be a sigh read as a word).
SMALL_WIDTH = 64          # Frames are compared at this width.
FILE = 'video.report-card.json'   # video.* is a name the library owns, so deleting the take still works
FACE_TIMEOUT = 600
FACE_PYTHON_FALLBACK = Path(r'C:\LocalAI\facecheck\Scripts\python.exe')
CARD_LABELS = ('face', 'front', 'other')   # The card pictures that show the face straight on.
ANGLE_LABELS = ('three_quarter', 'side')   # The card pictures of the person turned (angle_faces()).


class Unavailable(RuntimeError):
    """A check could not run (no face checker, unreadable video); the message says why in plain words."""


# --- Frame checks -------------------------------------------------------------------------------------------------

def small_frames(video):
    """(fps, frames as an N x h x w float32 grey array at SMALL_WIDTH wide)."""
    import av
    import numpy as np
    rows = []
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate or 24)
        height = None
        for frame in container.decode(stream):
            if height is None:
                height = max(2, round(frame.height * SMALL_WIDTH / frame.width))
            rows.append(frame.reformat(width=SMALL_WIDTH, height=height, format='gray').to_ndarray().astype(np.float32))
    if len(rows) < 4:
        raise Unavailable('The video has fewer than four frames.')
    return fps, np.stack(rows)


def frame_flags(frames, fps):
    """Flags from the small grey frames: frame-0 pop, flicker, cuts and a return to the opening picture."""
    import numpy as np
    flags = []
    n = len(frames)
    diff = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))          # diff[i]: frame i -> i + 1
    base = float(np.median(diff)) + 0.5
    head = diff[:3]
    if head.max() > max(3 * base, base + 4):
        k = int(head.argmax())
        jump = head.max() / base
        text = ('Opening frame dropped: after frame %d the take leaves the opening picture (%.0fx jump).' if jump > 12 else
                'Frame-0 pop: frame %d jumps %.0fx more than the rest of the take.') % (k if jump > 12 else k + 1, jump)
        flags.append(dict(check='pop', frame=k + 1, t=round((k + 1) / fps, 2),
                          text=text + ' Trim the first %d frames.' % (k + 2)))
    if diff[-1] > max(3 * base, base + 4):
        flags.append(dict(check='end_pop', frame=n - 1, t=round((n - 1) / fps, 2),
                          text='Last-frame pop: the final frame jumps %.0fx more than the rest. Trim it.' % (diff[-1] / base)))
    cut_at = [i + 1 for i in range(3, n - 2) if diff[i] > max(8 * base, 18)]
    for frame in cut_at:
        flags.append(dict(check='cut', frame=frame, t=round(frame / fps, 2),
                          text='Hard cut at %.1f s: the picture jumps to another shot (a restart).' % (frame / fps)))
    luma = frames.mean(axis=(1, 2))
    if n >= 5:
        smooth = np.array([np.median(luma[max(0, i - 2):i + 3]) for i in range(n)])
        quiet = set(cut_at) | {c - 1 for c in cut_at} | {0, 1, 2, 3, 4, n - 1}   # pops and cuts are flagged on their own
        bumps = [i for i in range(n) if abs(luma[i] - smooth[i]) > 3 and i not in quiet]
        if bumps:
            flags.append(dict(check='flicker', frames=bumps[:20], t=round(bumps[0] / fps, 2),
                              text='Flicker: brightness pumps on %d frame%s, first at %.1f s.'
                                   % (len(bumps), '' if len(bumps) == 1 else 's', bumps[0] / fps)))
    back = return_to_start(frames)
    if back is not None and not any(abs(back - c) <= 2 for c in cut_at):
        flags.append(dict(check='back_to_start', frame=back, t=round(back / fps, 2),
                          text='Back to the start: at %.1f s the picture returns to the opening shot.' % (back / fps)))
    return flags


def return_to_start(frames, away=0.55, near=0.85):
    """The first frame that looks like the opening picture again after the take has moved well away from it."""
    import numpy as np
    flat = frames.reshape(len(frames), -1)
    flat = flat - flat.mean(axis=1, keepdims=True)
    flat /= np.linalg.norm(flat, axis=1, keepdims=True) + 1e-6
    similarity = flat @ flat[0]
    gone = False
    for index, value in enumerate(similarity):
        gone = gone or value < away
        if gone and value > near:
            return index
    return None


# --- Faces --------------------------------------------------------------------------------------------------------

def face_python():
    """A Python that can import insightface: Eclipse's own, FREEVIDEO_FACE_PYTHON, or the facecheck env."""
    try:
        import importlib.util
        if importlib.util.find_spec('insightface') and importlib.util.find_spec('cv2'):
            return sys.executable
    except (ImportError, ValueError):
        pass
    from .checkers import own_python
    for value in (os.environ.get('FREEVIDEO_FACE_PYTHON'), own_python('faces'), FACE_PYTHON_FALLBACK):
        if value and Path(value).is_file():
            return str(value)
    return None


def cast_cards(output_root, input_root, folder, wanted=()):
    """The character cards a take used: ids marked on its references, and @Name in its prompt."""
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    cards = {}
    for path in store.glob('*.json'):
        try:
            card = json.loads(path.read_text(encoding='utf-8')).get('card') or {}
        except (OSError, ValueError, AttributeError):
            continue
        if card.get('kind') == 'character' and isinstance(card.get('name'), str):
            cards[card.get('id')] = card
    try:   # references carry the card id, or a card picture under input/freevideo/agent/<card id>/
        media = (folder / 'media.json').read_text(encoding='utf-8')
    except OSError:
        media = ''
    try:
        prompt = (folder / 'prompt.txt').read_text(encoding='utf-8')
    except OSError:
        prompt = ''
    from ..lora_studio.cast_loras import read_links
    plain = media.replace('\\\\', '/').replace('\\', '/').lower()
    linked = {identity for identity, link in read_links(input_root).items() if isinstance(link, dict)
              and isinstance(link.get('lora'), str) and link['lora'].replace('\\', '/').lower() in plain}
    ids = list(wanted or ()) + [identity for identity, card in cards.items() if identity in linked
           or isinstance(identity, str) and identity in media
           or re.search(r'(@|<Subject \d+> is )%s\b' % re.escape(card['name']), prompt, re.I)]
    chosen = []
    root = Path(input_root).resolve()
    for identity in dict.fromkeys(i for i in ids if i in cards):
        card = cards[identity]
        pictures, angled = [], []
        for image in card.get('images') or ():
            name = ((image or {}).get('media') or {}).get('file')
            if image.get('label') in CARD_LABELS + ANGLE_LABELS and isinstance(name, str):
                path = (root / name).resolve()
                if path.is_relative_to(root) and path.is_file():
                    (pictures if image['label'] in CARD_LABELS else angled).append(str(path))
        bar = card.get('face_bar')
        clip = (((card.get('voice') or {}).get('clip')) or {}).get('file')
        voice = (root / clip).resolve() if isinstance(clip, str) else None
        chosen.append(dict(id=identity, name=card['name'], pictures=pictures, angled=angled,
                           voice=str(voice) if voice is not None and voice.is_relative_to(root) and voice.is_file() else None,
                           bar=float(bar) if isinstance(bar, (int, float)) and 0 < bar < 1 and face_model() == 'buffalo_l' else default_bar()))
    return chosen


FACE_MODELS = ('buffalo_l', 'auraface')
# buffalo_l score -> AuraFace score, measured on 62 faces from 40 takes (6 Dec 2026; 98% judged alike, the 0.72 mark
# reads 0.647): used when no face-scale.json of this computer's own says otherwise.
AURAFACE_SCALE = (1.217, -0.229)


def face_model():
    """Which face model scores the takes. 'auraface' (fal/AuraFace-v1, Apache 2.0, made for commercial use: the
    default, so a new install never scores with a model whose terms forbid selling the videos) or 'buffalo_l'
    (InsightFace's own pack, published for non-commercial research only), chosen with FREEVIDEO_FACE_MODEL, else by
    the scale face_scale.py saved (face-scale.json beside the checkers). Their scores are on different scales:
    face_scale.py compares the two on saved takes and saves how one maps to the other; AURAFACE_SCALE stands in
    until it has."""
    value = (os.environ.get('FREEVIDEO_FACE_MODEL') or '').strip().lower()
    if not value:
        value = str(saved_scale().get('model') or '').lower()
    return value if value in FACE_MODELS else 'auraface'


def scale_file():
    from .checkers import home
    return home() / 'face-scale.json'


def saved_scale():
    """{model, slope, offset, mark, ...} as face_scale.py saved it, or {} when none was saved or it cannot be read."""
    try:
        value = json.loads(scale_file().read_text(encoding='utf-8'))
        float(value['slope']), float(value['offset'])
        return value if value.get('model') in FACE_MODELS else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def score_scale():
    """(slope, offset) taking a buffalo_l score to the same place on the scale of the face model in use. Every mark
    in the checks was set on buffalo_l (the 0.72 bar, someone else under 0.30, ...), so each is read through this.
    (1, 0) on buffalo_l; AURAFACE_SCALE on AuraFace until face_scale.py has saved a scale of this computer's own."""
    model = face_model()
    if model == 'buffalo_l':
        return 1.0, 0.0
    saved = saved_scale()
    if saved.get('model') == model:
        return float(saved['slope']), float(saved['offset'])
    return AURAFACE_SCALE if model == 'auraface' else (1.0, 0.0)


def level(value):
    """A score mark set on buffalo_l, on the scale of the face model in use."""
    slope, offset = score_scale()
    return round(slope * value + offset, 3)


def gap(value):
    """A difference between two buffalo_l scores, on the scale of the face model in use."""
    return round(score_scale()[0] * value, 3)


def face_root(model):
    """The folder a face model Eclipse fetched itself sits under (None for InsightFace's own, in ~/.insightface)."""
    from .checkers import home
    return None if model == 'buffalo_l' else str(home() / 'face-models')


def default_bar():
    """The pass mark for a card without its own: FREEVIDEO_FACE_BAR, else 0.72 (set on buffalo_l) read on the scale of
    the face model in use."""
    try:
        value = float(os.environ.get('FREEVIDEO_FACE_BAR', ''))
    except ValueError:
        value = 0
    return value if 0 < value < 1 else level(DEFAULT_BAR)


def bar_unset():
    """True while a face model other than the one the pass mark was set on runs without a pass mark or scale of its own."""
    return (face_model() not in ('buffalo_l', 'auraface') and not os.environ.get('FREEVIDEO_FACE_BAR')
            and saved_scale().get('model') != face_model())


def run_faces(video, cards, step=1., mouth=None, model=None):
    python = face_python()
    if python is None:
        raise Unavailable('No face checker: install insightface in Eclipse\'s Python or set FREEVIDEO_FACE_PYTHON.')
    model = model or face_model()
    job = dict(video=str(video), refs={card['name']: card['pictures'] for card in cards if card['pictures']}, step=step, mouth=mouth,
               model=model, root=face_root(model))
    angles = {card['name']: card['angled'] for card in cards if card['pictures'] and card.get('angled')}
    if angles:
        job['angles'] = angles
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    result = subprocess.run([python, '-I', str(Path(__file__).with_name('faces.py'))], input=json.dumps(job),
                            capture_output=True, text=True, timeout=FACE_TIMEOUT, creationflags=flags)
    if result.returncode:
        raise Unavailable('The face checker stopped: ' + (result.stderr.strip().splitlines() or ['no message'])[-1])
    return json.loads(result.stdout)


def assign(samples, names, min_px=MIN_FACE_PX, strangers=False):
    """Per second, each card keeps at most its best-matching face of at least min_px; smaller faces are counted.

    strangers=True also gives a card that matched nobody that second the biggest unclaimed face whose closest card it
    is, with its low score: a face that has drifted so far it reads as someone else (under SAME_PERSON) used to be
    left out, so a take whose person no longer looked like the card at all was "not scored" and passed."""
    tracks = {name: [] for name in names}
    small = 0
    for sample in samples:
        taken, loose = set(), []
        faces = sorted(sample['faces'], key=lambda f: -(f.get('score') or 0))
        for face in faces:
            x0, y0, x1, y1 = face['box']
            if y1 - y0 < min_px:
                small += 1
                continue
            name = face.get('name')
            if name in tracks and name not in taken and (face.get('score') or 0) >= level(SAME_PERSON):
                taken.add(name)
                tracks[name].append(dict(t=sample['t'], score=face['score'], x=(x0 + x1) / 2, size=y1 - y0, look=face.get('look'),
                                         **({'angled': True} if face.get('angled') else {})))
            elif name in tracks:
                loose.append(face)
        if strangers:
            for face in sorted(loose, key=lambda f: -(f['box'][3] - f['box'][1])):
                name = face['name']
                if name not in taken:
                    taken.add(name)
                    x0, y0, x1, y1 = face['box']
                    tracks[name].append(dict(t=sample['t'], score=face.get('score') or 0., x=(x0 + x1) / 2, size=y1 - y0,
                                             stranger=True, look=face.get('look')))
    return tracks, small


ONLY_PEOPLE = re.compile(r'([^.\n]*?) (?:is the only person|are the only people) in the frame')


def only_cast(folder, names, samples, min_px=MIN_FACE_PX):
    """Whether every face big enough to score should be one of the named cards, so a face that matches none of them is
    a cast member who no longer looks like their card (and not somebody else the shot brings in). True when no second
    shows more big faces than there are cards, unless the prompt's own "… are the only people in the frame" line
    (drama.prompt) names somebody who has no card."""
    if not names:
        return False
    if any(sum(1 for f in sample['faces'] if f['box'][3] - f['box'][1] >= min_px) > len(names) for sample in samples):
        return False
    try:
        prompt = (Path(folder) / 'prompt.txt').read_text(encoding='utf-8')
    except OSError:
        return True
    listed = ONLY_PEOPLE.search(prompt)
    if not listed:
        return True
    people = [x.strip() for x in re.split(r',| and ', listed.group(1)) if x.strip()]
    known = {name.lower() for name in names}
    return all(re.fullmatch(r'<Subject \d+>', person) or person.lower() in known for person in people)


SMALL_FACE = .1        # of the picture's height: a cast face smaller than this does not survive being filmed
EXTRA_FACE_PX = 28     # at 1472 high: a face this tall counts as a person in the frame (smaller ones are specks)
TWICE = .4             # two faces in one frame that both match one card this well are that person twice


def extra_people(folder, names, samples, height=1472):
    """A flag when a shot that says who its only people are shows more faces than that: the video model sometimes puts
    a second copy of a cast member, or a stranger, in the background, and each cast face still scores well (a film
    passed every check with a second James standing behind his own close-up, 2 Dec 2026). Counted on faces the checker
    found, in at least two sampled seconds or a third of them, so one false face in one frame is not a person."""
    try:
        listed = ONLY_PEOPLE.search((Path(folder) / 'prompt.txt').read_text(encoding='utf-8'))
    except OSError:
        return []
    if not listed or not samples:
        return []
    people = len([x for x in re.split(r',| and ', listed.group(1)) if x.strip()])
    least = max(16, round(EXTRA_FACE_PX * (height or 1472) / 1472))
    over, twice, doubled = [], {}, []
    for sample in samples:
        faces = [f for f in sample['faces'] if f['box'][3] - f['box'][1] >= least]
        seen = {}
        for face in faces:
            if face.get('name') in names and (face.get('score') or 0) >= level(TWICE):
                seen[face['name']] = seen.get(face['name'], 0) + 1
        again = [name for name, count in seen.items() if count > 1]
        # The same person twice is a fault whatever the head count: a take with two Scarletts, James and no waiter had
        # the three faces its three people allow, and passed (2 Dec 2026).
        if again:
            doubled.append(sample['t'])
        if len(faces) > people:
            over.append(sample['t'])
        for name in again:
            twice[name] = twice.get(name, 0) + 1
    if len(doubled) >= 2 or (doubled and len(doubled) * 3 >= len(samples)):
        over = doubled
    elif len(over) < 2 and len(over) * 3 < len(samples):
        return []
    who = max(twice, key=twice.get) if twice else None
    text = ('%s is in the picture twice at %.0f s' % (who, over[0]) if who else
            'More people than the shot has: %d faces at %.0f s' % (people + 1, over[0]))
    return [dict(check='people', t=over[0], seconds=over[:20],
                 text=text + ', though the shot says who its only %s.' % ('person is' if people == 1 else 'people are'))]


def picture_findings(result, cards, people=None):
    """What a face check of one still (a storyboard picture) says before any film is shot from it: each card's face
    score against its pass mark, and warnings a person can act on (redo the picture). A film cannot look more like
    someone than its first frame does, and a picture with an extra figure gives a take with one (2 Dec 2026)."""
    samples = result.get('samples') or []
    faces = samples[0]['faces'] if samples else []
    height = result.get('height') or 1472
    least = max(16, round(EXTRA_FACE_PX * height / 1472))
    scored = max(32, round(MIN_FACE_PX * height / 1472))
    shown = [f for f in faces if f['box'][3] - f['box'][1] >= least]
    rows, warnings = [], []
    for card in cards:
        if not card.get('pictures'):
            continue
        mine = [f for f in shown if f.get('name') == card['name'] and (f.get('score') or 0) >= level(SAME_PERSON)]
        if len([f for f in mine if (f.get('score') or 0) >= level(TWICE)]) > 1:
            warnings.append('%s is in the picture twice.' % card['name'])
        best = max(mine, key=lambda f: f.get('score') or 0, default=None)
        if best is None:
            rows.append(dict(name=card['name'], score=None, bar=card['bar']))
            continue
        size = best['box'][3] - best['box'][1]
        rows.append(dict(name=card['name'], score=best['score'], bar=card['bar'], small=size < scored))
        if size < SMALL_FACE * height:
            # A face this small is right in the picture and lost on video: a 56 px face (7% of the height) scored 0.73
            # in its storyboard picture and 0.19-0.23 in every take filmed from it (2 Dec 2026).
            warnings.append('%s\'s face is small here (%d%% of the picture\'s height): video will not hold a face this '
                            'small. Use a closer framing, or show them from behind.' % (card['name'], round(100 * size / height)))
        elif size >= scored and best['score'] < card['bar']:
            warnings.append('%s\'s face scores %.2f here, under the %.2f a film needs.' % (card['name'], best['score'], card['bar']))
    if isinstance(people, int) and people > 0 and len(shown) > people:
        if not any('twice' in w for w in warnings):
            warnings.append('%d faces in the picture, but the shot has %d %s.' % (len(shown), people, 'person' if people == 1 else 'people'))
    missing = [r['name'] for r in rows if r['score'] is None]
    if missing and len(shown) >= len(rows):   # a face is there for them, and it is nobody's
        warnings.append('No face in the picture looks like %s.' % ' or '.join(missing))
    return dict(faces=rows, warnings=warnings)


def check_picture(output_root, input_root, picture, ids, people=None):
    """picture_findings for a kept picture and the cards (ids) in it; None when there is no face checker or no card."""
    cards = [c for c in cast_cards(output_root, input_root, Path(picture).parent / '.none', wanted=ids) if c['pictures']]
    if not cards:
        return None
    try:
        result = run_faces(picture, cards)
    except (Unavailable, OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return picture_findings(result, cards, people)


def check_any_picture(output_root, input_root, picture):
    """A face check of any picture against every cast card that has a face picture: who is in it and how well they
    match, with the warnings of picture_findings. For a picture made outside a film (the Image view), where nobody
    says who should be in it. None when there is no face checker or no card."""
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    ids = [path.stem for path in sorted(store.glob('*.json'))][:60]
    cards = [c for c in cast_cards(output_root, input_root, Path(picture).parent / '.none', wanted=ids) if c['pictures']]
    if not cards:
        return None
    try:
        result = run_faces(picture, cards)
    except (Unavailable, OSError, ValueError, subprocess.TimeoutExpired):
        return None
    found = picture_findings(result, cards)
    seen = {row['name'] for row in found['faces'] if row['score'] is not None}
    samples = result.get('samples') or []
    return dict(faces=[row for row in found['faces'] if row['name'] in seen],
                # Warnings about the people who are in it; a card nobody matched is simply not in this picture.
                warnings=[w for w in found['warnings'] if any(name in w for name in seen) and not w.startswith('No face')],
                count=len(samples[0]['faces']) if samples else 0)


def reversal(values, threshold):
    """Index where a series that moved at least `threshold` one way turns and comes back at least half of that."""
    if len(values) < 3:
        return None
    low = high = values[0]
    low_at = high_at = 0
    for index, value in enumerate(values):
        if value > high:
            high, high_at = value, index
        if value < low:
            low, low_at = value, index
        if high - values[0] >= threshold and high - value >= max(threshold, (high - values[0])) * 0.5:
            return high_at
        if values[0] - low >= threshold and value - low >= max(threshold, (values[0] - low)) * 0.5:
            return low_at
    return None


def motion_flags(tracks, width, cuts=()):
    """Walking back per shot: a hard cut is flagged on its own, so each side of it is looked at separately."""
    import math
    flags = []
    edges = [0., *sorted(cuts), float('inf')]
    shots = [(name, [p for p in track if start <= p['t'] < end])
             for name, track in tracks.items() for start, end in zip(edges, edges[1:])]
    for name, track in shots:
        if len(track) < 3:
            continue
        across = reversal([p['x'] / max(width, 1) for p in track], 0.15)   # framing drifts up to about 0.1
        # Only seconds facing the camera: a head turning or tipping back changes the size of its box without anyone
        # walking (a seated woman rocking with laughter "walked back the way she came", 2 Dec 2026).
        steady = [p for p in track if not isinstance(p.get('look'), (int, float)) or abs(p['look']) <= TURNED]
        # 0.25: a seated person rocking forward with a laugh changes their face size by about a sixth and "walked back"
        # twice (3 Dec 2026); somebody who really walks toward the camera and back changes it far more.
        depth = reversal([math.log(p['size']) for p in steady], 0.25) if len(steady) >= 3 else None
        if depth is not None:
            depth = track.index(steady[depth])
        for index, what in ((across, 'turns back across the frame'), (depth, 'walks back the way %s came')):
            if index is not None:
                flags.append(dict(check='walk_back', name=name, t=track[index]['t'],
                                  text='%s %s at %.0f s.' % (name, what.replace('%s', 'they'), track[index]['t'])))
    return flags


TURNED = .65          # faces.turn beyond this (about 30 degrees round) is turned away: its score says little
FACING_LEAST, FACING_SHARE = 2, .25    # seconds facing the camera a face needs to be judged: this many, and this share


def big_feeling(folder):
    """Whether the take's own words (its lines left out) ask for a big expression: a laugh, tears, a shout."""
    from ..agent.drama import BIG_FEELING
    try:
        prompt = (Path(folder) / 'prompt.txt').read_text(encoding='utf-8')
    except OSError:
        return False
    return bool(BIG_FEELING.search(re.sub(r'<d>.*?</d>', ' ', prompt, flags=re.S)))


# People who talk to each other are filmed turned toward each other in three-quarter view (Jason chose it on 3 Dec
# 2026: "much more natural"), and a three-quarter face scores lower against front-on card photos. The six eye-line takes
# of that test scored Scarlett 0.50-0.60 and James 0.55-0.70, and the kept one (0.60 and 0.69) looked right to Jason.
# In a conversation shot a face that is turned (its middle turn at least CONVERSATION_TURN) is judged against a bar this
# much lower; a face that still looks at the camera keeps the card's bar, and a laughing or turned-away face in any
# other shot is never excused.
CONVERSATION_DROP = .13
CONVERSATION_TURN = .2
# Heads that turned on past three-quarter (turn 1.2 or more; 0.5 is three-quarter, 2 or more profile) score lower still,
# and the cards hold no pictures at that angle to score against: across 11 takes of 3 Dec 2026 Scarlett scored 0.47-0.59
# there, and the kept 0.59 looked right to Jason. Until the cards have real angled face pictures, such a face is judged
# at this bar, and the report says so.
FAR_TURN, FAR_BAR = 1.2, .50
CONVERSATION = re.compile(r'talk to each other, not to the camera|in one conversation, not talking to the camera|'
                          r'\b(?:fac\w*|turn\w*|look\w*)(?: partly)? toward (?:each other|the other person|the others)\b', re.I)


# Turned faces against the card's own turned pictures (9 Dec 2026). Every card made in Eclipse has a three-quarter
# and a side view, but faces were only ever scored against the front-on pictures, so a face turned toward the other
# person scored low and conversation shots were judged at a lowered bar. With FREEVIDEO_ANGLE_FACES=on a turned face
# keeps its better score against a turned picture of the same card, and a conversation face scored that way is judged
# at the card's full bar instead of the lowered one. Off until saved takes on the PC show the two agree with Jason's
# eye (python -m freevideo_engine.report_card.angle_check compares them).
ANGLE_SHARE = .5   # share of a face's scored seconds that must have matched a turned picture to drop the lowered bar


def angle_faces():
    return (os.environ.get('FREEVIDEO_ANGLE_FACES') or '').strip().lower() in ('1', 'on', 'yes', 'true')


def use_angles(samples):
    """Each turned face keeps its score against the card's turned pictures when that is the better one."""
    for sample in samples or ():
        for face in sample.get('faces') or ():
            if isinstance(face.get('angle'), (int, float)) and face['angle'] > (face.get('score') or 0):
                face.update(front_score=face.get('score'), score=face['angle'], angled=True)
    return samples


def conversation(folder):
    """Whether the take was filmed as people talking to each other (drama.EYE_LINE or its turned words)."""
    try:
        prompt = (Path(folder) / 'prompt.txt').read_text(encoding='utf-8')
    except (OSError, TypeError):
        return False
    return bool(CONVERSATION.search(re.sub(r'<d>.*?</d>', ' ', prompt, flags=re.S)))


def face_summary(card, track, min_px=MIN_FACE_PX, talking=False):
    if talking and track:
        turns = sorted(abs(p['look']) for p in track if isinstance(p.get('look'), (int, float)))
        middle = turns[len(turns) // 2] if turns else 0
        if middle >= CONVERSATION_TURN and sum(1 for p in track if p.get('angled')) >= ANGLE_SHARE * len(track):
            summary = face_summary(card, track, min_px)
            if summary.get('scored'):
                summary['text'] += ' Judged at the full bar: the turned face was scored against the card\'s turned pictures.'
                summary['angled'] = True
            return summary
        if middle >= CONVERSATION_TURN:
            bar = round(card['bar'] - gap(CONVERSATION_DROP), 2)
            far = middle >= FAR_TURN
            if far:
                bar = min(bar, level(FAR_BAR))
            summary = face_summary(dict(card, bar=bar), track, min_px)
            if summary.get('scored'):
                summary['text'] += (' Judged at %.2f: a face turned toward the other person in a conversation%s.'
                                    % (summary['bar'], ', past three-quarter, which the card has no pictures of' if far else ''))
                summary['conversation'] = True
            return summary
    if not track:
        return dict(name=card['name'], scored=0, passed=None,
                    text='%s: no face big enough to score (%d px or more).' % (card['name'], min_px))
    # A face turned away from the camera scores lower than the same face seen from the front, so when enough seconds
    # face the camera only those are judged (a listener in profile who then turns back). A shot played turned away
    # throughout is judged on all of it, as before: Jason's eye agreed with the low scores of a laughing, turned,
    # tipped-back face ("I don't think it looked like Scarlett when she was laughing", 2 Dec 2026), so a turned or
    # laughing face is never excused.
    seen = len(track)
    facing = [p for p in track if not isinstance(p.get('look'), (int, float)) or abs(p['look']) <= TURNED]
    turned = 0
    if len(facing) >= max(FACING_LEAST, math.ceil(seen * FACING_SHARE)):
        turned, track = seen - len(facing), facing
    values = sorted(p['score'] for p in track)
    median = values[len(values) // 2]
    share = sum(v >= card['bar'] for v in values) / len(values)
    passed = round(median, 2) >= card['bar']   # as shown: "0.72, under 0.72" was a 0.716 (2 Dec 2026)
    # Seconds in which the only face on screen read as somebody else: the person no longer looks like the card.
    lost = sum(1 for p in track if p.get('stranger'))
    text = ('%s: median %.2f, worst %.2f, %d%% of seconds at %.2f or more (%s).'
            % (card['name'], median, values[0], round(100 * share), card['bar'], 'pass' if passed else 'below the bar'))
    if turned:
        text += ' %d more seconds turned away from the camera are left out.' % turned
    if lost:
        text += ' For %d of %d seconds the face on screen did not look like %s at all.' % (lost, len(values), card['name'])
    # How far the face is turned in its middle second (0 front on, about 0.5 three-quarter, 2 or more profile).
    turns = sorted(abs(p['look']) for p in track if isinstance(p.get('look'), (int, float)))
    extra = dict(**({'lost': lost} if lost else {}), **({'turn': round(turns[len(turns) // 2], 2)} if turns else {}))
    return dict(name=card['name'], scored=len(values), median=round(median, 3), worst=round(values[0], 3),
                share=round(share, 2), bar=card['bar'], passed=passed, text=text, **extra)


# --- The card -----------------------------------------------------------------------------------------------------

def take_folder(output_root, identity):
    from ..comfy_library import _video
    return _video(output_root, identity).parent


def build(output_root, input_root, identity, cards=()):
    """Run every check on one saved take, save video.report-card.json beside it and return it."""
    from ..activity import track
    folder = take_folder(output_root, identity)
    with track('check', 'Report Card · ' + identity):
        return check(output_root, input_root, folder, folder / 'video.mp4', cards, identity)


def check(output_root, input_root, folder, video, cards=(), identity=None):
    """Every check on a video in `folder` (its prompt.txt and media.json name the cast); saves FILE beside it."""
    if not video.is_file():
        raise Unavailable('This take has no video file.')
    fps, frames = small_frames(video)
    flags = frame_flags(frames, fps)
    cards = cast_cards(output_root, input_root, folder, cards)
    faces, notes, words, span = [], [], [], None
    from . import speech
    lines, audio = speech.spoken_lines(folder), None
    if not lines:
        # A shot with no lines can still come out talking (made-up words, even another language): that is a problem.
        try:
            from ..subtitle_ears import decode_mono
            spoken = [w for w in speech.heard_words(decode_mono(video)) if w['text'].strip(' .,!?;:"')]
            # Laughs, sighs and hums are not talking: scripted laughter was flagged and cut out of the sound (2 Dec 2026).
            spoken = [w for w in spoken if not VOICE_SOUND.fullmatch(w['text'].strip(' .,!?;:"\'-').lower())]
            heard = [w['text'].strip() for w in spoken]
            # Laughter, sobs and shouts are heard as a few stray words: a scripted laugh was cut out of a take as
            # "made-up talking" (2 Dec 2026). A shot that asks for a big feeling needs a real sentence to count.
            if len(heard) >= UNSCRIPTED_WORDS * (2 if big_feeling(folder) else 1):
                flags.append(dict(check='speech', t=0, text='Someone talks in a shot with no lines: "%s".' % ' '.join(heard)[:120],
                                  spans=[[w['start'], w['end']] for w in spoken if 'start' in w and 'end' in w]))
        except Exception as error:   # no checker, no sound, a decode error: the other checks go on
            notes.append('Speech not checked: %s' % error)
    if lines:
        try:
            from ..subtitle_ears import decode_mono, EarsError
            audio = decode_mono(video)
            words = speech.heard_words(audio)
            flags += speech.line_flags(lines, words)
            span = speech.voice_span(words, fps, len(frames))
            notes.append('Heard: "%s"' % ' '.join(w['text'] for w in words)[:300] if words else 'No speech heard.')
        except (Unavailable, EarsError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            notes.append('Speech not checked: %s' % error)
    try:
        result = run_faces(video, cards, mouth=span)
        if angle_faces():
            use_angles(result.get('samples'))
        if bar_unset():
            notes.append('Faces were scored with %s, whose pass mark is not set yet (FREEVIDEO_FACE_BAR); %.2f is used meanwhile.' % (face_model(), DEFAULT_BAR))
        # The lips measured are the biggest face's. With two or more faces on screen that is often the listener: the
        # reading swung from 250 ms early to 250 ms late across takes of one two-person shot (2 Dec 2026), so it is
        # only given when one face is on screen through the speech.
        crowd = sum(1 for sample in result.get('samples') or () if len(sample.get('faces') or ()) > 1)
        if span and crowd * 2 > len(result.get('samples') or ()):
            # Each speaker's own mouth, line by line, and the wrong mouth moving (lips.py, 11 Dec 2026); the note only
            # when that cannot be done (an old worker, a hand-written prompt, no line heard).
            per_speaker = None
            try:
                from . import lips
                per_speaker = lips.speaker_flags((folder / 'prompt.txt').read_text(encoding='utf-8'), words,
                                                 result.get('mouths'), result.get('samples'),
                                                 speech.loudness(audio, fps, *span), fps, span[0])
            except (OSError, ValueError, KeyError, TypeError, ImportError):
                per_speaker = None
            if per_speaker is None:
                notes.append('Lip sync not measured: more than one face is on screen, so the lips cannot be tied to the voice.')
            else:
                flags += per_speaker[0]
                notes += per_speaker[1]
        elif span:
            sync, said = speech.sync_flags(speech.lip_lag(result.get('mouth') or [], speech.loudness(audio, fps, *span)), fps)
            flags += sync
            notes += said
        # A half-size draft (preview) has half-size faces: the smallest scored face scales with the picture.
        min_px = min(MIN_FACE_PX, max(32, round(MIN_FACE_PX * (result.get('height') or 1472) / 1472)))
        known = [c['name'] for c in cards if c['name'] in result.get('refs', {})]
        tracks, small = assign(result['samples'], known, min_px, strangers=only_cast(folder, known, result['samples'], min_px))
        tracks = {c['name']: tracks.get(c['name'], []) for c in cards}
        flags += extra_people(folder, known, result['samples'], result.get('height'))
        talking = len(cards) > 1 and conversation(folder)
        faces = [face_summary(card, tracks[card["name"]], min_px, talking) for card in cards]
        flags += motion_flags(tracks, result.get('width') or 0, [f['t'] for f in flags if f['check'] in ('cut', 'pop')])
        for card in cards:
            if not card['pictures'] or card['name'] not in result.get('refs', {}):
                notes.append('%s\'s card has no face picture the checker could read; add a face or front picture.' % card['name'])
        if not cards:
            counted = max((len(s['faces']) for s in result['samples']), default=0)
            notes.append('No cast cards in this take, so faces were counted (up to %d at once) but not scored.' % counted)
        if small:
            notes.append('%d face sightings were under %d px and not scored.' % (small, min_px))
    except (Unavailable, OSError, ValueError, subprocess.TimeoutExpired) as error:
        notes.append('Faces not checked: %s' % error)
    heard_voices = None
    if lines and audio is not None and words:
        # Does each speaker sound like their card's voice clip (voices.py, 11 Dec 2026)? Advice only.
        try:
            from . import lips, voices
            spans = lips.line_times((folder / 'prompt.txt').read_text(encoding='utf-8'), words)
            embed = voices.embed_function() if spans else None
            if spans and embed is None:
                notes.append('Voices not checked: the dubbing voice model is not installed.')
            elif spans:
                found = voices.line_voices(audio, [(name, start, end) for name, _, start, end in spans], embed)
                cache = Path(output_root) / 'FreeVideo' / '.agent' / 'voice-vectors'
                known = {c['name']: voices.card_vector(c['voice'], embed, cache) for c in cards if c.get('voice')}
                flags += voices.take_flags(found, known, {name: start for name, _, start, _ in reversed(spans)})
                heard_voices = {name: [round(float(x), 4) for x in vector] for name, vector in voices.mean_vectors(found).items()}
        except Exception as error:  # noqa: BLE001 - advice only: the other checks go on
            notes.append('Voices not checked: %s' % type(error).__name__)
    shimmer_added = None
    source = upscale_source(output_root, folder)
    if source is not None:
        # An upscale (plan 6.6): judged against its own source, at the source's size, for detail that crawls.
        from . import shimmer
        try:
            shimmer_added = shimmer.added(video, source)
            flags += shimmer.flags(shimmer_added)
        except (OSError, ValueError) as error:
            notes.append('Shimmer not checked: %s' % error)
    exposure = None
    try:
        from ..film_look import exposure as measure_exposure
        exposure = measure_exposure(video)
    except Exception as error:   # advice only: an unreadable frame never stops the other checks
        notes.append('Exposure not checked: %s' % error)
    passed = (all(f['passed'] is not False for f in faces) and not [f for f in flags if not advice_only(f)]
              and not (cards and not faces))
    report = dict(version=1, id=identity, passed=passed, checks_passed=passed, frames=len(frames), fps=fps, faces=faces, flags=flags, notes=notes)
    if exposure is not None:
        report['exposure'] = exposure
    if heard_voices:
        report['voices'] = heard_voices   # per speaker, for the film's voice check (productions_finish._film_report)
    if shimmer_added:
        report['shimmer'] = dict(added_median=round(float(sorted(shimmer_added.values())[len(shimmer_added) // 2]), 3),
                                 added_worst=round(max(shimmer_added.values()), 3), moments=len(shimmer_added))
    (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def saved(output_root, identity):
    path = take_folder(output_root, identity) / FILE
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def upscale_source(output_root, folder):
    """The source video of an upscaled take (comfy-request.json's upscaled_work), or None."""
    try:
        source = json.loads((Path(folder) / 'comfy-request.json').read_text(encoding='utf-8')).get('upscaled_work')
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(source, str) or not source:
        return None
    root = Path(output_root).resolve()
    path = (root / source).resolve()          # an absolute path stays as it is
    return path if path.is_relative_to(root) and path.is_file() else None


def ensemble_take(folder):
    """Whether the take was made with the Ensemble model (from the graph its video carries)."""
    from ..remake import saved_graph
    try:
        graph = saved_graph(folder)
    except (ValueError, OSError):
        return False
    return any(n.get('class_type') == 'FreeVideoGenerate' and n.get('inputs', {}).get('model') == 'ensemble' for n in graph.values())


def schedule(video):
    """Check a take that just finished, on a background thread; a failed check never touches the take."""
    import logging
    import threading
    video = Path(video)
    identity = '%s/%s' % (video.parent.parent.name, video.parent.name)

    def run():
        try:
            import folder_paths
            report = build(folder_paths.get_output_directory(), folder_paths.get_input_directory(), identity)
            if any(f['check'] == 'pop' for f in report['flags']) and ensemble_take(video.parent):
                # Ensemble takes always open with a short blend (2-3 frames); a remake or retake of one is cut the same way.
                report = trim_opening(folder_paths.get_output_directory(), folder_paths.get_input_directory(), identity)
            logging.info('[Eclipse] Report Card %s: %s', identity, 'pass' if report['passed'] else
                         '; '.join(f['text'] for f in report['faces'] + report['flags'] if f.get('passed') is not True)[:400])
        except Exception as error:
            logging.warning('[Eclipse] Report Card not made for %s: %s', identity, error)
    threading.Thread(target=run, name='eclipse-report-card', daemon=True).start()


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_report_card', False):
        return
    server._freevideo_report_card = True
    busy = asyncio.Semaphore(1)   # one check at a time: each holds a few CPU cores for a few seconds

    @server.routes.get('/freevideo/report-card')
    async def read(request):
        try:
            report = await asyncio.to_thread(saved, folder_paths.get_output_directory(), request.query.get('id'))
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        return web.json_response(report, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/report-card')
    async def make(request):
        # The custom header keeps other websites from starting checks without the browser's pre-check.
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            cards = body.get('cards') or []
            if not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
                raise ValueError('cards must be a list of card ids')
            async with busy:
                report = await asyncio.to_thread(build, folder_paths.get_output_directory(),
                                                 folder_paths.get_input_directory(), body.get('id'), cards)
        except (ValueError, TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except Unavailable as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})

    @server.routes.get('/freevideo/checkers')
    async def checkers(request):
        """Whether the face check and the speech check can run here, and what is missing (checkers.py)."""
        from .checkers import status
        found = await asyncio.to_thread(status, request.query.get('refresh') == '1')
        # The page shows whether each works and why not; where its Python sits stays on this computer.
        return web.json_response({name: {k: v for k, v in row.items() if k != 'python'} for name, row in found.items()},
                                 headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/checkers/setup')
    async def checkers_setup(request):
        """Set a checker up on this computer: its own environment, a fixed list of packages and its model. The body
        names only which one ('faces' or 'speech')."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        from .checkers import start_setup, PACKAGES
        try:
            name = (await request.json()).get('which')
        except Exception:
            name = None
        if name not in PACKAGES:
            return web.json_response(dict(error='which must be faces or speech'), status=400)
        return web.json_response(dict(started=start_setup(name)))

    @server.routes.post('/freevideo/report-card/rank')
    async def ranked(request):
        """Best take first among several saved takes (plan step 1.2: best-take picker)."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            ids = body.get('ids')
            if not isinstance(ids, list) or not 2 <= len(ids) <= 16 or not all(isinstance(i, str) for i in ids):
                raise ValueError('ids must list 2 to 16 saved takes')
            async with busy:
                reports = await asyncio.to_thread(rank, folder_paths.get_output_directory(),
                                                  folder_paths.get_input_directory(), list(dict.fromkeys(ids)))
        except (ValueError, TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except Unavailable as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(reports, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/report-card/continuity')
    async def continuity(request):
        """Colour across several takes in film order; with look=true also set and wardrobe at each cut (plan 1.3)."""
        from .continuity import check
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            ids = body.get('ids')
            if not isinstance(ids, list) or not 2 <= len(ids) <= 16 or not all(isinstance(i, str) for i in ids):
                raise ValueError('ids must list 2 to 16 saved takes')
            service = None
            if body.get('look') is True:
                service = getattr(server, '_freevideo_prompt_vlm', None)
                running, pending = server.prompt_queue.get_current_queue()
                if service is None or running or pending:
                    return web.json_response(dict(error='The picture reader is free only when no video is rendering; ask again then.'), status=409)
            async with busy:
                result = await asyncio.to_thread(check, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                                 list(dict.fromkeys(ids)), service, ordered=False)
        except (TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except (ValueError, RuntimeError, OSError) as error:
            return web.json_response(dict(error='Continuity not checked: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    from .drafts import Runs
    runs = Runs()

    @server.routes.post('/freevideo/report-card/drafts')
    async def drafts(request):
        """Draft several seeds small, check each, finish only the best (plan step 1.2). Body: {spec, drafts}, where
        spec is an agent generate job without takes, seed or preview."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        jobs = getattr(server, '_freevideo_agent', None)
        if jobs is None:
            return web.json_response(dict(error='Drafting needs the agent API, which is off in this installation.'), status=409)
        try:
            body = await request.json()
            spec, count = body.get('spec'), body.get('drafts', 3)
            if not isinstance(spec, dict) or not isinstance(spec.get('prompt'), str) or type(count) is not int or not 2 <= count <= 6:
                raise ValueError('spec needs a prompt, and drafts is 2 to 6')
            state = runs.start(jobs, spec, count, folder_paths.get_output_directory(), folder_paths.get_input_directory())
        except (ValueError, TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        return web.json_response(state)

    @server.routes.get('/freevideo/report-card/drafts')
    async def draft_state(request):
        state = runs.get(request.query.get('id'))
        if state is None:
            raise web.HTTPNotFound(text='Unknown draft run')
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/report-card/trim')
    async def trim(request):
        """Cut an opening jump (pop) off a saved take; the original is kept beside it as video.untrimmed.mp4."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            async with busy:
                report = await asyncio.to_thread(trim_opening, folder_paths.get_output_directory(),
                                                 folder_paths.get_input_directory(), body.get('id'))
        except (ValueError, TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except (Unavailable, OSError) as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/report-card/sync')
    async def sync(request):
        """{id, move: true}: line a take's voice up with the lips (the lip-sync flag's offset); the original stays as
        video.unsynced.mp4. Without move: the measure only, nothing changed."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            if body.get('move') is not True:
                # Asking is not moving: a call meant to read the measure rewrote a good take's sound 83 ms early
                # (2 Dec 2026). Without "move": true the take is left alone and only the measure is given.
                report = await asyncio.to_thread(saved, folder_paths.get_output_directory(), body.get('id'))
                flag = next((f for f in (report or {}).get('flags', []) if f.get('check') == 'lip_sync'), None)
                return web.json_response(dict(moved=False, lip_sync=flag, voice_shift_ms=(report or {}).get('voice_shift_ms', 0),
                                              note='Nothing was changed. Send "move": true to move the sound by the measured offset.'),
                                         headers={'Cache-Control': 'no-store'})
            async with busy:
                report = await asyncio.to_thread(line_up_voice, folder_paths.get_output_directory(),
                                                 folder_paths.get_input_directory(), body.get('id'))
        except (TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except (ValueError, Unavailable, OSError) as error:
            return web.json_response(dict(error=str(error)), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/report-card/look')
    async def look(request):
        """The picture reader's questions (wardrobe, set, hands, people) on one take, added to its Report Card."""
        from .look import look as ask_pictures
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        service = getattr(server, '_freevideo_prompt_vlm', None)
        running, pending = server.prompt_queue.get_current_queue()
        if service is None:
            return web.json_response(dict(error='The picture reader is not available in this installation.'), status=409)
        if running or pending:
            return web.json_response(dict(error='The picture reader uses the graphics card: ask again when no video is rendering.'), status=409)
        try:
            body = await request.json()
            identity = body.get('id')
            output, inputs = folder_paths.get_output_directory(), folder_paths.get_input_directory()
            async with busy:
                report = await asyncio.to_thread(saved, output, identity) or await asyncio.to_thread(build, output, inputs, identity)
                report = await asyncio.to_thread(ask_pictures, service, output, inputs, identity, report)
        except (TypeError, AttributeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except ValueError as error:
            words = {'busy': 'The picture reader is busy with another job; try again in a moment.',
                     'model_missing': 'The picture reader is not installed yet (Settings, prompt helper).'}
            return web.json_response(dict(error=words.get(str(error), str(error))), status=409)
        except (Unavailable, RuntimeError, OSError) as error:
            return web.json_response(dict(error='Picture questions failed: %s' % error), status=409)
        return web.json_response(report, headers={'Cache-Control': 'no-store'})


# Flags that make a take unusable for the director's judge; the rest are worth a look (a pop is trimmed, a lip-sync
# offset is shifted).
PROBLEMS = ('back_to_start', 'walk_back', 'line', 'speech', 'people', 'changes', 'differences', 'problems', 'posture')


def advice_only(flag):
    """A flag that is shown on the card but never fails a take, picks between takes or reaches a film's judge: the
    lip-sync reading (also on cards saved before it was marked as advice)."""
    return bool(flag.get('advice')) or flag.get('check') == 'lip_sync'


def take_qa_part(report):
    """(problems, notes) in take_qa's words, so the director drops takes whose faces or motion fail (plan step 1.2)."""
    problems, notes = [], []
    for face in report.get('faces') or ():
        if face.get('passed') is False:
            problems.append("%s's face %.2f, under %.2f" % (face['name'], face['median'], face['bar']))
        elif face.get('passed'):
            dip = face.get('worst')
            if dip is not None and dip < level(WORST_SECOND):   # a warning only: the pass mark stays the middle score
                notes.append("%s's face %.2f, but %.2f %s" % (face['name'], face['median'], dip, FACE_DIP))
            else:
                notes.append("%s's face %.2f" % (face['name'], face['median']))
    for flag in (report.get('flags') or []) + ((report.get('look') or {}).get('flags') or []):
        if advice_only(flag):
            continue    # not said to the film's judge at all: a rough lip-sync reading cost good takes as a "reason"
        (problems if flag.get('check') in PROBLEMS else notes).append(flag['text'].rstrip('.'))
    for flag in (report.get('exposure') or {}).get('flags') or []:
        notes.append(flag['text'].rstrip('.'))
    # A check that could not run is said, so a film never looks checked when it was not (see unchecked()).
    notes += [str(note).rstrip('.') for note in report.get('notes') or () if str(note).startswith(NOT_CHECKED + ('Made-up talking',))]
    return problems, notes


NOT_CHECKED = ('Faces not checked', 'Speech not checked')
CUT_MATCH = 0.6   # s, as take_qa: a cut this close to a planned one is that cut
OPENING_RESTART = 2.   # s: a jump to another picture this early fails the take whatever take_qa saw


def unchecked(lines):
    """Which of 'faces' and 'speech' a take's check lines say could not be checked."""
    starts = (('faces', ('Faces not checked',)), ('speech', ('Speech not checked', 'lines not checked')))
    return [name for name, begin in starts if any(str(line).startswith(begin) for line in lines or ())]


def unplanned_cuts(report, planned, seen=None):
    """Seconds where the take jumps to another shot although its prompt asks for no cut there. `planned` lists the
    cuts the prompt asks for (empty for one continuous shot); `seen` are the cuts take_qa found, and when given both
    checks must agree, so a flash or a fast move is not taken for a cut."""
    found = [f['t'] for f in report.get('flags') or () if f.get('check') == 'cut']
    return [t for t in found if all(abs(t - p) > CUT_MATCH for p in planned)
            and (seen is None or any(abs(t - c) <= CUT_MATCH for c in seen))]


def for_take(output_root, input_root, identity, planned=None, seen=None):
    """The take's Report Card (made now unless the background check already saved one), as take_qa problems/notes.
    With `planned` (the cuts the prompt asks for), a jump to another shot it does not ask for is a problem: the take
    restarted or changed angle on its own, which the cut then shows as a jump."""
    report = saved(output_root, identity) or build(output_root, input_root, identity)
    problems, notes = take_qa_part(report)
    if planned is not None:
        jumps = unplanned_cuts(report, planned, seen)
        # A jump in the opening seconds is the take restarting from another picture (a studio still morphing into the
        # set): take_qa can miss a slow one, so the Report Card's own reading is enough there (3 Dec 2026, "One Tap").
        jumps = sorted(set(jumps) | {t for t in unplanned_cuts(report, planned) if t <= OPENING_RESTART})
        if jumps:
            problems.append('the picture jumps to another shot at %s, which the script does not ask for'
                            % ', '.join('%.1f s' % t for t in jumps))
    return problems, notes


def score(report):
    """Sort key for picking the best of several takes: passing first, then the weakest face, then fewest flags."""
    medians = [f['median'] for f in report.get('faces') or () if f.get('median') is not None]
    flags = (len([f for f in report.get('flags') or () if not advice_only(f)])
             + len((report.get('look') or {}).get('flags') or ()))
    problems = len(take_qa_part(report)[0])
    return (bool(report.get('passed')), -problems, min(medians) if medians else 0., -flags)


def rank(output_root, input_root, identities):
    """The takes best first, each with its Report Card (made now where missing)."""
    reports = [saved(output_root, i) or build(output_root, input_root, i) for i in identities]
    return sorted(reports, key=score, reverse=True)


TRIM_LIMIT = 6   # an opening jump up to this many frames is cut away; a later one is a real problem, not a pop


_trim_locks, _trim_guard = {}, __import__('threading').Lock()


def trim_opening(output_root, input_root, identity):
    """One trim at a time per take (the check after a take and the Ensemble dialog may both ask)."""
    with _trim_guard:
        lock = _trim_locks.setdefault(identity, __import__('threading').Lock())
    with lock:
        return _trim_opening(output_root, input_root, identity)


def _swap(source, destination):
    """Path.replace that waits out a file still held open on Windows (a player, the browser's preview or a virus scan
    holds a take for a moment after it is saved; a second take failed on "file in use" while the first was trimmed)."""
    import time
    for attempt in range(12):
        try:
            return source.replace(destination)
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(.25 * (attempt + 1))


def _trim_opening(output_root, input_root, identity):
    """Cuts the frames before an opening jump (the Report Card's pop) from a take, sound with them, keeps the original
    as video.untrimmed.mp4 and checks the take again; a blend can span a few frames, so it repeats while a pop is left
    within TRIM_LIMIT frames of the original start. Returns the new report, or the old one when there is nothing to cut."""
    from fractions import Fraction
    from ..agent.media import assemble
    folder = take_folder(output_root, identity)
    report = saved(output_root, identity) or build(output_root, input_root, identity)
    video, original = folder / 'video.mp4', folder / 'video.untrimmed.mp4'
    cut = report.get('trimmed_frames', 0)
    for _ in range(3):
        pop = next((f for f in report['flags'] if f['check'] == 'pop'), None)
        if pop is None or cut + pop['frame'] + 1 > TRIM_LIMIT:
            return report
        cut += pop['frame'] + 1
        if not original.exists():
            _swap(video, original)
        trimmed = folder / 'video.trimmed.mp4'
        assemble([dict(path=str(original), start=Fraction(cut, int(report.get('fps') or 24)))], trimmed, master=True)
        _swap(trimmed, video)
        report = build(output_root, input_root, identity)
        report['trimmed_frames'] = cut
        (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def trim_film_take(output_root, input_root, identity):
    """A film take's opening jump cut away before the take is judged and joined (trim_opening); True when it was cut.
    A take without one is left untouched."""
    report = saved(output_root, identity) or build(output_root, input_root, identity)
    if not any(f.get('check') == 'pop' for f in report.get('flags') or ()):
        return False
    return trim_opening(output_root, input_root, identity).get('trimmed_frames', 0) > report.get('trimmed_frames', 0)


def hush_film_take(output_root, input_root, identity):
    """Made-up talking taken out of a film take that has no lines, before the take is judged: video models talk even
    when the prompt asks for no speech, so a new take rarely cures it. The heard words are replaced by the take's own
    background (media.hush), the original stays as video.voiced.mp4, and the take is checked again, so talking that is
    still heard afterwards still counts against it. Done once per take; True when the sound was changed."""
    with _trim_guard:
        lock = _trim_locks.setdefault(identity, __import__('threading').Lock())
    with lock:
        from ..agent.media import hush_voice
        folder = take_folder(output_root, identity)
        video, original = folder / 'video.mp4', folder / 'video.voiced.mp4'
        if original.exists():
            return False
        report = saved(output_root, identity) or build(output_root, input_root, identity)
        spans = next((f.get('spans') for f in report.get('flags') or () if f.get('check') == 'speech' and f.get('spans')), None)
        if not spans:
            return False
        cleaned = folder / 'video.hushed.mp4'
        cleaned.unlink(missing_ok=True)
        fill = hush_voice(video, cleaned, spans)
        _swap(video, original)
        _swap(cleaned, video)
        kept = {key: report[key] for key in ('trimmed_frames', 'voice_shift_ms') if key in report}
        report = build(output_root, input_root, identity)
        report.update(kept, voice_removed=fill)
        report.setdefault('notes', []).append('Made-up talking was taken out of this shot\'s sound (%s in its place).'
                                              % ('the shot\'s own background' if fill == 'tone' else 'silence'))
        (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
        return True


def line_up_voice(output_root, input_root, identity):
    """Moves a take's sound by the Report Card's lip-sync offset, so the voice meets the lips without a new take. The
    first original is kept as video.unsynced.mp4 and every shift starts from it (the total offset is saved as
    voice_shift_ms), then the take is checked again. Returns the new report, or the old one when sync was not flagged."""
    with _trim_guard:
        lock = _trim_locks.setdefault(identity, __import__('threading').Lock())
    with lock:
        from ..agent.media import shift_audio
        folder = take_folder(output_root, identity)
        report = saved(output_root, identity) or build(output_root, input_root, identity)
        sync = next((f for f in report.get('flags', []) if f.get('check') == 'lip_sync'), None)
        if sync is None or not sync.get('ms'):
            return report
        total = report.get('voice_shift_ms', 0) - int(sync['ms'])   # voice late (ms > 0) moves it earlier
        if abs(total) > 1000:
            raise ValueError('The voice is more than a second away from the lips; make another take instead.')
        video, original, moved = folder / 'video.mp4', folder / 'video.unsynced.mp4', folder / 'video.synced.mp4'
        if not original.exists():
            _swap(video, original)
        moved.unlink(missing_ok=True)
        shift_audio(original, moved, total / 1000)
        _swap(moved, video)
        report = build(output_root, input_root, identity)
        report['voice_shift_ms'] = total
        (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
        return report


FILM_SYNC_LIMIT = 250   # ms: a film take's voice is moved at most this far by itself; further off is a real fault


def film_look_on():
    """Whether a finished film has its kept takes read by the picture reader (people, hands, set, wardrobe, pose)
    before its report is written. Off unless FREEVIDEO_FILM_LOOK is set: the reader uses the graphics card, and the
    pose question is new."""
    return os.environ.get('FREEVIDEO_FILM_LOOK', '').strip().lower() in ('1', 'true', 'yes', 'on')


def look_film_take(service, output_root, input_root, identity):
    """The picture questions on one kept take of a film, once: (problems, notes) in take_qa's words, or None when the
    take was already read. The Report Card on disk gets the answers as it does from the Check pictures button."""
    from .look import look
    report = saved(output_root, identity) or build(output_root, input_root, identity)
    if isinstance(report.get('look'), dict):
        return None
    report = look(service, output_root, input_root, identity, report)
    found = report.get('look') or {}
    problems = [f['text'].rstrip('.') for f in found.get('flags') or () if f.get('check') in PROBLEMS]
    notes = [f['text'].rstrip('.') for f in found.get('flags') or () if f.get('check') not in PROBLEMS]
    return problems, notes


def film_sync_match():
    """How sure the lip-sync measurement must be (its match, 0-1) before a film take's voice is moved by itself. None
    (the default) leaves every take as it is: the right value has to come from measured takes first. Set with
    FREEVIDEO_FILM_SYNC_MATCH, for example 0.4."""
    # Switched off whatever the setting says: a take measured 250 ms out was right by eye, and the same take moved to
    # a measured 0 ms looked wrong (2 Dec 2026), so the measurement cannot be trusted to move a voice by itself yet.
    return None


def sync_film_take(output_root, input_root, identity, match=None):
    """A film take whose voice is clearly off the lips has its sound moved onto them before it is judged
    (line_up_voice), when the measurement is sure enough (`match`, else film_sync_match) and the offset is small enough
    to be a delay and not a fault. A move that does not bring the voice closer is undone. True when the sound was moved."""
    match = film_sync_match() if match is None else match
    if match is None:
        return False
    report = saved(output_root, identity) or build(output_root, input_root, identity)
    if report.get('voice_shift_ms'):
        return False        # once per take

    def off(found):
        return next((f for f in found.get('flags') or () if f.get('check') == 'lip_sync'), None)
    before = off(report)
    if before is None or (before.get('match') or 0) < match or not 0 < abs(before.get('ms') or 0) <= FILM_SYNC_LIMIT:
        return False
    after = off(line_up_voice(output_root, input_root, identity))
    if after is not None and abs(after.get('ms') or 0) >= abs(before['ms']):
        folder = take_folder(output_root, identity)
        original = folder / 'video.unsynced.mp4'
        if original.exists():       # no better: the take goes back to how it was made
            _swap(original, folder / 'video.mp4')
            build(output_root, input_root, identity)
        return False
    return True


def drifted(video, opening):
    """(why, redo) for a continuing part (plan step 3.2), or None. A jump to another shot or a drift back to the opening
    shot of the whole video is made again (redo True); walking back is only noted, since a script may ask for an exit."""
    import numpy as np
    fps, part = small_frames(video)
    _, first = small_frames(opening)
    for flag in frame_flags(part, fps):
        if flag['check'] in ('cut', 'back_to_start'):
            return flag['text'], True
    start = first[:1]
    if start.shape[1:] == part.shape[1:]:
        back = return_to_start(np.concatenate([start, part]))
        if back is not None:
            return 'Drifts back to the opening shot of the video at %.1f s.' % ((back - 1) / fps), True
    try:   # walking back: the biggest face each second, whoever it is
        result = run_faces(video, [])
    except (Unavailable, OSError, ValueError, subprocess.TimeoutExpired):
        return None
    track = []
    for sample in result['samples']:
        faces = [f for f in sample['faces'] if f['box'][3] - f['box'][1] >= MIN_FACE_PX]
        if faces:
            x0, y0, x1, y1 = max(faces, key=lambda f: f['box'][3] - f['box'][1])['box']
            track.append(dict(t=sample['t'], x=(x0 + x1) / 2, size=y1 - y0))
    flags = motion_flags({'The main person': track}, result.get('width') or 0)
    return (flags[0]['text'], False) if flags else None
