"""Projects, images, white-model and editor routes."""

import asyncio
import logging
from pathlib import Path
import secrets
import tempfile
import time
from . import schema as contract
from .jobs import JobError
from .whitebox import MAX_VIDEO_BYTES as MAX_WHITEBOX_VIDEO
from . import whitebox_pick
from .whitebox_presets import PRESETS, preset as whitebox_preset

from .routes_support import _LOGGER_NAME, JOB_OPERATIONS, PREFIX, WHITEBOX_ASK_SECONDS


def register_studio(server, ctx):
    routes = server.routes
    body = ctx.body
    chat = ctx.chat
    guarded = ctx.guarded
    jobs = ctx.jobs
    port = ctx.port
    problem = ctx.problem
    query_key = ctx.query_key
    reply = ctx.reply
    thumbnails = ctx.thumbnails
    upload_decoders = ctx.upload_decoders
    web = ctx.web
    work_sessions = ctx.work_sessions

    def project_view(value):
        from urllib.parse import urlencode, urlsplit, parse_qs

        def address(key, file):
            return PREFIX + '/editor/sources/content?' + urlencode(dict(key=key, file=file))

        for key, info in value.get('sources', {}).items():
            for field in ('video', 'audio', 'thumbnail'):
                if info.get(field):
                    info[field] = address(key, 'thumbnail' if field == 'thumbnail' else 'preview')
        for item in value.get('items', []):
            if not item.get('thumbnail'):
                continue
            parsed = urlsplit(item['thumbnail'])
            query = parse_qs(parsed.query)
            key = query.get('key', [None])[0]
            if parsed.path == '/freevideo/library/thumbnail':
                key = 'work:' + query['id'][0]
            elif parsed.path == '/freevideo/editor/media':
                key = 'import:' + query['id'][0]
            item['thumbnail'] = address(key, 'thumbnail') if key else None
        return value

    def project_handler(operation):
        async def handler(request):
            projects = jobs.projects
            identity = request.match_info.get('id')
            if operation in ('list', 'get'):
                args = [identity] if operation == 'get' else []
                return reply(project_view(await asyncio.to_thread(getattr(projects, operation), *args)))
            value = dict(await body(request))
            ref = value.pop('ref', None)
            key = request.headers.get('Idempotency-Key')
            if key is not None:
                contract.validate(contract.REF, key)
            if key and ref and key != ref:
                raise JobError('idempotency_conflict', 'Conflicting keys')
            args = [] if operation == 'create' else [identity]
            extra = dict(client=request.headers.get('X-FreeVideo-Client', '')[:80] or None)
            if operation in JOB_OPERATIONS:
                extra['jobs'] = jobs
            if operation == 'generate':
                def capability(size):
                    try:
                        return port.capability_snapshot({'width': str(size['width']), 'height': str(size['height'])})
                    except (ValueError, KeyError, TypeError):
                        return None
                extra['capability'] = capability
            result = await asyncio.to_thread(getattr(projects, operation), *args, value, ref=key or ref, **extra)
            if operation in JOB_OPERATIONS:
                await jobs.tick()
            return reply(result, 201 if operation == 'create' or operation in JOB_OPERATIONS else 200)
        return guarded(handler)

    for operation, (method, suffix, _) in contract.PROJECT_OPERATIONS.items():
        getattr(routes, method.lower())(PREFIX + suffix)(project_handler(operation))

    def image_handler(operation):
        async def handler(request):
            images = jobs.images
            identity = request.match_info.get('id')
            if operation == 'get':
                return reply(await asyncio.to_thread(images.get, identity))
            value = dict(await body(request))
            ref = value.pop('ref', None)
            key = request.headers.get('Idempotency-Key')
            if key is not None:
                contract.validate(contract.REF, key)
            if key and ref and key != ref:
                raise JobError('idempotency_conflict', 'Conflicting keys')
            args = [] if operation == 'create' else [identity]
            extra = dict(client=request.headers.get('X-FreeVideo-Client', '')[:80] or None)
            if operation == 'render':
                extra['jobs'] = jobs
            result = await asyncio.to_thread(getattr(images, operation), *args, value, ref=key or ref, **extra)
            if operation == 'render':
                await jobs.tick()
            return reply(result, 201 if operation in ('create', 'render') else 200)
        return guarded(handler)

    for operation, (method, suffix, _) in contract.IMAGE_OPERATIONS.items():
        getattr(routes, method.lower())(PREFIX + suffix)(image_handler(operation))

    def whitebox_handler(operation):
        async def handler(request):
            scenes = jobs.whitebox
            if operation == 'get':
                deadline = time.monotonic() + request[query_key].get('wait', 0)
                while True:
                    view = await asyncio.to_thread(scenes.read, request.match_info['id'])
                    if view['status'] in ('ready', 'failed') or time.monotonic() >= deadline:
                        return reply(view)
                    await asyncio.sleep(.5)
            value = await body(request)
            if not scenes.page_open():
                raise JobError('page_required', 'No Eclipse page is open to render the scene')
            return reply(await asyncio.to_thread(scenes.create, value['code'], value.get('summary'),
                                                 request.get('agent_session')), 201)
        return guarded(handler)

    for operation, (method, suffix, _) in contract.WHITEBOX_OPERATIONS.items():
        getattr(routes, method.lower())(PREFIX + suffix)(whitebox_handler(operation))

    # The page renders scenes: it asks for work, then sends back the video or the reason it failed.
    def whitebox_confirm(notice):
        store = work_sessions()
        if not notice or store is None:
            return
        try:
            store.append(notice['session'], dict(type='confirm', id='cf' + secrets.token_hex(5), state='asked',
                         question=notice['question'], whitebox=dict(work=notice['work'], seconds=notice['seconds'],
                                                                      summary=notice['summary'])), by='builtin')
        except Exception:
            logging.getLogger(_LOGGER_NAME).warning('White-model confirmation failed', exc_info=True)

    @routes.get('/freevideo/agent/whitebox/next')
    @guarded
    async def whitebox_next(request):
        return reply(dict(scene=await asyncio.to_thread(jobs.whitebox.claim)))

    @routes.get('/freevideo/agent/whitebox/presets')
    @guarded
    async def whitebox_presets(request):
        return reply(dict(presets=[{k: row[k] for k in ('id', 'name', 'shot', 'prompt')} for row in PRESETS]))

    def whitebox_ask(question, system, answer_format, max_tokens):
        """One question to the local prompt model; a refusal, a timeout or a lost job is an OSError for pick()."""
        try:
            key = port.vlm_start('ask', dict(questions=[dict(text=question, images=[])], format=answer_format,
                                              max_tokens=max_tokens, system=system))
        except JobError as error:
            raise OSError(error.code) from None
        deadline = time.monotonic() + WHITEBOX_ASK_SECONDS
        while True:
            try:
                state = port.vlm_status(key)
            except (ValueError, JobError):
                raise OSError('lost') from None
            phase = state.get('phase')
            if phase == 'complete':
                answers = state.get('answers') or []
                if len(answers) != 1 or not isinstance(answers[0], dict):
                    raise OSError('invalid_output')
                return answers[0]
            if phase not in ('starting', 'loading', 'rewriting', 'answering', 'finishing', 'cancelling'):
                raise OSError(str(state.get('error') or phase))
            if time.monotonic() > deadline:
                port.vlm_cancel(key)
                raise TimeoutError('timeout')
            time.sleep(.5)

    @routes.post('/freevideo/agent/whitebox/try')
    @guarded
    async def whitebox_try(request):
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        value = await body(request)
        if not isinstance(value, dict):
            raise JobError('invalid_request', 'Send a JSON object')
        sid = value.get('session')
        if sid is not None:
            store = work_sessions()
            if store is None or not isinstance(sid, str) or not store.has(chat['client'], sid):
                raise JobError('not_found', 'No such conversation')
        shot = value.get('shot')
        if (shot is None) == (value.get('preset') is None):
            raise JobError('invalid_request', 'Send either a preset or a shot')
        if shot is not None:
            # The built-in AI picks a ready-made scene for the shot; when none fits, the video is made as usual.
            picked = await asyncio.to_thread(whitebox_pick.pick, shot, whitebox_ask)
            if picked['code'] is None:
                return reply(dict(scene=None, reason=picked['reason']))
            row = whitebox_preset(picked['params']['template'])
            code = picked['code']
        else:
            row = whitebox_preset(value.get('preset'))
            if row is None:
                raise JobError('not_found', 'No such ready-made scene')
            shot, code = row['shot'], row['code']
        # The conversation gets the confirmation card once the page has rendered the scene.
        notice = dict(question=row['prompt'], summary=row['name']) if sid is not None else None
        scene = await asyncio.to_thread(jobs.whitebox.create, code, shot, sid, notice)
        return reply(dict(scene, preset=row['id'], name=row['name'], prompt=row['prompt']), 201)

    @routes.post('/freevideo/agent/whitebox/{id}/video')
    @guarded
    async def whitebox_video(request):
        scenes = jobs.whitebox
        with tempfile.TemporaryDirectory(prefix='.whitebox-', dir=port.input_root) as temporary:
            target = Path(temporary) / 'scene.mp4'
            size = 0
            with target.open('xb') as output:
                async for chunk in request.content.iter_chunked(256 * 1024):
                    size += len(chunk)
                    if size > MAX_WHITEBOX_VIDEO:
                        raise JobError('too_large', 'Upload exceeds limit', limit_bytes=MAX_WHITEBOX_VIDEO)
                    output.write(chunk)
            if not size:
                raise JobError('invalid_media', 'Supply the rendered video')
            async with upload_decoders:
                scene = await asyncio.to_thread(scenes.finish, request.match_info['id'], target)
            await asyncio.to_thread(whitebox_confirm, scenes.take_notice(scene['id']))
            return reply(scene)

    @routes.post('/freevideo/agent/whitebox/{id}/failed')
    @guarded
    async def whitebox_failed(request):
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        value = await body(request)
        message = value.get('message') if isinstance(value, dict) else None
        return reply(await asyncio.to_thread(jobs.whitebox.fail, request.match_info['id'], message))

    @routes.get(PREFIX + '/editor/sources/content')
    @guarded
    async def editor_source_content(request):
        from .. import comfy_editor
        query = request[query_key]
        def resolve():
            try:
                path = (comfy_editor.thumbnail if query['file'] == 'thumbnail' else comfy_editor.media_path)(
                    jobs.projects.root, query['key'])
                if not path.is_file() or not path.stat().st_size:
                    raise FileNotFoundError
            except (OSError, ValueError, IndexError):
                raise JobError('source_missing', 'The project source is unavailable.') from None
            if request.headers.get('Range'):
                try:
                    selected = request.http_range
                    if selected.start is not None and selected.start >= path.stat().st_size:
                        raise ValueError
                except ValueError:
                    raise JobError('invalid_range', 'Invalid byte range') from None
            return path
        if query['file'] == 'thumbnail':
            async with thumbnails:
                path = await asyncio.to_thread(resolve)
        else:
            path = await asyncio.to_thread(resolve)
        kind = 'image/jpeg' if query['file'] == 'thumbnail' else 'audio/mp4' if path.suffix == '.m4a' else 'video/mp4'
        return web.FileResponse(path, headers={'Content-Type': kind, 'Cache-Control': 'private, no-store',
            'Content-Disposition': 'attachment', 'X-Content-Type-Options': 'nosniff'})
