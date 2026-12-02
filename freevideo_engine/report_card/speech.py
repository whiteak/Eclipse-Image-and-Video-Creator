"""Report Card speech check (plan step 1.1): are the prompt's spoken lines heard, and do the lips match the voice?

The words are heard by faster-whisper in its own process (hear.py); the lines are laid over them with the subtitle
aligner (subtitle_sherpa.match_lines), so a line counts as heard only when most of its words were really said. The
lip-sync offset compares the mouth opening of the biggest face (faces.py, insightface 106 landmarks) with the loudness
of the voice frame by frame, over the spoken part only.
"""
import json
import os
import re
import subprocess
from pathlib import Path

SPEECH_PYTHON_FALLBACK = Path(r'C:\Users\JASON\my-agent\backtalk\.venv\Scripts\python.exe')
TIMEOUT = 600
MAX_LAG = 8          # frames each way
OFF_FRAMES = 2       # an offset of this many frames (83 ms at 24 fps) or more is flagged
DIGIT = re.compile(r'\d')


def speech_python():
    from .checkers import own_python
    for value in (os.environ.get('FREEVIDEO_SPEECH_PYTHON'), own_python('speech'), SPEECH_PYTHON_FALLBACK):
        if value and Path(value).is_file():
            return str(value)
    return None


def heard_words(audio):
    """Timed words in 16 kHz mono audio (subtitle_ears.decode_mono)."""
    import tempfile
    import numpy as np
    from . import Unavailable
    python = speech_python()
    if python is None:
        raise Unavailable('No speech checker: set FREEVIDEO_SPEECH_PYTHON to a Python with faster-whisper.')
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'audio.npy'
        np.save(path, audio)
        result = subprocess.run([python, '-I', str(Path(__file__).with_name('hear.py'))], input=json.dumps(dict(audio=str(path))),
                                capture_output=True, text=True, timeout=TIMEOUT, creationflags=flags)
    if result.returncode:
        raise Unavailable('The speech checker stopped: ' + (result.stderr.strip().splitlines() or ['no message'])[-1])
    return settled(json.loads(result.stdout)['words'])


LONE_GAP = 1.5     # seconds of nothing after a word before it counts as cut off from the words that follow
LONG_WORD = .9     # a word the hearing stretched this long has been spread over silence


def settled(words):
    """The heard words with a stretched opening word put back beside its line. The hearing sometimes spreads the first
    word of a line back over the silence before it ("to" at 1.1-2.5 s, "being late" at 6.8 s), and the line then failed
    as not heard although every word was said (two of six takes, 2 Dec 2026); the early start also threw the lip-sync
    span. Such a word is moved to just before the word that follows it."""
    rows = [dict(word) for word in words]
    for index in range(len(rows) - 2, -1, -1):
        word, after = rows[index], rows[index + 1]
        try:
            alone = index == 0 or word['start'] - rows[index - 1]['end'] > LONE_GAP
            if alone and after['start'] - word['end'] > LONE_GAP and word['end'] - word['start'] > LONG_WORD:
                length = min(.3, .08 * max(1, len(word['text'].strip())))
                word['start'], word['end'] = max(0., after['start'] - length), after['start']
        except (KeyError, TypeError):
            continue
    return rows


def spoken_lines(folder):
    """The take's spoken lines: H3 dialogue tags (<d>[English] ...</d>, as films write them) and quoted speech."""
    import re
    from ..prompt_vlm.rules import split_source
    try:
        text = (folder / 'prompt.txt').read_text(encoding='utf-8')
    except OSError:
        return []
    # Reading only quotes missed every film line, so the line check never ran for films.
    return [re.sub(r'^\[[^\]]*\]\s*', '', line).strip() for line in split_source(text)[2]]


SHORT = (("won't", 'will not'), ("can't", 'can not'), ('cannot', 'can not'), ("n't", ' not'), ("'re", ' are'), ("'m", ' am'),
         ("'ll", ' will'), ("'ve", ' have'), ("'d", ' would'), ("'s", ' is'), ('gonna', 'going to'), ('wanna', 'want to'))


ONES = ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen '
        'eighteen nineteen').split()
TENS = 'twenty thirty forty fifty sixty seventy eighty ninety'.split()
EXTRA_WORDS = 3   # Words heard outside every line before it counts as extra talking.


