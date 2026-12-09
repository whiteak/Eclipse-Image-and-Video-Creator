"""The phone review page: /freevideo/review, a small page of its own (web/review_page.js) with each film's shots, what the
checks said, and buttons to keep a shot or film it again. On a phone it opens through phone access like every other page
(same link, then /freevideo/review); nothing here is reachable without that sign-in."""
from pathlib import Path

PATH = '/freevideo/review'


def page(folder):
    """The page as HTML; `folder` is the name ComfyUI serves this extension's web files under."""
    from urllib.parse import quote
    base = '/extensions/%s/' % quote(folder)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<meta name="referrer" content="same-origin"><title>Eclipse review</title></head>'
            '<body><div id="eclipse-review"></div><script type="module" src="%sreview_page.js"></script></body></html>' % base)


def folder(served=None, here=None):
    """The name ComfyUI serves this extension's web files under: the custom node folder's name as ComfyUI sees it, which
    is not this checkout's own name when the folder is a link to it."""
    web = (here or Path(__file__).resolve().parents[1]) / 'web'
    if served is None:
        try:
            import nodes
            served = nodes.EXTENSION_WEB_DIRS
        except Exception:
            served = {}
    for name, path in served.items():
        try:
            if Path(path).resolve() == web.resolve():
                return name
        except OSError:
            continue
    return web.parent.name


def register():
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_review_page', False):
        return
    server._eclipse_review_page = True
    @server.routes.get(PATH)
    async def review(request):
        return web.Response(text=page(folder()), content_type='text/html', charset='utf-8', headers={'Cache-Control': 'no-store'})
