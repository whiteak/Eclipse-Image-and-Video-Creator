"""The words of a shot with several people, made ready for the model (1 Jan 2027): names as <Subject N>, quoted lines as
H3 speech, and timed lines and interaction beats in H3's notation. The Ensemble shot sends what the user typed without
the prompt enhancer, so nothing else does this for it."""
import re

from .timed_prompt import WRITTEN, convert, language, sentence

SPOKEN = re.compile(r'<d>.*?(?:</d>|$)', re.S)
LETTERED = re.compile(r'<d>.*?(?:</d>|$)|"[^"\n]*"|\u201c[^\u201d\n]*\u201d|\u300c[^\u300d\n]*\u300d', re.S)
QUOTE = re.compile(r'"([^"\n]+)"|\u201c([^\u201d\n]+)\u201d|\u300c([^\u300d\n]+)\u300d')
SAYS = (r'(?:says|asks|replies|answers|whispers|shouts|calls|adds|murmurs|mutters|yells|cries|exclaims|responds|'
        r'continues|announces|warns|begs)')
VERB = re.compile(r'\b%s\b|[说說问問答喊]' % SAYS, re.I)
CLAUSE = re.compile(r'[;；]|,?\s+(?:and then|then|while|as)\s+|，?(?:然后|然後)')
SENTENCE_END = re.compile(r'[.!?。！？\n]')
SOUND = re.compile(r'(?m)^[ \t]*(?:overall_soundscape|non_diegetic_music)[ \t]*:')
OWN_LAYOUT = re.compile(r'(?m)^(?:summary|retention_analysis|detailed_description):')
TIME_ERRORS = {
    'out_of_range': 'Line %d has a time past the end of the shot. Use a time within its length.',
    'empty_cut': 'Line %d has nothing after the cut. Describe the new shot.',
    'bad_time': 'Line %d has a time that cannot be read. Write it like 0:02, then what happens.',
}


def _name(name):
    return r'(?<![\w<])%s(?!\w)' % re.escape(name)


def outside(pattern, text, change):
    """`change(part)` applied to the parts of `text` that `pattern` does not match."""
    out, at = [], 0
    for hit in pattern.finditer(text):
        out += [change(text[at:hit.start()]), hit.group()]
        at = hit.end()
    return ''.join(out + [change(text[at:])])


def tag_names(text, names):
    """Each name as <Subject N> (its place in `names`), except in spoken words and quoted lettering: "Thank you, Mia"
    was sent as "Thank you, <Subject 1>", so the voice had no name to say."""
    numbered = sorted(((name.strip(), number) for number, name in enumerate(names, 1) if name and name.strip()),
                      key=lambda pair: -len(pair[0]))

    def change(part):
        for name, number in numbered:
            part = re.sub(_name(name), '<Subject %d>' % number, part, flags=re.I)
        return part
    return outside(LETTERED, text, change)


def _speaker(before, names):
    """The end of the name that speaks in `before` (the sentence up to a quoted line), or None."""
    verbs = list(VERB.finditer(before))
    found = sorted((m.end(), m.start()) for name in names if name.strip() for m in re.finditer(_name(name.strip()), before, re.I))
    if not verbs or not found:
        return None
    verb = verbs[-1].start()
    found = [(end, start) for end, start in found if end <= verb]
    for end, _ in reversed(found):      # "Ben says", "Ben quietly says", "Ben (S1) says"
        if re.fullmatch(r'\s*(?:\(S\d+\)\s*)?(?:\w+ly\s+)?', before[end:verb]):
            return end
    if not found:
        return None
    # Otherwise the first person of the clause that holds the verb: "Anna turns to Ben and says" is Anna's line.
    clause = max((m.end() for m in CLAUSE.finditer(before) if m.end() <= verb), default=0)
    return next((end for end, start in found if start >= clause), found[0][0])