def number_words(match):
    """A heard number in words, as the script writes it ("20" -> "twenty", "11:20" -> "eleven twenty")."""
    def say(n):
        if n < 20:
            return ONES[n]
        if n < 100:
            return TENS[n // 10 - 2] + (' ' + ONES[n % 10] if n % 10 else '')
        if n < 1000:
            return ONES[n // 100] + ' hundred' + (' ' + say(n % 100) if n % 100 else '')
        return ' '.join(ONES[int(d)] for d in str(n))
    return ' ' + ' '.join(say(int(part)) for part in re.split(r'[:.]', match.group(0)) if part) + ' '


def spelled_out(text):
    """The text with English short forms written in full ("it's" -> "it is"), the same way for a script line and for
    what was heard: a line written "It is ... you are" and spoken "It's ... you're" is the line (it failed the check
    on four of six takes, 2 Dec 2026). Used only to compare; "'s" and "'d" need not be the right long form."""
    text = text.replace('\u2019', "'")
    text = re.sub(r"\bo\s+'clock\b", "o'clock", text, flags=re.I)   # heard as two pieces: "o 'clock"
    text = re.sub(r'\d+(?:[:.]\d+)*', number_words, text)            # the hearing writes numbers as digits
    for short, full in SHORT:
        text = re.sub(re.escape(short) + r'\b', full, text, flags=re.I)
    return text


def _spread(heard):
    """Heard words with short forms in full, each part given its share of the word's time."""
    rows, joined = [], []
    for word in heard:   # a piece that starts with an apostrophe belongs to the word before it ("o" + "'clock")
        if joined and word['text'].startswith("'"):
            joined[-1] = dict(joined[-1], text=joined[-1]['text'] + word['text'], end=word['end'])
        else:
            joined.append(word)
    for word in joined:
        parts = spelled_out(word['text']).split()
        span = (word['end'] - word['start']) / max(1, len(parts))
        rows += [dict(text=part, start=word['start'] + span * i, end=word['start'] + span * (i + 1)) for i, part in enumerate(parts)]
    return rows


def line_flags(lines, words):
    """Flags for lines not heard, and for digits in a line (the model garbles spoken numbers)."""
    from ..subtitle_sherpa import match_lines
    flags = []
    heard = [dict(text=w['text'].strip(' .,!?;:"'), start=w['start'], end=w['end']) for w in words]
    heard = [w for w in heard if w['text']]
    matches = match_lines(lines, heard) if heard else [dict(matched=False)] * len(lines)
    if heard and not all(match['matched'] for match in matches):
        full = match_lines([spelled_out(line) for line in lines], _spread(heard))
        matches = [again if again['matched'] and not match['matched'] else match for match, again in zip(matches, full)]
    for line, match in zip(lines, matches):
        if DIGIT.search(line):
            flags.append(dict(check='digits', t=match.get('start', 0),
                              text='Numbers in "%s": spell them out (for example "Seven Sins"); spoken digits come out garbled.' % line[:80]))
        if not match['matched']:
            flags.append(dict(check='line', t=0, text='Line not heard clearly: "%s".' % line[:120]))
    # Words said besides the lines: a take that opened with seven made-up words and then said its line passed (2 Dec
    # 2026). Only when every line was found, so a garbled line is not counted twice.
    if heard and matches and all(match['matched'] for match in matches):
        spans = [(match['start'] - .05, match['end'] + .05) for match in matches]
        extra = [w for w in heard if not any(a <= (w['start'] + w['end']) / 2 <= b for a, b in spans)]
        if len(extra) >= EXTRA_WORDS:
            flags.append(dict(check='speech', t=extra[0]['start'], spans=[[w['start'], w['end']] for w in extra],
                              text='Words said besides the lines: "%s".' % ' '.join(w['text'] for w in extra)[:120]))
    return flags


def voice_span(words, fps, count):
    """[first, last] frame of the speech, padded a little, or None without words."""
    if not words:
        return None
    first = max(0, int((words[0]['start'] - .3) * fps))
    last = min(count - 1, int((words[-1]['end'] + .3) * fps))
    return [first, last] if last - first >= 2 * fps else None


def loudness(audio, fps, first, last):
    """Voice loudness (RMS) per video frame over [first, last] of 16 kHz mono audio."""
    import numpy as np
    step = 16000 / fps
    pieces = [audio[int(i * step):int((i + 1) * step)] for i in range(first, last + 1)]
    return np.array([np.sqrt(np.mean(np.square(p))) if p.size else 0. for p in pieces], dtype=np.float32)


def lip_lag(mouth, voice):
    """(lag in frames, correlation): positive means the voice comes after the lips. None when it cannot be told."""
    import numpy as np
    n = min(len(mouth), len(voice))
    m = np.array([np.nan if v is None else v for v in mouth[:n]], dtype=np.float64)
    if n < 24 or np.isnan(m).mean() > .5:
        return None
    m = np.nan_to_num(m, nan=np.nanmean(m))
    e = np.asarray(voice[:n], dtype=np.float64)
    if m.std() == 0 or e.std() == 0:
        return None
    m, e = (m - m.mean()) / m.std(), (e - e.mean()) / e.std()
    scores = {lag: float(np.corrcoef(m[:n - lag], e[lag:])[0, 1]) if lag >= 0 else float(np.corrcoef(m[-lag:], e[:n + lag])[0, 1])
              for lag in range(-MAX_LAG, MAX_LAG + 1)}
    best = max(scores, key=scores.get)
    # A best match at the end of the range is not a match: the true offset lies outside it, or there is no peak at all
    # and the curve only slopes. The range used to be 4 frames, and chosen takes in two films were both "167 ms late",
    # exactly 4 frames (2 Dec 2026).
    if abs(best) == MAX_LAG or scores[best] <= .15:
        return None
    return best, round(scores[best], 3)


def sync_flags(lag, fps):
    if lag is None:
        return [], ['Lip sync not measured: no clear talking face during the speech.']
    frames, score = lag
    ms = round(frames * 1000 / fps)
    if abs(frames) < OFF_FRAMES:
        return [], ['Lip sync within %d ms (match %.2f).' % (abs(ms), score)]
    which = 'after' if frames > 0 else 'before'
    # Advice, never a fail: the measure compares how far the mouth is open with how loud the voice is, and lips move
    # ahead of the sound they make. A take measured 250 ms out was judged right by eye, and moving its voice to a
    # measured 0 ms looked wrong (2 Dec 2026). So the card says what was measured and leaves the judging to the eye.
    return [dict(check='lip_sync', t=0, frames=frames, ms=ms, match=score, advice=True,
                 text='Lip sync may be off: the voice measures %d ms %s the lips. This measure is rough, so watch the '
                      'take before moving the voice %d ms %s.'
                      % (abs(ms), which, abs(ms), 'earlier' if frames > 0 else 'later'))], []
