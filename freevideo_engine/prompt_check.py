"""Prompt checker (fork addition, plan 6.5): the things in a video prompt that the model is known to get wrong, each
with what to write instead. It only advises; nothing is changed or refused.

- negatives: the model draws what is named, so "no watch" or "without a hat" tends to add one;
- digits in speech: spoken digits are garbled (they are written out before rendering, spoken_numbers);
- risky physics: small hand actions and contact between people that often come out wrong;
- framing conflicts: two shot sizes, a still camera that also moves, a close-up that also walks across the room.
"""
import re

QUOTED = re.compile(r'["\u201c\u300c][^"\u201d\u300d]{1,400}["\u201d\u300d]')
NEGATIVE = re.compile(r"\b(?:no|without|never|not|don't|doesn't|isn't|aren't|nor)\s+(?:a\s+|an\s+|any\s+|the\s+)?([a-z][a-z-]+)", re.I)
# Words after "not" that describe a manner or a time, not a thing that could be drawn.
HARMLESS = frozenset('only just yet once too very so quite always much more less longer one rushed hurried '
                     # camera and editing directions name no thing to draw
                     'zoom zooms orbit orbits pan pans cut cuts camera shake shaking music speech dialogue words sound '
                     'goes go move moves turn turns look looks stop stops change changes leave leaves'.split())
PHYSICS = [
    (r'\bpour(?:s|ing)?\b', 'Pouring a drink'), (r'\bjuggl', 'Juggling'), (r'\bshak(?:e|es|ing) hands\b|\bhandshake\b', 'A handshake'),
    (r'\bhug(?:s|ging)?\b|\bembrac', 'A hug'), (r'\bkiss(?:es|ing)?\b', 'A kiss'), (r'\btyp(?:e|es|ing)\b', 'Typing'),
    (r'\bwrit(?:e|es|ing)\b', 'Writing by hand'), (r'\b(?:into|in) (?:his|her|their) pocket\b', 'Something going into a pocket'),
    (r'\bti(?:e|es|ing) (?:his|her|a|the) ', 'Tying something'), (r'\bthrow|\bcatch(?:es|ing)?\b', 'Throwing or catching'),
    (r'\bpass(?:es|ing)? (?:him|her|them) (?:a|the)\b|\bhands? (?:him|her|them) (?:a|the)\b', 'Handing something over'),
    (r'\bflip(?:s|ping)?\b|\bcartwheel|\bsomersault', 'A flip'), (r'\bfingers?\b', 'Fingers in focus'),
    (r'\bopen(?:s|ing)?\s+(?:the|a|his|her|their)\s+(?:\w+\s+){0,2}(?:door|gate)\b', 'Opening a door'),
    (r'\b(?:sits?|sitting) down\b|\bgets? (?:into|in) (?:the|a) car\b', 'Sitting down or getting into a car'),
    (r'\bstairs?\b.*\b(?:run|runs|running)\b|\b(?:run|runs|running)\b.*\bstairs?\b', 'Running on stairs'),
]
SIZES = [('close-up', r'\b(?:extreme )?close[- ]?up\b'), ('medium shot', r'\bmedium (?:shot|close)\b'),
         ('wide shot', r'\b(?:wide|long|establishing) shot\b'), ('full body', r'\bfull[- ]body\b')]
STILL = re.compile(r'\b(?:static|locked[- ]off|still|fixed) camera\b|\bcamera (?:stays|remains|is) (?:still|static|fixed)\b', re.I)
MOVES = re.compile(r'\b(?:push(?:es)? in|pull(?:s)? (?:back|out)|dolly|tracks?|pans?|tilts?|crane|orbits?|zooms?)\b', re.I)
TRAVEL = re.compile(r'\b(?:walks?|runs?) (?:across|through|down|along|the length of)\b', re.I)


def unquoted(text):
    """The prompt with spoken and written lines blanked (their words are speech, not description)."""
    return QUOTED.sub(lambda m: ' ' * len(m.group()), text)


def check(text):
    """[{kind, text, hint}] for one prompt; empty when nothing is found."""
    if not isinstance(text, str) or not text.strip():
        return []
    flags, plain = [], unquoted(text)
    seen = set()
    for match in NEGATIVE.finditer(plain):
        word = match.group(1).lower()
        if word in HARMLESS or word.endswith('ing') or match.group().lower() in seen:   # -ing: an action, not a thing
            continue
        seen.add(match.group().lower())
        flags.append(dict(kind='negative', text='"%s"' % match.group().strip(),
                          hint='The model tends to draw what is named. Say what is there instead (for example "bare wrists" '
                               'rather than "no watch").'))
    from .spoken_numbers import spell_spoken
    for before, after in spell_spoken(text)[1]:
        flags.append(dict(kind='digits', text='"%s"' % before[:80],
                          hint='Spoken digits come out garbled; this line is spoken as "%s". Write it that way to be sure.' % after[:80]))
    for pattern, name in PHYSICS:
        if re.search(pattern, plain, re.I):
            flags.append(dict(kind='physics', text=name,
                              hint='Hands and contact between people often come out wrong. Keep it to one simple, slow action, '
                                   'or keep the hands out of frame.'))
    sizes = [name for name, pattern in SIZES if re.search(pattern, plain, re.I)]
    if len(sizes) > 1:
        flags.append(dict(kind='framing', text=' and '.join(sizes),
                          hint='One shot has one size. Pick one, or split it into two shots.'))
    if STILL.search(plain) and MOVES.search(plain):
        flags.append(dict(kind='framing', text='"%s" and "%s"' % (STILL.search(plain).group(), MOVES.search(plain).group()),
                          hint='The camera is said to be still and also to move. Keep one.'))
    if 'close-up' in sizes and TRAVEL.search(plain):
        flags.append(dict(kind='framing', text='close-up and "%s"' % TRAVEL.search(plain).group(),
                          hint='A close-up cannot follow someone across a room. Use a wider shot, or keep them in place.'))
    return flags


def register():
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_prompt_check', False):
        return
    server._freevideo_prompt_check = True

    @server.routes.post('/freevideo/prompt-check')
    async def prompt_check(request):
        try:
            body = await request.json()
        except ValueError:
            return web.json_response(dict(error='Send {"text": ...}'), status=400)
        text = body.get('text') if isinstance(body, dict) else None
        if not isinstance(text, str) or len(text) > 12000:
            return web.json_response(dict(error='Send {"text": ...} up to 12000 characters'), status=400)
        return web.json_response(dict(flags=check(text)), headers={'Cache-Control': 'no-store'})
