"""Fork additions' running work for the top bar's Tasks list (plan 5.3): Report Card checks, ensemble shots, brand
finishes, export packs and LoRA training, beside the generations the page already lists.

    with track('check', 'Report Card: 2026-11-28/abc') as progress:
        ...; progress(.5)
Sources that keep their own state (LoRA training) add a provider: a callable returning a row or None.
"""
import contextlib
import threading
import time
import uuid

_lock = threading.Lock()
_rows = {}
_providers = []


@contextlib.contextmanager
def track(kind, text):
    identity = uuid.uuid4().hex[:12]
    row = dict(id=identity, kind=kind, text=text[:120], started=time.time(), fraction=None)
    with _lock:
        _rows[identity] = row

    def progress(fraction):
        row['fraction'] = max(0., min(1., float(fraction)))
    try:
        yield progress
    finally:
        with _lock:
            _rows.pop(identity, None)


def provide(source):
    with _lock:
        _providers.append(source)


def rows():
    with _lock:
        found = [dict(row) for row in _rows.values()]
        providers = list(_providers)
    for source in providers:
        try:
            row = source()
        except Exception:   # a source that cannot answer is left out, never breaks the list
            row = None
        if row:
            found.append(row)
    return sorted(found, key=lambda row: row.get('started') or 0)


def register():
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_activity', False):
        return
    server._freevideo_activity = True

    @server.routes.get('/freevideo/activity')
    async def activity(request):
        return web.json_response(dict(tasks=rows()), headers={'Cache-Control': 'no-store'})
