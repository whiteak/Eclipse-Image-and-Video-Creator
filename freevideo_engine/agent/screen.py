"""Where people stand in the picture, from a script's words: shared by the storyboard, the Ensemble shot and the
prompt writer (drama), so all three read "Scarlett stands left" the same way (11 Dec 2026)."""
import re

HEARD = re.compile(r'<d>.*?(?:</d>|$)|"[^"\n]*"|\u201c[^\u201d\n]*\u201d', re.S)
# "raises her right hand" says nothing about where she stands.
SIDE = re.compile(r'\b(left|right)\b(?!\s+(?:hand|arm|leg|foot|shoulder|eye|cheek|elbow|knee|wrist|palm|thumb|away|now)s?\b)', re.I)


def side_of(action, name, others=()):
    """'left' or 'right' when the words soon after a mention of the name place that person on a side of the picture, else
    None. The words run to the next of `others` (the other people in the shot) or the end of the sentence, at most 80
    characters: "Anna and Ben talk, Anna on the left and Ben on the right" put both on the left when only the first
    mention was read (1 Jan 2027). Spoken words and quoted lettering do not count."""
    if not (name or '').strip():
        return None
    words = HEARD.sub(lambda m: ' ' * len(m.group()), action or '')
    stops = [re.escape(o.strip()) for o in others if o and o.strip() and o.strip().lower() != name.strip().lower()]
    end = re.compile('|'.join([r'[.!?\n]'] + [r'(?<!\w)%s(?!\w)' % o for o in stops]), re.I)
    for mention in re.finditer(r'(?<!\w)%s(?!\w)' % re.escape(name.strip()), words, re.I):
        near = words[mention.end():mention.end() + 80]
        stop = end.search(near)
        side = SIDE.search(near[:stop.start()] if stop else near)
        if side:
            return side.group(1).lower()
    return None