def speech(text, names, numbers=None):
    """Quoted lines with a speaking verb and a cast name before them, as H3 speech. Quotation marks mean lettering seen
    on screen to H3, and the lip check (report_card/lips.py) reads only the H3 form. Text that already has <d> is the
    user's own notation and is kept. `numbers`, {name in lower case: speaker number}, is filled in for `timed`."""
    if '<d>' in text:
        return text
    numbers = {} if numbers is None else numbers
    for name in names:
        typed = re.search(_name(name) + r'\s*\(S(\d+)\)', text, re.I) if name.strip() else None
        if typed:
            numbers[name.lower()] = int(typed.group(1))
    out, at = [], 0
    for quote in QUOTE.finditer(text):
        before = text[at:quote.start()]
        start = max((m.end() for m in SENTENCE_END.finditer(before)), default=0)
        said = before[start:]
        end = _speaker(said, names)
        if end is None:
            out.append(text[at:quote.end()])
            at = quote.end()
            continue
        who = next(name for name in sorted(names, key=len, reverse=True) if name.strip() and said[:end].lower().endswith(name.strip().lower()))
        number = numbers.setdefault(who.lower(), max(numbers.values(), default=0) + 1)
        tail = said[end:]
        if not re.match(r'\s*\(S\d+\)', tail):
            tail = ' (S%d)%s' % (number, tail if tail[:1].isspace() else ' ' + tail)
        words = sentence(next(part for part in quote.groups() if part))
        out.append(before[:start] + said[:end] + tail.rstrip(' ,:，：') + ': <d>[%s] %s</d>' % (language(words), words))
        at = quote.end()
        if text[at:at + 1] in '.。':      # the sentence's own full stop, now inside the line
            at += len(text[at:at + 1])
    return ''.join(out + [text[at:]])


def timed(text, seconds, speakers=None):
    """`0:02 ...` lines as H3's `At 00:02.000, ...`; ValueError names the first line that cannot be used. Spoken lines
    already in H3 form are kept whole; `speakers` gives the numbers they use, {name: number}."""
    lines = []

    def keep(hit):
        lines.append(hit.group())
        return '\x02%d\x03' % (len(lines) - 1)
    made = convert(re.sub(r':\s*<d>.*?</d>', keep, text, flags=re.S), seconds, speakers)
    if made['errors']:
        error = made['errors'][0]
        raise ValueError(TIME_ERRORS[error['code']] % error['line'])
    return re.sub(r'\x02(\d+)\x03\.?', lambda hit: lines[int(hit.group(1))], made['text'])


def in_order(text):
    """(S1), (S2) ... renumbered by who is heard first."""
    order = {}
    outside(SPOKEN, text, lambda part: [order.setdefault(n, len(order) + 1) for n in re.findall(r'\(S(\d+)\)', part)] and '' or '')
    return outside(SPOKEN, text, lambda part: re.sub(r'\(S(\d+)\)', lambda m: '(S%d)' % order[m.group(1)], part))


def scene(text, names, seconds, beats=''):
    """The user's words for a shot, ready for the sections: speech, then timed lines, then the interaction's `beats`
    (timed lines too) at the end of the scene, before any sound sections the user wrote."""
    sound = SOUND.search(text)
    body, rest = (text[:sound.start()].rstrip(), '\n\n' + text[sound.start():].strip()) if sound else (text.rstrip(), '')
    if OWN_LAYOUT.search(text):         # the user's own sections: only the beats are added
        if not beats:
            return text
        return body + '\n' + tag_names(timed(beats, seconds).replace('[Shot 1] ', '', 1), names) + rest
    typed = re.search(r'\(S\d+\)', body)
    numbers = {}
    body = speech(body, names, numbers)
    if WRITTEN.search(body):
        body = body + ('\n' + timed(beats, seconds).replace('[Shot 1] ', '', 1) if beats else '')
    else:
        speakers = {word: numbers[name.lower()] for name in names if name.lower() in numbers for word in (name, name.lower())}
        body = timed(body + ('\n' + beats if beats else ''), seconds, speakers)
    return (body if typed else in_order(body)) + rest
