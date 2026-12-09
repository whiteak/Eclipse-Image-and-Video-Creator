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
import hashlib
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
# Each add-on: where it comes from, its exact size (and sha256 where its author publishes one), what it is for and how
# its author says to use it. Groups: 'pictures' (MOSS-Image), 'video' (one motion add-on per shot),
# 'detail' (small single-subject add-ons that stack under a motion add-on and the character's own LoRA).
ADDONS = {
    'pictures': dict(
        group='pictures', name='18+ pictures (MOSS-Image)', repo='axiomofmind/Moss-image-nsfw-uncensored-lora',
        file='MOSS-Image-NSFW-Uncensored-LoRA-ComfyUI.safetensors', bytes=74379592, licence='Apache-2.0',
        sha256='4480e3154fd663d5ee6daa86ac59d0fd211ce495b9dfeedfb914c38f777f3a0b', trigger='moss_xvstyle', strength=0.8,
        use='Pictures page, model MOSS-Image: add it under LoRA at 0.8. Start the description with moss_xvstyle and write full sentences.'),
    'video': dict(
        group='video', name='18+ video for cast shots (AfterMidnight)', repo='SexGod1979/AfterMidnight-MiniMax-H3-NSFW',
        file='AfterMidnight_ref2va_h3_sexytime_rank64-v1.2.safetensors', bytes=1192828320, licence='Apache-2.0 (on H3: MiniMax H3 Community Licence)',
        trigger='', strength=1.0, use='Shots made from cast pictures (H3 Ref2VA): add it under LoRA at 1.0. Made for motion.'),
    'video_soft': dict(
        group='video', name='18+ video for cast shots, softer and more detailed (AfterMidnight)', repo='SexGod1979/AfterMidnight-MiniMax-H3-NSFW',
        file='AfterMidnight_ref2va_h3_softer_rank64_v1.safetensors', bytes=1192828168, licence='Apache-2.0 (on H3: MiniMax H3 Community Licence)',
        trigger='', strength=1.0, use='Same as the one above but trained for detail over motion. Use one of the two, never both.'),
    'video_first_frame': dict(
        group='video', name='18+ video from a first picture or from words (HMNSFW V3)', repo='Hearmeman/minimax-h3-loras',
        file='HMNSFW-Extreme-Realism.safetensors', bytes=620977128, licence='MiniMax H3 Community Licence',
        sha256='55aa39239ea4b408dee601cb0fa49157ec13fe2a54eccbb2fb725b124e43c1b5', trigger='', strength=0.8,
        use='Video from a first picture or from words (not cast shots): add it at 0.6 to 1.0. Plain sentences, no trigger word.'),
    'detail_breasts': dict(
        group='detail', name='Detail: breasts (HMBreasts V2)', repo='Hearmeman/minimax-h3-loras', file='HMBreastsV2.safetensors', bytes=77580016,
        licence='MiniMax H3 Community Licence', sha256='d260653bdf10775380a44c8f1486bcc4690bd57085cb034002a8fb878f1ad36f', trigger='', strength=1.0,
        use='Stacks under a video add-on. Describe size, shape and areoles in plain words.'),
    'detail_vulva': dict(
        group='detail', name='Detail: female anatomy (HMPussy V2)', repo='Hearmeman/minimax-h3-loras', file='HMPussyV2.safetensors', bytes=77580016,
        licence='MiniMax H3 Community Licence', sha256='7b9559077d8ac623d52b64b438d8ad60cb85b31b6fecf011aab238b70962a2ed', trigger='', strength=1.0,
        use='Stacks under a video add-on. Start at 1.0 and lower it if it takes over.'),
    'detail_penis': dict(
        group='detail', name='Detail: male anatomy (HMPenis)', repo='Hearmeman/minimax-h3-loras', file='HMPenis_v2_e35.safetensors', bytes=310168344,
        licence='MiniMax H3 Community Licence', sha256='c6c58e9fee848b45e99f97d2520aba4ac63dfc354c07e13c29ac5d8a31a68060', trigger='HMPenis', strength=1.0,
        use='Stacks under a video add-on. Start the description with HMPenis and say the camera side (front, back or side).'),
    'detail_climax': dict(
        group='detail', name='Action: climax (HMCumshot 1.0)', repo='Hearmeman/minimax-h3-loras', file='HMCumshot_V1.0.safetensors', bytes=310168344,
        licence='MiniMax H3 Community Licence', sha256='634c39cfcbfd9421a2d7b5adc62573fc232384c4c75e003c2e11d3408ad0765c', trigger='cumshot', strength=0.9,
        use='Add at 0.9 for that moment only; describe it plainly.'),
    'detail_solo': dict(
        group='detail', name='Action: solo (HMMasturbation 2.0)', repo='Hearmeman/minimax-h3-loras', file='hmmasturbation_v2.safetensors', bytes=310168344,
        licence='MiniMax H3 Community Licence', sha256='f0e4bfbe5baebe972880d2250a227e2f475aa8c18d6d01ed897288d9741659d2', trigger='', strength=1.0,
        use='Solo scenes. Start at 1.0 and lower it if the motion stutters.'),
}
# Words that point at a child. Broad on purpose: a wrongly refused description is reworded in seconds.
_CHILD = re.compile(
    r"\b(child(ren)?|kids?|minors|minor(?!\s+[a-z])|minor\s+(girl|boy|child|female|male)|under[\s-]?age[d]?|teen(s|age[rd]?s?)?|pre[\s-]?teens?|tweens?|school[\s-]?(girl|boy|child|kid)s?|"
    r"lolis?|lolicon|shota(con)?|toddlers?|bab(y|ies)(?![\s-]*(oil|doll|blue|pink|powder))|infants?|juveniles?|adolescents?|pubescent|prepubescent|"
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


# Films (Paste a film): a script, or one shot of it, names add-ons by id in "addons": ["video", "detail_breasts"] or
# [{"id": "video", "strength": 0.8}]. One motion add-on a shot (group 'video'), details stack under it.
FILM_GROUPS = ('video', 'detail')
MOST_FILM_ADDONS = 4


def _asked(value):
    """[(id, strength or None)] from an "addons" value; raises ValueError with the reason when it is not one."""
    if not isinstance(value, list) or len(value) > MOST_FILM_ADDONS:
        raise ValueError('must be a list of up to %d add-on ids' % MOST_FILM_ADDONS)
    rows = []
    for item in value:
        key, strength = (item.get('id'), item.get('strength')) if isinstance(item, dict) and not set(item) - {'id', 'strength'} else (item, None)
        if not isinstance(key, str) or key not in ADDONS or ADDONS[key]['group'] not in FILM_GROUPS:
            raise ValueError('names an add-on films cannot use (%r); the ones films use are: %s'
                             % (key, ', '.join(k for k, row in ADDONS.items() if row['group'] in FILM_GROUPS)))
        if strength is not None and (isinstance(strength, bool) or not isinstance(strength, (int, float)) or not 0 < strength <= 1.5):
            raise ValueError('strength must be a number above 0 and at most 1.5')
        if key in [row[0] for row in rows]:
            raise ValueError('names %s twice' % key)
        rows.append((key, strength))
    if sum(ADDONS[key]['group'] == 'video' for key, _ in rows) > 1:
        raise ValueError('names more than one motion add-on; a shot takes one (video, video_soft or video_first_frame)')
    return rows


def film_addons(play, shot):
    """The add-ons one shot asks for: its own "addons" (an empty list keeps the film's off this shot), else the film's."""
    value = shot.get('addons') if isinstance(shot, dict) and 'addons' in shot else (play or {}).get('addons')
    return _asked(value) if value else []


def film_problems(play, *, on=None, loras=None):
    """[{path, message}] for a film script's "addons": a bad list, 18+ switched off, an add-on not downloaded, or words
    that point at someone under 18. [] for a script that names none."""
    places = [('/addons', play, None)] + [('/shots/%d/addons' % i, shot, shot) for i, shot in enumerate(play.get('shots') or [])
                                           if isinstance(shot, dict)]
    problems, used = [], False
    for path, holder, shot in places:
        if not holder.get('addons'):
            continue
        used = True
        try:
            rows = _asked(holder['addons'])
        except ValueError as error:
            problems.append(dict(path=path, message='"addons" ' + str(error)))
            continue
        if (enabled() if on is None else on):
            folder = Path(loras) if loras is not None else loras_folder()
            for key, _ in rows:
                if not (folder / FOLDER / ADDONS[key]['file']).is_file():
                    problems.append(dict(path=path, message='The add-on "%s" is not downloaded yet. Download it in Settings, 18+ content.' % ADDONS[key]['name']))
    if used and not (enabled() if on is None else on):
        problems.insert(0, dict(path='/addons', message='This script uses 18+ add-ons, and 18+ content is switched off. Switch it on in Settings, 18+ content, or take "addons" out.'))
    if used and any(_CHILD.search(text) for text in _strings(play)):
        problems.append(dict(path='/shots', message=REFUSED))
    return problems


def film_loras(play, shot):
    """The LoRA rows a film shot's take carries for its add-ons ([] when it names none or 18+ is off)."""
    try:
        rows = film_addons(play, shot)
    except ValueError:
        return []
    if not rows or not enabled():
        return []
    # Spelled as ComfyUI lists it (folder\file on Windows): the agent's check compares names exactly.
    return [dict(name=os.path.join(FOLDER, ADDONS[key]['file']), strength=float(strength if strength is not None else ADDONS[key]['strength']))
            for key, strength in rows]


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
        try:    # the page says why (web/adult_notice.js); the emptied graph alone reads as a generic error
            from server import PromptServer
            PromptServer.instance.send_sync('freevideo_adult_refused', dict(reason=why))
        except Exception:  # noqa: BLE001 - the refusal stands without its notice
            pass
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
                rows.append(dict(id=key, group=addon['group'], name=addon['name'], bytes=addon['bytes'], licence=addon['licence'], use=addon['use'],
                                 strength=addon['strength'], trigger=addon['trigger'],
                                 source='https://huggingface.co/' + addon['repo'], installed=here,
                                 lora=os.path.join(FOLDER, addon['file']) if here and on else None, **self.value[key]))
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
        if addon.get('sha256'):
            digest = hashlib.sha256()
            with open(partial, 'rb') as stream:
                while block := stream.read(1 << 20):
                    digest.update(block)
            if digest.hexdigest() != addon['sha256']:
                partial.unlink(missing_ok=True)
                raise OSError('the file is not the one its author published; try again')
        os.replace(partial, target)
        if addon['trigger']:
            try:    # its trigger word goes into descriptions by itself, as for any LoRA with saved words
                from .lora_triggers import set_trigger
                set_trigger(FOLDER + '/' + addon['file'], addon['trigger'])
            except Exception:  # noqa: BLE001 - Settings shows the word, so it can be typed
                pass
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
