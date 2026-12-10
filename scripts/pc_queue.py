"""Runs a list of PC tests back to back against a running Eclipse, and writes what happened.

    python scripts/pc_queue.py tests/pc-queue/tonight.json --out C:\\Projects\\eclipse-tests\\queue

The list is JSON: {"steps": [{"id": "...", "name": "...", "type": ..., ...}]}. Step types:
  command  {"run": [..] or "text", "cwd": optional, "minutes": 30}     a program; passes when it exits 0
  http     {"method": "GET", "path": "/freevideo/...", "body": {...}}   one call; passes on a 2xx answer
  film     {"script": "file.json", "minutes": 240}                      Paste a film without the page: starts it, waits
  sound_setup {"minutes": 90}                                          Sound Studio's one-time set-up (skipped when done)
  sound    {"text": "a door slams", "seconds": 5, "minutes": 30}        one Sound Studio effect
  prompt   {"text": "optional scene", "minutes": 180}                  downloads the Enhance model if missing, then tries it
  note     {"say": "..."}                                               something for a person to look at or listen to
In any text, {name} is filled in: {out} (the results folder), {python}, {here} (the list's folder), {repo}, and any
--set name=value. A step that fails does not stop the ones after it. Results go in <out>/results.json after every step, so running the
same command again carries on from the first step not yet done (add --again to start over). <out>/results.md is the
same in words. To stop between steps, make an empty file <out>/STOP. Nothing here starts or stops Eclipse.
"""
import argparse
import http.cookiejar
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

LIBRARY = {'X-FreeVideo-Library': '1'}


class Eclipse:
    """The calls the pages make, from a script: the page session (cookie + its key) for film calls, the plain header else."""

    def __init__(self, base='http://127.0.0.1:8188', opener=None):
        self.base = base.rstrip('/')
        self.opener = opener or urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.key = None

    def call(self, method, path, body=None, headers=None, timeout=120):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={'Content-Type': 'application/json', **LIBRARY, **(headers or {})})
        try:
            with self.opener.open(request, timeout=timeout) as response:
                status, text = response.status, response.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as error:
            status, text = error.code, error.read().decode('utf-8', 'replace')
        try:
            value = json.loads(text) if text else None
        except ValueError:
            value = text[:2000]
        return status, value

    def agent(self, method, path, body=None):
        for attempt in range(2):
            if self.key is None:
                status, value = self.call('GET', '/freevideo/agent/session')
                if status != 200 or not isinstance(value, dict) or not value.get('csrf'):
                    raise RuntimeError('Eclipse gave no page session (%s)' % status)
                self.key = value['csrf']
            status, value = self.call(method, path, body, {'X-FreeVideo-CSRF': self.key})
            if status not in (401, 403) or attempt:
                return status, value
            self.key = None           # a restarted Eclipse forgets page sessions: ask once more


class Missing(KeyError):
    pass


def filled(value, names):
    """{name} in any text of a step becomes its value (--set name=value; {out} and {python} are always there)."""
    if isinstance(value, str):
        class Names(dict):
            def __missing__(self, key):
                raise Missing(key)
        try:
            return value.format_map(Names(names))
        except Missing as error:
            raise ValueError('This step needs --set %s=...' % error.args[0]) from None
        except (IndexError, ValueError):
            return value                  # a brace that is not a name (JSON in a command) is left as written
    if isinstance(value, list):
        return [filled(item, names) for item in value]
    if isinstance(value, dict):
        return {key: filled(item, names) for key, item in value.items()}
    return value


def run_command(step, eclipse, folder, clock, sleep):
    run = step['run']
    log = folder / (step['id'] + '.log')
    with open(log, 'w', encoding='utf-8', errors='replace') as out:
        try:
            done = subprocess.run(run, shell=isinstance(run, str), cwd=step.get('cwd'), stdout=out, stderr=subprocess.STDOUT,
                                  timeout=float(step.get('minutes', 30)) * 60)
        except subprocess.TimeoutExpired:
            return False, 'Still running after %g minutes; stopped. Output: %s' % (step.get('minutes', 30), log.name)
        except OSError as error:
            return False, 'Could not start: %s' % error
    tail = ' '.join(log.read_text(encoding='utf-8', errors='replace').split('\n')[-6:]).strip()[-400:]
    return done.returncode == 0, ('Exit %d. ' % done.returncode if done.returncode else '') + tail + ' (full output: %s)' % log.name


