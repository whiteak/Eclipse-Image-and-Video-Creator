"""A trial: the local prompt model rewrites each shot's action in a pasted film script, before the film is made.

Only the action line changes. Who is in the shot, their clothes, the framing, the camera and every spoken line stay as
the script and the cast cards give them (those words were tuned on real films), and the model is told the whole shot so
its rewrite fits. A rewrite that breaks a rule is dropped and the shot keeps its own words. Off until the switch
"film_enhance" (Settings, Films & checks) is on: the PC test of 9 Dec 2026 decides whether it stays.
"""
from copy import deepcopy
import os
import re
import time

ENV = 'FREEVIDEO_FILM_ENHANCE'
MOST_SHOTS, PER_ASK, MOST_WORDS, MOST_LETTERS = 60, 8, 110, 900
SYSTEM = """You polish one shot of a film script for a text-to-video model. You are given the shot and its action
as written. Rewrite only the action, as two to four plain sentences in the present tense that say what is seen, in
the order it happens: how each body moves beat by beat, what the hands do, where the eyes go, and one detail of the
light or the place that the shot already implies.
Keep every person, place, thing and event of the action as written, and keep each name exactly as given.
Add no new people, things, writing on screen, camera moves, cuts or music.
Do not describe faces, hair, bodies or clothes: those come from elsewhere.
Do not write any spoken words and use no quotation marks; when someone speaks, say only that they speak.
Use at most 90 words. Return only the rewritten action, with no heading and no comment."""
_QUOTES = '"“”「」『』<>'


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


def accept(play, shot, text):
    """The rewrite as it goes into the script, or None when it breaks a rule (the shot then keeps its own words)."""
    if not isinstance(text, str):
        return None
    text = ' '.join(text.split())
    text = re.sub(r'^(?:rewritten action|action)\s*:\s*', '', text, flags=re.I)
    if not text or len(text) > MOST_LETTERS or len(text.split()) > MOST_WORDS or len(text.split()) < 6:
        return None
    if any(mark in text for mark in _QUOTES):
        return None                      # spoken words and media labels are the script's, never the model's
    names, own = _names(play), shot['action']
    here = {key for key in shot.get('cast') or [] if isinstance(key, str)}
    for key, name in names.items():
        said = re.search(r'\b%s\b' % re.escape(name), text, re.I) is not None
        was = re.search(r'\b%s\b' % re.escape(name), own, re.I) is not None or '@' + key in own
        if was and not said and '@' + key not in text:
            return None                  # someone the action named was lost
        if said and not was and key not in here:
            return None                  # someone from another shot was brought in
    return text


def rewrite(play, ask, *, now=time.monotonic):
    """The script with each wanted action rewritten. ask(questions) -> answers ([{text} | {error}], in order).

    Returns dict(screenplay, changed=[{id, before, after}], kept=[ids left as written])."""
    if not isinstance(play, dict) or not isinstance(play.get('shots'), list) or not play['shots']:
        raise ValueError('The script has no shots')
    if len(play['shots']) > MOST_SHOTS:
        raise ValueError('The script has more than %d shots' % MOST_SHOTS)
    out = deepcopy(play)
    todo = [index for index, shot in enumerate(out['shots']) if wanted(shot)]
    changed, kept = [], []
    for start in range(0, len(todo), PER_ASK):
        batch = todo[start:start + PER_ASK]
        answers = ask([dict(text=question(play, index)) for index in batch])
        for index, answer in zip(batch, answers if isinstance(answers, list) else []):
            shot = out['shots'][index]
            text = accept(play, play['shots'][index], (answer or {}).get('text') if isinstance(answer, dict) and 'error' not in answer else None)
            name = str(shot.get('id') or index + 1)
            if text and text != shot['action'].strip():
                changed.append(dict(id=name, before=shot['action'], after=text))
                shot['action'] = text
            else:
                kept.append(name)
    return dict(screenplay=out, changed=changed, kept=kept)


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
