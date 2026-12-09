"""18+ content (fork addition, 9 Dec 2026): one switch in Settings, off by default, and the add-ons it unlocks.

Off: Eclipse behaves as before and the add-ons are not in any LoRA list (their files rest in a folder of Eclipse's own).
On (the user confirms they are an adult and that everyone shown is an adult who is fictional or has agreed): the add-ons
can be downloaded and appear in the LoRA lists under "eclipse-18plus/".

Two rules hold whatever the switch says:
- a description that points at a child is refused when an 18+ add-on is in use (check());
- a graph queued with an 18+ add-on while the switch is off, or with such a description, is refused (guard_graph()).

The add-ons are the picks of the 9 Dec review, both for models Eclipse already uses (no second engine):
pictures on MOSS-Image, video on MiniMax H3 Ref2VA.
"""
import json
import os
import re
import shutil
import threading
import urllib.request
from pathlib import Path

from . import keeping

FOLDER = 'eclipse-18plus'          # under ComfyUI's loras folder while the switch is on
SOURCE = 'https://huggingface.co/%s/resolve/main/%s'
ADDONS = {
    'pictures': dict(
        name='18+ pictures (MOSS-Image)', repo='axiomofmind/Moss-image-nsfw-uncensored-lora',
        file='MOSS-Image-NSFW-Uncensored-LoRA-ComfyUI.safetensors', bytes=74379592, licence='Apache-2.0',
        trigger='moss_xvstyle', use='Pictures page, model MOSS-Image: add it under LoRA; its trigger word is put in for you.'),
    'video': dict(
        name='18+ video (H3 cast shots)', repo='SexGod1979/AfterMidnight-MiniMax-H3-NSFW',
        file='AfterMidnight_ref2va_h3_sexytime_rank64-v1.2.safetensors', bytes=1192828320, licence='MiniMax H3 Community Licence',
        trigger='', use='Video page with cast pictures (H3): add it under LoRA at strength 1.0.'),
}
# Words that point at a child. Broad on purpose: a wrongly refused description is reworded in seconds.
_CHILD = re.compile(
    r"\b(child(ren)?|kids?|minors?|under[\s-]?age[d]?|teen(s|age[rd]?s?)?|pre[\s-]?teens?|tweens?|school[\s-]?(girl|boy|child|kid)s?|"
    r"lolis?|lolicon|shota(con)?|toddlers?|bab(y|ies)|infants?|juveniles?|adolescents?|pubescent|prepubescent|"
    r"(young|little|small)\s+(girl|boy)s?|jail[\s-]?bait|(1[0-7]|[1-9])[\s-]*(years?[\s-]*old|y/?o)\b|"
    r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh)[\s-]grader?s?)\b", re.I)
REFUSED = '18+ add-ons are for adults only: the description points at someone under 18. Reword it.'
OFF = 'An 18+ add-on is in this job, but 18+ content is switched off in Settings.'


def enabled():
    return keeping.settings().get('adult') is True


def loras_folder():
    import folder_paths
    return Path(folder_paths.get_folder_paths('loras')[0])


def resting_folder():
    """Where the add-ons rest while the switch is off: outside every model list."""
    return keeping.settings_file().parent / 'adult-addons'


def _place(key, on, loras):
    return (Path(loras) / FOLDER if on else resting_folder()) / ADDONS[key]['file']


def _move_all(on, loras):
    """Puts every downloaded add-on where the switch says it belongs."""
    for key, addon in ADDONS.items():
        source, target = _place(key, not on, loras), _place(key, on, loras)
        if source.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
    try:
        (Path(loras) / FOLDER).rmdir() if not on else None
    except OSError:
        pass


def set_enabled(on, *, confirmed=False, loras=None):
    """Turns 18+ content on (only with the user's confirmation) or off; returns the new state."""
    if not isinstance(on, bool):
        raise ValueError('Invalid request')
    if on and confirmed is not True:
        raise ValueError('Confirm that you are 18 or over and that everyone shown is an adult who is fictional or has agreed.')
    current = keeping.settings()
    current['adult'] = on
    path = keeping.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=1), encoding='utf-8')
    _move_all(on, loras if loras is not None else loras_folder())
    return on


def uses_addon(names):
    return any(isinstance(name, str) and name.replace('\\', '/').startswith(FOLDER + '/') for name in names or ())


def check(prompt, names):
    """The reason a job with these LoRAs and this description is refused, or None."""
    if not uses_addon(names):
        return None
    if not enabled():
        return OFF
    if _CHILD.search(str(prompt or '')):
        return REFUSED
    return None


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def graph_refusal(graph):
    """The same check for a whole queued graph: any text in it that names an add-on, against every text in it."""
    marker = FOLDER + '/'
    texts = list(_strings(graph))
    if not any(marker in text.replace('\\\\', '/').replace('\\', '/') for text in texts):
        return None
    if not enabled():
        return OFF
    return REFUSED if any(_CHILD.search(text) for text in texts) else None