def run_http(step, eclipse, folder, clock, sleep):
    body = step.get('body')
    if step.get('body_file'):             # a JSON file as the body, under one key when "wrap" names it
        body = json.loads(Path(step['body_file']).read_text(encoding='utf-8'))
        body = {step['wrap']: body.get(step['wrap'], body) if isinstance(body, dict) else body} if step.get('wrap') else body
    if step.get('page_session'):
        status, value = eclipse.agent(step.get('method', 'GET'), step['path'], body)
    else:
        status, value = eclipse.call(step.get('method', 'GET'), step['path'], body, timeout=float(step.get('minutes', 2)) * 60)
    (folder / (step['id'] + '.json')).write_text(json.dumps(value, indent=1), encoding='utf-8')
    return 200 <= status < 300, 'Answer %d: %s' % (status, json.dumps(value)[:300])


def link_cards(eclipse, play):
    """A character's "card" by name becomes that cast card's id, as Paste a film does; an unknown name is left out."""
    people = [row for row in (play.get('characters') or {}).values() if isinstance(row, dict) and isinstance(row.get('card'), str)]
    if not people:
        return play
    status, value = eclipse.agent('GET', '/freevideo/agent/cast?kind=character&limit=200')
    cards = {str(card.get('name', '')).strip().lower(): card.get('id') for card in (value or {}).get('cards') or []} if status == 200 else {}
    for person in people:
        if len(person['card']) == 13 and person['card'][0] == 'c' and all(c in '0123456789abcdef' for c in person['card'][1:]):
            continue
        found = cards.get(person['card'].strip().lower())
        if found:
            person['card'] = found
        else:
            del person['card']
    return play


def run_film(step, eclipse, folder, clock, sleep):
    (folder / (step['id'] + '.json')).unlink(missing_ok=True)   # a film that does not start must not leave an old run's view to compare
    play = json.loads(Path(step['script']).read_text(encoding='utf-8'))
    request = {'screenplay': play['screenplay']} if isinstance(play.get('screenplay'), dict) else {'screenplay': play}
    if step.get('title'):
        request['screenplay']['title'] = step['title']
    request['screenplay'] = play = link_cards(eclipse, request['screenplay'])
    # Check, as the page does before it starts a film: the planned script (shot lengths fitted to their words) is the one filmed.
    status, planned = eclipse.agent('POST', '/freevideo/agent/drama/plan', {'screenplay': play, 'director': 'builtin'})
    if status >= 300:
        return False, 'Check refused the script (%s): %s' % (status, json.dumps(planned)[:800])
    if isinstance(planned, dict) and isinstance((planned.get('request') or {}).get('screenplay'), dict):
        request['screenplay'] = planned['request']['screenplay']
    request.setdefault('director', 'builtin')
    status, value = eclipse.agent('POST', '/freevideo/agent/drama/start', request)
    if status >= 300 or not isinstance(value, dict) or not value.get('id'):
        return False, 'The film did not start (%s): %s' % (status, json.dumps(value)[:600])
    identity, until, view = value['id'], clock() + float(step.get('minutes', 240)) * 60, {}
    while clock() < until:
        sleep(float(step.get('poll', 15)))
        status, latest = eclipse.agent('GET', '/freevideo/agent/v1/drama/' + identity)
        if status != 200 or not isinstance(latest, dict):
            continue                      # a busy moment: the next read tells
        view = latest
        output = (view.get('outputs') or [None])[-1]
        if view.get('status') == 'finished' and output and not output.get('finishing') and not output.get('mastering'):
            break
        if view.get('status') in ('failed', 'cancelled') or view.get('error_en') or view.get('stalled'):
            break
    (folder / (step['id'] + '.json')).write_text(json.dumps(view, indent=1), encoding='utf-8')
    output = (view.get('outputs') or [None])[-1] or {}
    if view.get('status') == 'finished' and output:
        report = (output.get('report') or {}).get('summary') or ''
        return True, 'Film %s finished: %s %s %s' % (identity, output.get('library_id') or '', output.get('master') or '', report)
    reason = view.get('error_en') or (view.get('stalled') or {}).get('message') or view.get('status') or 'no answer'
    return False, 'Film %s did not finish: %s' % (identity, reason)


