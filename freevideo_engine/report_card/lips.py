"""Lip sync in takes with two or more faces (11 Dec 2026): each speaker's own mouth against the voice, line by line, and
a flag when the listener's mouth moves with a line more than the speaker's does (the model gave the line to the wrong
face). Advice only, like every lip-sync reading: Jason judges lip sync by eye (2 Dec 2026)."""
import re

PAD = .2            # seconds added each side of a line
WRONG_MARGIN = .15  # a listener's match must beat the speaker's by this much...
WRONG_FLOOR = .35   # ...and be at least this, to say the wrong mouth moves
AGREE = 2           # frames: per-line lags this close give one offset the voice can be moved by

SAY = re.compile(r'(?P<who><Subject \d+>|[A-Z][\w\'-]*(?: [A-Z][\w\'-]*)*)(?: with an? [^<>()]*? voice)? \(S\d+\) [^:<]*: '
                 r'<d>\[[^\]]*\]\s*(?P<text>.*?)</d>', re.S)
SUBJECT = re.compile(r'<Subject (\d+)> is ([^:.(<]+?)\s*[:.(]')


def spoken_by(text):
    """[(name, line text)] in prompt order, for lines written the way the film prompt writes them (drama.prompt say():
    "Scarlett with a warm voice (S1) says quietly: <d>[English] ...</d>"); names written as <Subject N> are read back
    from the subject_definitions. [] for other prompts (hand-written ones)."""
    subjects = {}
    for n, name in SUBJECT.findall(text or ''):     # the definition comes first; "Ben is on the right" later names nobody
        subjects.setdefault('<Subject %s>' % n, name.strip())
    found = []
    for hit in SAY.finditer(text or ''):
        who = subjects.get(hit.group('who'), hit.group('who'))
        if who.startswith('<Subject'):
            continue
        found.append((who.strip(), hit.group('text').strip()))
    return found


def _iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.


def mouth_by_name(mouths, samples, fps, first):
    """{name: [opening or None per frame]}: each frame's faces matched to the named faces of the nearest face sample in
    time (largest overlap, at least 0.3); a name not matched on a frame gets None."""
    named = []
    for sample in samples or ():
        best = {}
        for face in sample.get('faces') or ():
            name, score = face.get('name'), face.get('score')
            if name and isinstance(score, (int, float)) and face.get('box') and (name not in best or score > best[name]['score']):
                best[name] = face
        named.append((sample.get('t', 0), best))
    names = sorted({name for _, best in named for name in best})
    series = {name: [] for name in names}
    for index, faces in enumerate(mouths or ()):
        t = (first + index) / fps
        here = min(named, key=lambda row: abs(row[0] - t))[1] if named else {}
        for name in names:
            box = here.get(name, {}).get('box')
            match = max(((_iou(box, f['box']), f) for f in faces or () if box and f.get('box')), key=lambda x: x[0], default=(0, None))
            series[name].append(match[1]['open'] if match[1] is not None and match[0] >= .3 else None)
    return series


def line_times(text, words):
    """[(name, line, start, end)] for each film-prompt line (spoken_by) the speech check heard (match_lines)."""
    from ..subtitle_sherpa import match_lines
    lines = spoken_by(text)
    heard = [dict(text=w['text'].strip(' .,!?;:"'), start=w['start'], end=w['end']) for w in words or ()]
    heard = [w for w in heard if w['text']]
    if not lines or not heard:
        return []
    return [(who, line, m['start'], m['end']) for (who, line), m in zip(lines, match_lines([l for _, l in lines], heard))
            if m.get('matched')]


def speaker_flags(text, words, mouths, samples, voice, fps, first):
    """(flags, notes) for a take with two or more faces, or None when per-speaker data cannot be made (no mouths, no
    speakers in the prompt, or no line heard): the caller then keeps its old note."""
    from ..subtitle_sherpa import match_lines
    from .speech import lip_lag, sync_flags
    lines = spoken_by(text)
    if not mouths or not lines or not words:
        return None
    heard = [dict(text=w['text'].strip(' .,!?;:"'), start=w['start'], end=w['end']) for w in words]
    heard = [w for w in heard if w['text']]
    matches = match_lines([line for _, line in lines], heard) if heard else []
    series = mouth_by_name(mouths, samples, fps, first)
    flags, notes, lags = [], [], []
    for (speaker, line), match in zip(lines, matches):
        if not match.get('matched') or speaker not in series:
            continue
        a = max(0, int((match['start'] - PAD) * fps) - first)
        b = min(len(voice), int((match['end'] + PAD) * fps) - first + 1)
        if b - a < 24:
            continue
        own = lip_lag(series[speaker][a:b], voice[a:b])
        mine = own[1] if own else 0.
        for other, values in series.items():
            if other == speaker:
                continue
            theirs = lip_lag(values[a:b], voice[a:b])
            if theirs and theirs[1] >= WRONG_FLOOR and theirs[1] >= mine + WRONG_MARGIN:
                flags.append(dict(check='lip_sync', kind='wrong_speaker', t=round(match['start'], 2), advice=True,
                                  text='"%s": %s\'s mouth moves with this line more than %s\'s does.' % (line[:60], other, speaker)))
        if own:
            lags.append((speaker, line, own))
    if not lags and not flags:
        return None
    if lags and max(l[2][0] for l in lags) - min(l[2][0] for l in lags) <= AGREE:
        # One offset for the whole take only when every line agrees: the voice shift reads a single offset.
        frames = sorted(l[2][0] for l in lags)[len(lags) // 2]
        found, said = sync_flags((frames, min(l[2][1] for l in lags)), fps)
        who = ', '.join(dict.fromkeys(l[0] for l in lags))
        flags[:0] = [dict(f, text='%s: %s' % (who, f['text'])) for f in found]
        notes += ['%s: %s' % (who, n) for n in said]
    else:
        for speaker, line, lag in lags:
            for f in sync_flags(lag, fps)[0]:
                # Lines disagree, so no single offset: no ms, and the take's voice is not moved.
                flags.append(dict(check='lip_sync', kind='line_sync', t=0, advice=True,
                                  text='%s, "%s": %s' % (speaker, line[:40], f['text'])))
    return flags, notes
