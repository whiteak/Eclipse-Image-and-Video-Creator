"""Remake this take (fork addition, plan 5.4): a saved video queued again exactly as it was made.

Every take's video carries the ComfyUI graph that made it (the 'prompt' tag), with its pictures, cast references,
LoRAs, model and settings. A remake sends that graph back to the queue, with the same seed (the same shot again, e.g.
after an engine update) or a new one (another take of the same shot).
"""
import json
import random
from pathlib import Path

GENERATORS = {'FreeVideoGenerate'}
VIDEO_NAMES = ('video.mp4', 'video.untrimmed.mp4', 'video.unsynced.mp4', 'video.before-effect.mp4')   # a trimmed, voice-shifted or effected take keeps its graph in its original


def saved_graph(folder):
    import av
    for name in VIDEO_NAMES:
        path = Path(folder) / name
        if not path.is_file():
            continue
        try:
            with av.open(str(path)) as container:
                text = container.metadata.get('prompt')
        except (OSError, av.error.FFmpegError):
            continue
        if text:
            graph = json.loads(text)
            if isinstance(graph, dict) and any(isinstance(n, dict) and n.get('class_type') in GENERATORS for n in graph.values()):
                return graph
    raise ValueError('This take kept no settings to remake it from')


def missing_files(graph, input_root):
    """Pictures and clips the graph needs that are no longer in the input folder."""
    missing = []
    for node in graph.values():
        if node.get('class_type') == 'FreeVideoMedia':
            try:
                rows = json.loads(node['inputs'].get('assets') or '[]')
            except (TypeError, ValueError):
                continue
            missing += [row['file'] for row in rows if isinstance(row, dict) and row.get('file') and row.get('enabled', True)
                        and not (Path(input_root) / row['file']).is_file()]
    return sorted(set(missing))


def remake_graph(graph, seed='same', fixes=()):
    """The graph to queue and the seed it uses: the take's own seed, or a new random one. `fixes` (review notes'
    directions, plan 5.5) are added to the end of the prompt."""
    graph = json.loads(json.dumps(graph))
    used = None
    for node in graph.values():
        if node.get('class_type') in GENERATORS:
            inputs = node.setdefault('inputs', {})
            if fixes and isinstance(inputs.get('text'), str):
                inputs['text'] = inputs['text'].rstrip() + ' ' + ' '.join(f.strip().rstrip('.') + '.' for f in fixes)
            if seed == 'new':
                inputs['seed'] = used = used if used is not None else random.randrange(1, 2 ** 31)
            else:
                used = inputs.get('seed')
                inputs['force_regenerate'] = True   # the same seed would otherwise come back from the result cache
    return graph, used