def run_sound_setup(step, eclipse, folder, clock, sleep):
    status, value = eclipse.call('GET', '/freevideo/sound-studio/effects')
    if status == 200 and ((value or {}).get('setup') or {}).get('ready'):
        return True, 'Sound effects were already set up.'
    status, value = eclipse.call('POST', '/freevideo/sound-studio/setup', {})
    if status >= 300:
        return False, 'Set-up did not start (%s): %s' % (status, json.dumps(value)[:400])
    until = clock() + float(step.get('minutes', 90)) * 60
    while clock() < until:
        sleep(float(step.get('poll', 15)))
        status, value = eclipse.call('GET', '/freevideo/sound-studio/effects')
        setup = (value or {}).get('setup') or {} if isinstance(value, dict) else {}
        if setup.get('ready'):
            return True, 'Sound effects are set up.'
        if setup.get('error'):
            return False, 'Set-up stopped: %s' % setup['error']
    return False, 'Set-up was still running after %g minutes' % step.get('minutes', 90)


def run_sound(step, eclipse, folder, clock, sleep):
    body = {'text': step['text'], 'seconds': step.get('seconds', 5), **({'seed': step['seed']} if 'seed' in step else {})}
    status, value = eclipse.call('POST', '/freevideo/sound-studio/effects', body)
    job = ((value or {}).get('job') or {}).get('id') if isinstance(value, dict) else None
    if status >= 300 or not job:
        return False, 'The sound did not start (%s): %s' % (status, json.dumps(value)[:400])
    until = clock() + float(step.get('minutes', 30)) * 60
    while clock() < until:
        sleep(float(step.get('poll', 5)))
        status, value = eclipse.call('GET', '/freevideo/sound-studio/effects?id=' + job)
        row = (value or {}).get('job') or {} if isinstance(value, dict) else {}
        if row.get('state') in ('done', 'failed', 'cancelled'):
            return row['state'] == 'done', 'Sound "%s": %s %s' % (step['text'], row['state'], json.dumps(row.get('result') or row.get('reason') or ''))
    return False, 'Sound "%s" was still being made after %g minutes' % (step['text'], step.get('minutes', 30))


def _prompt(eclipse, action, body, token):
    return eclipse.call('POST', '/freevideo/prompt-vlm/' + action, body, {'X-FreeVideo-Prompt': token})


def _prompt_wait(step, eclipse, token, job, clock, sleep, minutes):
    until = clock() + float(step.get('minutes', minutes)) * 60
    while clock() < until:
        sleep(float(step.get('poll', 5)))
        status, row = _prompt(eclipse, 'status', {'job': job}, token)
        if status == 200 and isinstance(row, dict) and row.get('phase') in ('complete', 'failed', 'cancelled'):
            return row
    return {'phase': 'failed', 'error': 'still running after %g minutes' % step.get('minutes', minutes)}


def run_prompt(step, eclipse, folder, clock, sleep):
    """The model behind Enhance: downloads it when it is missing (the model Settings names), then rewrites "text"
    once when the step has one, and keeps the answer in <id>.txt."""
    status, info = eclipse.call('GET', '/freevideo/prompt-vlm')
    if status != 200 or not isinstance(info, dict) or not info.get('token'):
        return False, 'The prompt model did not answer (%s): %s' % (status, json.dumps(info)[:300])
    token, said = info['token'], 'Prompt model %s.' % info.get('model', '')
    if not info.get('ready'):
        status, value = _prompt(eclipse, 'install', {'accept_download': True}, token)
        if status != 200 or not (value or {}).get('job'):
            return False, said + ' The download did not start (%s): %s' % (status, json.dumps(value)[:300])
        row = _prompt_wait(step, eclipse, token, value['job'], clock, sleep, 180)
        if row.get('phase') != 'complete':
            return False, said + ' The download stopped: %s' % (row.get('error') or row.get('phase'))
        said += ' Downloaded.'
    if step.get('text'):
        status, value = _prompt(eclipse, 'rewrite', {'text': step['text'], 'seconds': step.get('seconds', 6)}, token)
        if status != 200 or not (value or {}).get('job'):
            return False, said + ' Enhance did not start (%s): %s' % (status, json.dumps(value)[:300])
        row = _prompt_wait(step, eclipse, token, value['job'], clock, sleep, 20)
        if row.get('phase') != 'complete' or not row.get('text'):
            return False, said + ' Enhance failed: %s' % (row.get('error') or row.get('phase'))
        (folder / (step['id'] + '.txt')).write_text(row['text'], encoding='utf-8')
        said += ' Enhance answered with %d words (%s.txt).' % (len(row['text'].split()), step['id'])
    return True, said


