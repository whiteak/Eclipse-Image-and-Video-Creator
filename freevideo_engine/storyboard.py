"""Storyboard for pasted films (fork addition): the page draws a start picture for each shot (and an end picture where
something changes) with the picture model, the user approves or redoes them, and each shot then starts from its
picture (drama shot "first" and "last"). Tests on 29 Nov 2026: with a start picture the action is staged right every
time (a door opens, nobody grabs the wrong handle); with an end picture the shot ends on it.

These routes only move files: the picture model reads references from input/freevideo-image/, and a film reads its
frames from the input folder.
"""
import json
import shutil
from pathlib import Path

PHOTO_LABELS = ('face', 'front', 'other')     # the card photos given to the picture model, in this order
FOLDER = 'freevideo-image'                    # where the picture model may read references from
KEPT = 'freevideo/storyboard'                 # approved pictures, read by the film


def card_photos(output_root, input_root, card_ids):
    """{card id: {"name", "photos": [input names the picture model can read]}} for character cards."""
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    root = Path(input_root).resolve()
    (root / FOLDER).mkdir(parents=True, exist_ok=True)
    result = {}
    for identity in card_ids:
        if not isinstance(identity, str) or not identity.isalnum():
            raise ValueError('Unknown card: %s' % identity)
        card = json.loads((store / (identity + '.json')).read_text(encoding='utf-8'))['card']
        by_label = {}
        for image in card.get('images') or ():
            name = ((image or {}).get('media') or {}).get('file')
            if isinstance(name, str):
                by_label.setdefault(image.get('label'), name)
        # The outfit a cast member wears in their films (LoRA Studio's first frames) beats the card's front photo,
        # which may show other clothes.
        from .lora_studio.cast_loras import read_links
        frames = (read_links(root).get(identity) or {}).get('first_frames') or {}
        outfit = frames.get('waist') or frames.get('default')
        if outfit:
            by_label['front'] = outfit
        photos = []
        for label in PHOTO_LABELS:
            name = by_label.get(label)
            source = (root / name).resolve() if name else None
            if source is None or not source.is_relative_to(root) or not source.is_file():
                continue
            target = root / FOLDER / ('cast-%s-%s%s' % (identity, label, source.suffix.lower()))
            shutil.copyfile(source, target)   # small files, and the card or its outfit picture may have changed
            photos.append('%s/%s' % (FOLDER, target.name))
        result[identity] = dict(name=card.get('name') or identity, photos=photos)
    return result


def keep(output_root, input_root, file):
    """Copies a picture the picture model made (output/freevideo-image/...) into the input folder for the film, and
    into freevideo-image/ so an end picture can use it as a reference; returns both input names."""
    root = Path(output_root).resolve()
    source = (root / str(file)).resolve()
    if not source.is_relative_to(root / FOLDER) or not source.is_file():
        raise ValueError('Unknown picture: %s' % file)
    inputs = Path(input_root).resolve()
    kept = inputs / KEPT / source.name
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, kept)
    reference = inputs / FOLDER / ('storyboard-' + source.name)
    shutil.copyfile(source, reference)
    return dict(frame='%s/%s' % (KEPT, source.name), reference='%s/%s' % (FOLDER, reference.name))


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_storyboard', False):
        return
    server._freevideo_storyboard = True

    def guarded(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.post('/freevideo/storyboard/cast')
    async def cast_route(request):
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(card_photos, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             list(body.get('cards') or []))
        except (ValueError, TypeError, KeyError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/keep')
    async def keep_route(request):
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(keep, folder_paths.get_output_directory(), folder_paths.get_input_directory(), body.get('file'))
        except (ValueError, TypeError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
