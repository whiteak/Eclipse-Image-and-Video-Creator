"""Film switches in Settings (fork addition, 9 Dec 2026 audit).

Seven behaviours of films and their checks could only be changed by an environment variable set before Eclipse starts,
so nobody could see them. They are now settings: saved in ~/.eclipse/keeping.json under "switches" and put into this
process's environment, where the code that reads them already looks. A variable the user set themselves before the
start always wins and shows as fixed.
"""
import json
import os

from . import keeping

# name: the environment variable it fills, its kind, what Settings shows, and the value when nothing is saved.
SWITCHES = {
    'face_pass': dict(env='FREEVIDEO_FILM_FACE_PASS', kind='toggle', on='1', off='0', default=True,
                      title='Redraw faces that fall under the pass mark',
                      help='A film redraws the faces of takes just under the mark from the cast card photos.'),
    'angle_faces': dict(env='FREEVIDEO_ANGLE_FACES', kind='toggle', on='on', off='', default=False,
                        title='Score turned faces against side and three-quarter card pictures',
                        help='Stricter and fairer for conversation shots. Needs those pictures on the cast cards.'),
    'picture_reader': dict(env='FREEVIDEO_FILM_LOOK', kind='toggle', on='on', off='', default=False,
                           title='Have the picture reader look at every kept take',
                           help='Checks clothes, hands and the set after the film is joined. Uses the graphics card and adds time.'),
    'prompt_model': dict(env='FREEVIDEO_PROMPT_MODEL', kind='choice', default='',
                         choices=[['', 'Standard (Qwen3-VL 4B)'], ['8b', 'Stronger (Qwen3-VL 8B, 17.5 GB download)']],
                         title='Model behind Enhance and the picture reader',
                         help='The stronger model writes better prompts and reads pictures more carefully. Restart Eclipse after changing it; the first Enhance then offers the download.'),
    'film_enhance': dict(env='FREEVIDEO_FILM_ENHANCE', kind='toggle', on='on', off='', default=False,
                         title='Offer "Enhance actions" on Paste a film (trial)',
                         help='Adds a button that has the local prompt model rewrite each shot\'s action before filming. Not yet proven better than the script as written.'),
    'face_bar': dict(env='FREEVIDEO_FACE_BAR', kind='number', low=.3, high=.95, default='',
                     title='Face pass mark',
                     help='Leave empty for the built-in mark. A card with its own mark keeps it.'),
    'sync_match': dict(env='FREEVIDEO_FILM_SYNC_MATCH', kind='number', low=.05, high=1., default='',
                       title='Lip-sync match needed',
                       help='Leave empty to keep lip sync as advice only. For example 0.4 reshoots takes below it.'),
    'spare_days': dict(env='FREEVIDEO_SPARE_DAYS', kind='days', low=1, high=365, default='',
                       title='Days before unused takes are deleted',
                       help='Leave empty for 7 days after a film is finished. Type off to keep them for ever.'),
    'upscaler': dict(env='FREEVIDEO_UPSCALER', kind='choice', default='',
                     choices=[['', 'Best available (Kandinsky first)'], ['kandinsky', 'Kandinsky Video SR'], ['relayvsr', 'RelayVSR (quick)'],
                              ['realesrgan', 'Real-ESRGAN (lightest)']],
                     title='Upscaler for masters and 4K', help='Which model enlarges a finished film.'),
}
# Variables that were already set when Eclipse started: the user's own, never changed from Settings.
_FIXED = {row['env'] for row in SWITCHES.values() if os.environ.get(row['env'])}


def _clean(name, value):
    """A value from the page as the text its variable holds ('' = not set)."""
    row = SWITCHES[name]
    if row['kind'] == 'toggle':
        if not isinstance(value, bool):
            raise ValueError('Invalid value for ' + name)
        return '' if value == row['default'] else (row['on'] if value else (row['off'] or '0'))
    text = '' if value is None else str(value).strip().lower()
    if not text:
        return ''
    if row['kind'] == 'choice':
        if text not in [choice[0] for choice in row['choices']]:
            raise ValueError('Invalid value for ' + name)
        return text
    if row['kind'] == 'days' and text in ('off', 'never'):
        return 'off'
    try:
        number = float(text)
    except ValueError:
        raise ValueError('%s: type a number' % row['title']) from None
    if not row['low'] <= number <= row['high']:
        raise ValueError('%s: between %g and %g' % (row['title'], row['low'], row['high']))
    return '%g' % number


def saved():
    value = keeping.settings().get('switches')
    return {key: text for key, text in value.items() if key in SWITCHES and isinstance(text, str)} if isinstance(value, dict) else {}


def apply(environ=None):
    """Puts the saved switches where the film code reads them; a variable the user set themselves is left alone."""
    environ = os.environ if environ is None else environ
    kept = saved()
    for name, row in SWITCHES.items():
        if row['env'] in _FIXED:
            continue
        if kept.get(name):
            environ[row['env']] = kept[name]
        else:
            environ.pop(row['env'], None)


def save(values):
    """Checks and keeps {name: value} from the page, then applies them. Returns state()."""
    if not isinstance(values, dict) or set(values) - set(SWITCHES):
        raise ValueError('Invalid request')
    kept = saved()
    for name, value in values.items():
        text = _clean(name, value)
        if text:
            kept[name] = text
        else:
            kept.pop(name, None)
    current = keeping.settings()
    current['switches'] = kept
    path = keeping.settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=1), encoding='utf-8')
    apply()
    return state()


def state():
    kept, rows = saved(), []
    for name, row in SWITCHES.items():
        fixed = row['env'] in _FIXED
        text = os.environ.get(row['env'], '') if fixed else kept.get(name, '')
        if row['kind'] == 'toggle':
            value = row['default'] if not text else text.strip().lower() in ('1', 'on', 'yes', 'true')
        else:
            value = text
        rows.append(dict(id=name, kind=row['kind'], title=row['title'], help=row['help'], value=value, fixed=fixed,
                         **({'choices': row['choices']} if row['kind'] == 'choice' else {})))
    return dict(switches=rows)


def register():
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_switches', False):
        return
    server._eclipse_switches = True
    apply()
    headers = {'Cache-Control': 'no-store'}

    def guard(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/switches')
    async def read(request):
        guard(request)
        return web.json_response(state(), headers=headers)

    @server.routes.post('/freevideo/switches')
    async def write(request):
        guard(request)
        try:
            return web.json_response(save(await request.json()), headers=headers)
        except (ValueError, TypeError) as error:
            return web.json_response(dict(error=str(error)), status=400, headers=headers)
        except OSError as error:
            return web.json_response(dict(error='Could not save: %s' % error), status=409, headers=headers)
