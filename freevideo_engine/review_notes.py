"""Review notes (fork addition, plan 5.5): notes pinned to a time on a take, kept beside it in video.notes.json, that
become a retake: a new seed with each note's fix ("keep her dress black") added to the prompt. The retakes made from
the notes are listed with them, so the next review checks the same points.
"""
import json
import time
from pathlib import Path

LIMIT, TEXT = 50, 300


def notes_path(output_root, identity):
    from .report_card import take_folder
    return take_folder(output_root, identity) / 'video.notes.json'   # video.* so deleting the take removes it


def read(output_root, identity):
    path = notes_path(output_root, identity)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    return dict(notes=data.get('notes') or [], retakes=data.get('retakes') or [])


def clean(notes):
    if not isinstance(notes, list) or len(notes) > LIMIT:
        raise ValueError('notes must be a list of at most %d' % LIMIT)
    kept = []
    for note in notes:
        if not isinstance(note, dict):
            raise ValueError('each note is an object')
        at, text, fix = note.get('t'), str(note.get('text') or '').strip()[:TEXT], str(note.get('fix') or '').strip()[:TEXT]
        if not isinstance(at, (int, float)) or isinstance(at, bool) or not 0 <= at < 3600:
            raise ValueError('each note needs a time in seconds')
        if text or fix:
            kept.append(dict(t=round(float(at), 2), text=text, fix=fix))
    return sorted(kept, key=lambda n: n['t'])


def write(output_root, identity, data):
    path = notes_path(output_root, identity)
    part = path.with_name(path.name + '.part')
    part.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
    part.replace(path)
    return data


def save(output_root, identity, notes):
    data = read(output_root, identity)
    data['notes'] = clean(notes)
    return write(output_root, identity, data)


def retake(url, output_root, input_root, identity):
    from .remake import remake
    data = read(output_root, identity)
    fixes = [n['fix'] for n in data['notes'] if n.get('fix')]
    if not data['notes']:
        raise ValueError('Add a note first')
    result = remake(url, output_root, input_root, identity, 'new', fixes)
    data['retakes'].append(dict(result, at=time.strftime('%Y-%m-%d %H:%M'), fixes=fixes))
    write(output_root, identity, data)
    return dict(result, fixes=fixes)


def register():
    from aiohttp import web
    import asyncio
    import urllib.error
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_review_notes', False):
        return
    server._freevideo_review_notes = True

    def guarded(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/notes')
    async def get_notes(request):
        try:
            data = await asyncio.to_thread(read, folder_paths.get_output_directory(), request.query.get('id'))
        except (ValueError, TypeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(data, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/notes')
    async def save_notes(request):
        guarded(request)
        try:
            body = await request.json()
            data = await asyncio.to_thread(save, folder_paths.get_output_directory(), body.get('id'), body.get('notes'))
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except OSError as error:
            return web.json_response(dict(error='Could not save the notes: %s' % error), status=409)
        return web.json_response(data, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/notes/retake')
    async def retake_route(request):
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(retake, 'http://127.0.0.1:%d' % server.port, folder_paths.get_output_directory(),
                                             folder_paths.get_input_directory(), body.get('id'))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        except (OSError, urllib.error.URLError) as error:
            return web.json_response(dict(error='Could not queue the retake: %s' % error), status=409)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