def guard_graph(json_data):
    """ComfyUI's on-queue hook: a refused graph is emptied, so nothing renders and the page is told why."""
    try:
        why = graph_refusal(json_data.get('prompt'))
    except Exception:  # noqa: BLE001 - a graph this cannot read is not ours to stop
        why = None
    if why:
        import logging
        logging.warning('[Eclipse] %s', why)
        json_data['prompt'] = {}
        json_data.setdefault('extra_data', {})['eclipse_refused'] = why
    return json_data


class Downloads:
    """One add-on at a time into its folder: resumed where it stopped, kept only at its exact size."""

    def __init__(self, loras, *, opener=urllib.request.urlopen):
        self.loras, self.opener = loras, opener
        self.lock, self.value = threading.Lock(), {key: dict(state='idle', done=0, error='') for key in ADDONS}

    def state(self):
        on, loras = enabled(), self.loras()
        with self.lock:
            rows = []
            for key, addon in ADDONS.items():
                here = any(_place(key, where, loras).is_file() for where in (True, False))
                rows.append(dict(id=key, name=addon['name'], bytes=addon['bytes'], licence=addon['licence'], use=addon['use'],
                                 source='https://huggingface.co/' + addon['repo'], installed=here,
                                 lora=FOLDER + '/' + addon['file'] if here and on else None, **self.value[key]))
        return dict(enabled=on, addons=rows)

    def _fetch(self, key):
        addon = ADDONS[key]
        target = _place(key, True, self.loras())
        partial = target.with_name(target.name + '.partial')
        target.parent.mkdir(parents=True, exist_ok=True)
        have = partial.stat().st_size if partial.is_file() else 0
        if have > addon['bytes']:
            partial.unlink()
            have = 0
        if have < addon['bytes']:
            request = urllib.request.Request(SOURCE % (addon['repo'], addon['file']), headers={'User-Agent': 'eclipse', **({'Range': 'bytes=%d-' % have} if have else {})})
            with self.opener(request, timeout=60) as response:
                if have and getattr(response, 'status', 200) != 206:
                    have = 0
                with open(partial, 'ab' if have else 'wb') as out:
                    while True:
                        block = response.read(1 << 20)
                        if not block:
                            break
                        out.write(block)
                        have += len(block)
                        with self.lock:
                            self.value[key]['done'] = have
        if partial.stat().st_size != addon['bytes']:
            partial.unlink(missing_ok=True)
            raise OSError('the download was not complete; try again')
        os.replace(partial, target)
        if not enabled():           # switched off while it downloaded
            _move_all(False, self.loras())

    def start(self, key, wait=False):
        if key not in ADDONS:
            raise ValueError('Invalid request')
        if not enabled():
            raise ValueError('Turn 18+ content on first.')
        with self.lock:
            if any(row['state'] == 'running' for row in self.value.values()):
                return False
            self.value[key] = dict(state='running', done=0, error='')

        def work():
            try:
                self._fetch(key)
                wrong = ''
            except Exception as error:  # noqa: BLE001 - shown in Settings
                wrong = str(error) or type(error).__name__
            with self.lock:
                self.value[key] = dict(state='failed' if wrong else 'idle', done=0, error=wrong)
        thread = threading.Thread(target=work, name='eclipse-18plus-download', daemon=True)
        thread.start()
        if wait:
            thread.join()
        return True


def register():
    import asyncio
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_adult', None) is not None:
        return
    downloads = server._eclipse_adult = Downloads(loras_folder)
    server.add_on_prompt_handler(guard_graph)
    headers = {'Cache-Control': 'no-store'}
    try:
        _move_all(enabled(), loras_folder())    # a switch changed by hand, or a folder restored from a backup
    except OSError:
        pass

    def guard(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/adult')
    async def read(request):
        guard(request)
        return web.json_response(await asyncio.to_thread(downloads.state), headers=headers)

    @server.routes.post('/freevideo/adult')
    async def write(request):
        guard(request)
        try:
            body = await request.json()
            if 'enabled' in body:
                await asyncio.to_thread(set_enabled, body['enabled'], confirmed=body.get('confirmed'))
            if 'download' in body:
                await asyncio.to_thread(downloads.start, body['download'])
            return web.json_response(await asyncio.to_thread(downloads.state), headers=headers)
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400, headers=headers)
        except OSError as error:
            return web.json_response(dict(error='Could not change it: %s' % error), status=409, headers=headers)