def remake(url, output_root, input_root, identity, seed='same', fixes=()):
    import urllib.request
    from .report_card import take_folder
    if seed not in ('same', 'new'):
        raise ValueError('seed must be same or new')
    graph = saved_graph(take_folder(output_root, identity))
    gone = missing_files(graph, input_root)
    if gone:
        raise ValueError('Pictures this take used are gone: ' + ', '.join(gone[:4]))
    graph, used = remake_graph(graph, seed, fixes)
    request = urllib.request.Request(url + '/prompt', method='POST', data=json.dumps(dict(prompt=graph)).encode(),
                                     headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        answer = json.loads(response.read() or b'{}')
    return dict(prompt_id=answer.get('prompt_id'), seed=used)


def take_seed(folder):
    """The seed a saved take was made with, or None."""
    try:
        graph = saved_graph(folder)
    except (ValueError, OSError):
        return None
    return next((n.get('inputs', {}).get('seed') for n in graph.values() if n.get('class_type') in GENERATORS), None)


def best_of(url, output_root, input_root, identity, takes=3, update=lambda **values: None, wait=6 * 3600, poll=5.):
    """Best of N (ease of use): N-1 more takes of a shot with new seeds, queued together so the graphics card never
    waits between them, each found in the library by its seed. Returns every take's id, the first one included; the
    page ranks them by their Report Cards (report_card.rank)."""
    import time
    import urllib.request
    if type(takes) is not int or not 2 <= takes <= 6:
        raise ValueError('takes must be 2 to 6')
    library = Path(output_root) / 'FreeVideo'
    before = set(library.glob('*/*/video.mp4'))
    queued = [remake(url, output_root, input_root, identity, 'new') for _ in range(takes - 1)]
    update(phase='rendering', takes=takes, made=[identity])
    made, waiting, deadline = [identity], {q['prompt_id']: q['seed'] for q in queued}, time.monotonic() + wait
    while waiting:
        if time.monotonic() > deadline:
            raise TimeoutError('the takes took longer than %d hours' % (wait // 3600))
        time.sleep(poll)
        for prompt_id in list(waiting):
            with urllib.request.urlopen(url + '/history/' + prompt_id, timeout=60) as response:
                history = json.loads(response.read() or b'{}')
            if prompt_id not in history:
                continue
            seed = waiting.pop(prompt_id)
            if history[prompt_id].get('status', {}).get('status_str') != 'success':
                continue   # a stopped take is left out; the rest are still compared
            new = sorted(set(library.glob('*/*/video.mp4')) - before, key=lambda p: p.stat().st_mtime, reverse=True)
            found = next((p for p in new if take_seed(p.parent) == seed), None)
            if found is not None:
                before.add(found)
                made.append('%s/%s' % (found.parent.parent.name, found.parent.name))
                update(made=list(made))
    if len(made) < 2:
        raise RuntimeError('No new take finished, so there is nothing to compare.')
    update(phase='complete', made=list(made))
    return made


_runs, _runs_lock = {}, __import__('threading').Lock()


def start_best_of(url, output_root, input_root, identity, takes):
    """A best-of run on its own thread; its state is read with run_state(id)."""
    import threading
    import uuid
    from .report_card import take_folder
    saved_graph(take_folder(output_root, identity))   # a take with nothing to remake from is refused at once
    run = uuid.uuid4().hex[:12]
    state = dict(id=run, phase='queuing', takes=takes, made=[identity], error=None)
    with _runs_lock:
        _runs[run] = state

    def set_(**values):
        with _runs_lock:
            state.update(values)

    def go():
        try:
            best_of(url, output_root, input_root, identity, takes, set_)
        except Exception as error:  # noqa: BLE001 - shown on the run, never raised into the server
            set_(phase='failed', error=str(error) or type(error).__name__)
    threading.Thread(target=go, name='eclipse-best-of', daemon=True).start()
    return dict(state)


def run_state(run):
    with _runs_lock:
        state = _runs.get(run)
        return None if state is None else json.loads(json.dumps(state))


def register():
    from aiohttp import web
    import asyncio
    import urllib.error
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_remake', False):
        return
    server._freevideo_remake = True

    @server.routes.post('/freevideo/remake')
    async def remake_route(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            result = await asyncio.to_thread(remake, 'http://127.0.0.1:%d' % server.port, folder_paths.get_output_directory(),
                                             folder_paths.get_input_directory(), body.get('id'), body.get('seed', 'same'))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except (OSError, urllib.error.URLError) as error:
            return web.json_response(dict(error='Could not queue the remake: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/best-of')
    async def best_of_route(request):
        """Best of N: more takes of a saved take with new seeds; read GET /freevideo/best-of?id= until it is complete."""
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')
        try:
            body = await request.json()
            takes = body.get('takes', 3)
            if type(takes) is not int or not 2 <= takes <= 6:
                raise ValueError('takes must be 2 to 6')
            state = await asyncio.to_thread(start_best_of, 'http://127.0.0.1:%d' % server.port, folder_paths.get_output_directory(),
                                            folder_paths.get_input_directory(), body.get('id'), takes)
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(state, headers={'Cache-Control': 'no-store'})

    @server.routes.get('/freevideo/best-of')
    async def best_of_state(request):
        state = run_state(request.query.get('id') or '')
        if state is None:
            return web.json_response(dict(error='Unknown run'), status=404)
        return web.json_response(state, headers={'Cache-Control': 'no-store'})
