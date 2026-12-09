"""A trial: the local prompt model rewrites each shot's action in a pasted film script, before the film is made.

Only the action line changes. Who is in the shot, their clothes, the framing, the camera and every spoken line stay as
the script and the cast cards give them (those words were tuned on real films), and the model is told the whole shot so
its rewrite fits. A rewrite that breaks a rule is dropped and the shot keeps its own words. Off until the switch
"film_enhance" (Settings, Films & checks) is on: the PC test of 9 Dec 2026 decides whether it stays.

The rules catch lost or added names, spoken words, sides, colours, numbers and camera moves. They cannot tell that
"the brass key" became "a pistol" or "the lobby" became "a car park", so every rewrite is a suggestion: Paste a film
shows it beside the words it replaces, with the words it left out, and only the ones ticked go into the script.
Every shot gets one report row, by its place in the script, so an answer can never land on the wrong shot.
"""
from copy import deepcopy
import os
import re
import time

ENV = 'FREEVIDEO_FILM_ENHANCE'
MOST_SHOTS, PER_ASK, MOST_WORDS, MOST_LETTERS = 60, 8, 110, 900
SYSTEM = """You polish one shot of a film script for a text-to-video model. You are given the shot and its action
as written. Rewrite only the action, as two to four plain sentences in the present tense that say what is seen, in
the order it happens: how each body moves beat by beat, what the hands do and where the eyes go.
Keep every person, place, thing and event of the action as written, and keep each name exactly as given. Keep every
object, colour, number and side (left or right) exactly as written: never swap one for another.
Add no new people, things, places, colours, writing on screen, camera moves, cuts or music.
Do not describe faces, hair, bodies or clothes: those come from elsewhere.
Do not write any spoken words and use no quotation marks; when someone speaks, say only that they speak.
Use at most 90 words. Return only the rewritten action, with no heading and no comment."""
_QUOTES = '"“”「」『』<>'
# Words whose loss or swap changes a story fact that a rewrite of the movement has no business touching.
_SIDES = {'left', 'right'}
_COLOURS = {'red', 'blue', 'green', 'yellow', 'orange', 'purple', 'pink', 'black', 'white', 'grey', 'gray', 'brown',
            'gold', 'golden', 'silver', 'crimson', 'scarlet', 'navy', 'beige', 'violet', 'teal', 'maroon', 'ivory'}
