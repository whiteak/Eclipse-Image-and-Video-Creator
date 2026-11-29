"""Remake this take (fork addition, plan 5.4): a saved video queued again exactly as it was made.

Every take's video carries the ComfyUI graph that made it (the 'prompt' tag), with its pictures, cast references,
LoRAs, model and settings. A remake sends that graph back to the queue, with the same seed (the same shot again, e.g.
after an engine update) or a new one (another take of the same shot).
"""
import json
import random
from pathlib import Path

GENERATORS = {'FreeVideoGenerate'}
VIDEO_NAMES = ('video.mp4', 'video.untrimmed.mp4', 'video.unsynced.mp4')   # a trimmed or voice-shifted take keeps its graph in its original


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