def run_note(step, eclipse, folder, clock, sleep):
    return None, step['say']


RUNNERS = {'command': run_command, 'http': run_http, 'film': run_film, 'sound_setup': run_sound_setup, 'sound': run_sound,
           'prompt': run_prompt, 'note': run_note}
NEEDS = {'command': ('run',), 'http': ('path',), 'film': ('script',), 'sound_setup': (), 'sound': ('text',), 'prompt': (), 'note': ('say',)}


def read_steps(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    steps = value.get('steps') if isinstance(value, dict) else None
    if not isinstance(steps, list) or not steps:
        raise ValueError('The list has no steps')
    seen = set()
    for step in steps:
        if not isinstance(step, dict) or step.get('type') not in RUNNERS:
            raise ValueError('Every step needs a type: %s' % ', '.join(RUNNERS))
        identity = step.get('id')
        if not isinstance(identity, str) or not identity.replace('-', '').replace('_', '').isalnum() or identity in seen:
            raise ValueError('Every step needs its own id of letters, digits, - and _ (%r)' % (identity,))
        seen.add(identity)
        for key in NEEDS[step['type']]:
            if not step.get(key):
                raise ValueError('Step %s needs "%s"' % (identity, key))
    return steps


def in_words(steps, results):
    mark = {True: 'PASSED', False: 'FAILED', None: 'TO DO BY HAND'}
    rows = ['# PC test queue', '']
    for step in steps:
        row = results.get(step['id'])
        if row is None:
            rows.append('- [not run yet] %s' % step.get('name', step['id']))
        else:
            rows.append('- [%s] %s (%s, %d min): %s' % (mark[row['passed']], step.get('name', step['id']), row['at'],
                                                         round(row['seconds'] / 60), row['said']))
    return '\n'.join(rows) + '\n'


def run(steps, out, eclipse, *, names=None, again=False, clock=time.monotonic, sleep=time.sleep, say=print, now=lambda: time.strftime('%d %b %H:%M')):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    kept = out / 'results.json'
    results = {} if again or not kept.is_file() else json.loads(kept.read_text(encoding='utf-8'))
    for step in steps:
        if (out / 'STOP').exists():
            say('Stopped: the STOP file is there.')
            break
        if step['id'] in results and results[step['id']]['passed'] is not False:
            continue                      # done on an earlier run; a failed step gets another go
        say('>> %s' % step.get('name', step['id']))
        began = clock()
        try:
            passed, said = RUNNERS[step['type']](filled(step, {'out': str(out), 'python': sys.executable, **(names or {})}), eclipse, out, clock, sleep)
        except Exception as error:        # noqa: BLE001 - one broken step must not stop the night's list
            passed, said = False, '%s: %s' % (type(error).__name__, error)
        results[step['id']] = dict(passed=passed, said=' '.join(str(said).split())[:1200], seconds=round(clock() - began, 1), at=now())
        kept.write_text(json.dumps(results, indent=1), encoding='utf-8')
        (out / 'results.md').write_text(in_words(steps, results), encoding='utf-8')
        say('   %s' % results[step['id']]['said'][:300])
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run a list of PC tests back to back.')
    parser.add_argument('list')
    parser.add_argument('--out', required=True, help='folder for the results')
    parser.add_argument('--eclipse', default='auto', help='Eclipse URL; auto finds the port Eclipse answers on')
    parser.add_argument('--again', action='store_true', help='forget earlier results and start from the first step')
    parser.add_argument('--only', help='run just these step ids, comma separated')
    parser.add_argument('--set', action='append', default=[], metavar='name=value', help='a value for {name} in the list')
    args = parser.parse_args(argv)
    steps = read_steps(args.list)
    if args.only:
        wanted = set(args.only.split(','))
        steps = [step for step in steps if step['id'] in wanted]
    names = {'here': str(Path(args.list).resolve().parent), 'repo': str(Path(__file__).resolve().parents[1])}
    names.update(pair.split('=', 1) for pair in args.set if '=' in pair)
    if args.eclipse == 'auto':
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from eclipse_port import eclipse_url
        args.eclipse = eclipse_url()
    results = run(steps, args.out, Eclipse(args.eclipse), names=names, again=args.again)
    failed = [key for key, row in results.items() if row['passed'] is False]
    print('Done. %d steps, %d failed. Results: %s' % (len(results), len(failed), Path(args.out) / 'results.md'))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