_NUMBERS = {'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'twelve', 'dozen', 'both', 'single'}
_CAMERA = re.compile(r"\b(?:pan(?:s|ned|ning)?|tilt(?:s|ed|ing)?|zoom(?:s|ed|ing)?|dolly|dollies|crane|whip|tracking|"
                     r"handheld|close-?up|push(?:es)? in|pull(?:s)? (?:back|out)|orbit(?:s|ing)?|cuts? to|camera (?:moves|follows|swings|sweeps|rises|drops))\b", re.I)
_FILLER = set('''the a an and or but of to in on at by for with from into onto over under as is are was be been his her
their its this that these those then than there here he she they him them who whom which what while when where one
just very slowly quickly still now each other some any all up down out off away back through across toward towards
'''.split())


def enabled(environ=None):
    return ((os.environ if environ is None else environ).get(ENV) or '').strip().lower() in ('1', 'on', 'yes', 'true')


def _names(play):
    people = play.get('characters') if isinstance(play.get('characters'), dict) else {}
    return {key: str((row or {}).get('name') or key) for key, row in people.items() if isinstance(row, dict) or row is None}


def wanted(shot):
    """Shots whose action can be rewritten: written as an action, not as a whole prompt, an idea or a list of cuts."""
    return (isinstance(shot, dict) and isinstance(shot.get('action'), str) and shot['action'].strip()
            and not shot.get('prompt') and not shot.get('cuts') and not shot.get('screen'))


def question(play, index):
    shots, shot = play['shots'], play['shots'][index]
    names = _names(play)
    rows = ['Shot %d of %d.' % (index + 1, len(shots))]
    if isinstance(play.get('style'), str) and play['style'].strip():
        rows.append('Look of the film: %s' % play['style'].strip()[:400])
    seconds = shot.get('seconds', play.get('seconds'))
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
        rows.append('Length: %g seconds.' % seconds)
    for key, label in (('framing', 'Framing'), ('camera', 'Camera'), ('sound', 'Sound')):
        if isinstance(shot.get(key), str) and shot[key].strip():
            rows.append('%s: %s' % (label, shot[key].strip()[:400]))
    cast = [names.get(key, key) for key in shot.get('cast') or [] if isinstance(key, str)]
    if cast:
        rows.append('People in the shot: %s.' % ', '.join(cast))
    lines = [line for line in shot.get('lines') or [] if isinstance(line, dict) and isinstance(line.get('line'), str)]
    if lines:
        rows.append('Spoken in this shot (already written elsewhere, do not repeat the words): '
                    + ' '.join('%s speaks %d words.' % (names.get(line.get('who'), 'Someone'), len(line['line'].split())) for line in lines))
    before = shots[index - 1] if index else None
    if isinstance(before, dict) and isinstance(before.get('action'), str) and before['action'].strip():
        rows.append('The shot before: %s' % before['action'].strip()[:500])
    rows.append('Action as written: %s' % shot['action'].strip()[:2000])
    rows.append('Rewrite the action.')
    return '\n'.join(rows)


def _words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


def _stem(word):
    for end in ('ing', 'ed', 'es', 's', 'ly'):
        if word.endswith(end) and len(word) - len(end) >= 3:
            word = word[:-len(end)]
            break
    return word[:5]


def lost_words(own, text, names=()):
    """Words of the action as written that the rewrite no longer has (shown beside it, to read before ticking)."""
    have = {_stem(word) for word in _words(text)}
    skip = {word.lower() for name in names for word in _words(name)} | _FILLER
    seen, lost = set(), []
    for word in _words(own):
        if len(word) < 3 or word in skip or word in seen or word.isdigit() and word in text:
            continue
        seen.add(word)
        if _stem(word) not in have:
            lost.append(word)
    return lost


def judge(play, shot, text):
    """(rewrite as it goes into the script, None) or (None, why it was dropped: the shot then keeps its own words)."""
    if not isinstance(text, str):
        return None, 'no answer'
    text = ' '.join(text.split())
    text = re.sub(r'^(?:rewritten action|action)\s*:\s*', '', text, flags=re.I)
    if not text or len(text) > MOST_LETTERS or len(text.split()) > MOST_WORDS or len(text.split()) < 6:
        return None, 'too short or too long'
    if any(mark in text for mark in _QUOTES):
        return None, 'it wrote spoken words or a label'     # spoken words and media labels are the script's, never the model's
    names, own = _names(play), shot['action']
    here = {key for key in shot.get('cast') or [] if isinstance(key, str)}
    for key, name in names.items():
        said = re.search(r'\b%s\b' % re.escape(name), text, re.I) is not None
        was = re.search(r'\b%s\b' % re.escape(name), own, re.I) is not None or '@' + key in own
        if was and not said and '@' + key not in text:
            return None, 'it lost %s' % name                 # someone the action named was lost
        if said and not was and key not in here:
            return None, 'it brought in %s' % name           # someone from another shot was brought in
    before, after = set(_words(own)), set(_words(text))
    for group, label in ((_SIDES, 'side'), (_COLOURS, 'colour'), (_NUMBERS, 'number')):
        if before & group != after & group:
            return None, 'it changed a %s (%s)' % (label, ', '.join(sorted((before ^ after) & group)))
    if {word for word in after if word.isdigit()} != {word for word in before if word.isdigit()}:
        return None, 'it changed a number'
    moves = {match.lower() for match in _CAMERA.findall(text)} - {match.lower() for match in _CAMERA.findall(own)}
    if moves:
        return None, 'it added a camera move (%s)' % ', '.join(sorted(moves))   # the camera is the script's camera line
    return text, None


def accept(play, shot, text):
    """The rewrite as it goes into the script, or None when it breaks a rule (the shot then keeps its own words)."""
    return judge(play, shot, text)[0]


def rewrite(play, ask, *, now=time.monotonic):
    """The script with each wanted action rewritten. ask(questions) -> answers ([{text} | {error}], one per question, in order).

    Returns dict(screenplay, changed=[{id, index, before, after, lost}], kept=[ids left as written], reports=[one row per
    shot, in script order: {index, id, status, reason?, before?, after?, lost?}]). status is one of: skipped (no action line
    to rewrite), changed, same, dropped (broke a rule), failed (the model gave no usable answer for it). The index, never
    the id the script gives (two shots may share one), says which shot a row is. An answer list of the wrong length is
    used for nothing: every shot it was for is failed, so no answer can shift onto a neighbouring shot."""
    if not isinstance(play, dict) or not isinstance(play.get('shots'), list) or not play['shots']:
        raise ValueError('The script has no shots')
    if len(play['shots']) > MOST_SHOTS:
        raise ValueError('The script has more than %d shots' % MOST_SHOTS)
    out = deepcopy(play)
    names = list(_names(play).values())
    reports = [dict(index=index, id=str(shot.get('id') or index + 1) if isinstance(shot, dict) else str(index + 1),
                    status='skipped', reason='no action line to rewrite (written as a whole prompt, cuts or a screen)')
               for index, shot in enumerate(play['shots'])]
    todo = [index for index, shot in enumerate(out['shots']) if wanted(shot)]
    changed, kept = [], []
    for start in range(0, len(todo), PER_ASK):
        batch = todo[start:start + PER_ASK]
        answers = ask([dict(text=question(play, index)) for index in batch])
        whole = isinstance(answers, list) and len(answers) == len(batch)
        for place, index in enumerate(batch):
            shot, row = out['shots'][index], reports[index]
            answer = answers[place] if whole else None
            row.pop('reason')
            if not whole:
                row.update(status='failed', reason='the prompt model gave the wrong number of answers')
            elif not isinstance(answer, dict) or 'error' in answer or not isinstance(answer.get('text'), str):
                error = answer.get('error') if isinstance(answer, dict) else None
                row.update(status='failed', reason='the prompt model could not answer' + (' (%s)' % error if isinstance(error, str) else ''))
            else:
                text, why = judge(play, play['shots'][index], answer['text'])
                if text is None:
                    row.update(status='dropped', reason=why)
                elif text == ' '.join(shot['action'].split()):
                    row.update(status='same')
                else:
                    lost = lost_words(shot['action'], text, names)
                    row.update(status='changed', before=shot['action'], after=text, lost=lost)
                    changed.append(dict(id=row['id'], index=index, before=shot['action'], after=text, lost=lost))
                    shot['action'] = text
                    continue
            kept.append(row['id'])
    return dict(screenplay=out, changed=changed, kept=kept, reports=reports)


def service_ask(service, *, wait=900., sleep=time.sleep, clock=time.monotonic):
    """ask() over the prompt model's own service (one job at a time; it takes its turn on the graphics card itself)."""
    def ask(questions):
        until = clock() + wait
        while True:
            try:
                key = service.start('ask', dict(questions=questions, format='text', max_tokens=260, system=SYSTEM))['job']
                break
            except ValueError as error:
                if str(error) != 'busy' or clock() > until:
                    raise
                sleep(2.)
        while True:
            row = service.status(key)
            if row.get('phase') == 'complete':
                return row.get('answers') or []
            if row.get('phase') in ('failed', 'cancelled'):
                raise ValueError(str(row.get('error') or 'rewrite_failed'))
            if clock() > until:
                try:
                    service.cancel(key)
                except ValueError:
                    pass
                raise ValueError('timeout')
            sleep(1.)
    return ask


REASONS = {
    'model_missing': 'The prompt model is not installed. Press Enhance once on the Create page to download it.',
    'busy': 'The prompt model is busy. Try again in a minute.',
    'timeout': 'The prompt model took too long. Try again when nothing else is rendering.',
}


def register():
    import asyncio
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_film_enhance', False):
        return
    server._eclipse_film_enhance = True
    headers = {'Cache-Control': 'no-store'}

    @server.routes.post('/freevideo/film/enhance')
    async def enhance(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        if not enabled():
            return web.json_response(dict(error='Switch this trial on in Settings, Films & checks, first.'), status=409, headers=headers)
        service = getattr(server, '_freevideo_prompt_vlm', None)
        if service is None:
            return web.json_response(dict(error='The prompt model is not available on this computer.'), status=409, headers=headers)
        try:
            body = await request.json()
            play = body.get('screenplay') if isinstance(body, dict) else None
            return web.json_response(await asyncio.to_thread(rewrite, play, service_ask(service)), headers=headers)
        except (ValueError, TypeError) as error:
            reason = str(error)
            return web.json_response(dict(error=REASONS.get(reason, reason or 'Could not rewrite the script.')), status=400, headers=headers)
