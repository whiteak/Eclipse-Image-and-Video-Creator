"""Media upload, tools and library routes."""

import asyncio
import base64
import binascii
import json
import hashlib
import os
from pathlib import Path
import tempfile
import uuid
from . import assets
from . import spec as specs
from . import schema as contract
from .jobs import JobError, library_view

from .routes_support import _copy_response, library, PREFIX, saved_identity


def register_media(server, ctx):
    routes = server.routes
    body = ctx.body
    contracts = ctx.contracts
    guarded = ctx.guarded
    import_lock = ctx.import_lock
    jobs = ctx.jobs
    port = ctx.port
    problem = ctx.problem
    query_key = ctx.query_key
    reply = ctx.reply
    thumbnails = ctx.thumbnails
    upload_decoders = ctx.upload_decoders
    web = ctx.web

    def publish_media(work, suffix):
        from . import media
        with tempfile.TemporaryDirectory(prefix='.agent-stage-', dir=port.input_root) as temporary:
            stage = Path(temporary)
            target = stage / ('media' + suffix)
            made = work(target) or {}
            info = media.inspect(target)
            folder = 'freevideo/agent/assets/' + uuid.uuid4().hex
            staged = stage.relative_to(port.input_root).as_posix()
            def relocate(value):
                if isinstance(value, str) and value.startswith(staged + '/'):
                    return folder + value[len(staged):]
                if isinstance(value, dict):
                    return {k: relocate(v) for k, v in value.items()}
                if isinstance(value, list):
                    return [relocate(v) for v in value]
                return value
            made = relocate(made)
            for document in stage.glob('*.edit.json'):
                document.write_text(json.dumps(relocate(json.loads(document.read_text(encoding='utf-8')))), encoding='utf-8')
            destination = port.input_path(folder, create=True)
            os.replace(stage, destination)
            relative = folder + '/' + target.name
            info.pop('path', None)
            made.pop('path', None)
            return assets.public(dict(made, **info, file=relative, view=assets.view(relative)))

    @routes.post(PREFIX + '/imports')
    @guarded
    async def import_media(request):
        from . import imports
        value = None if request.content_type == 'multipart/form-data' else await body(request)
        try:
            result, status = await imports.upload(request, value, port.output_root,
                getattr(server, '_freevideo_editor', None), import_lock, upload_decoders)
        except specs.SpecError:
            raise
        except (ValueError, AssertionError):
            imports.invalid('/file', 'a well-formed multipart upload with video or audio content')
        return reply(result, status)

    @routes.get(PREFIX + '/imports')
    @guarded
    async def list_imports(request):
        from . import imports
        return reply(await asyncio.to_thread(imports.listing, port.output_root))

    @routes.post(PREFIX + '/media')
    @guarded
    async def upload(request):
        from ..comfy_assets import media_kind
        from . import media
        with tempfile.TemporaryDirectory(prefix='.agent-upload-', dir=port.input_root) as temporary:
            if request.content_type == 'multipart/form-data':
                reader = await request.multipart()
                part = await reader.next()
                if part is None or part.name != 'file' or not part.filename:
                    raise JobError('invalid_media', 'A file part is required')
                name = part.filename
                contract.validate(contracts['POST', '/media']['body']['properties']['name'], name)
                media_kind(name)
                target = Path(temporary) / ('media' + Path(name).suffix.lower())
                size = 0
                with target.open('xb') as output:
                    while True:
                        chunk = await part.read_chunk(size=256 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > contract.MAX_UPLOAD_BYTES:
                            raise JobError('too_large', 'Upload exceeds limit', limit_bytes=contract.MAX_UPLOAD_BYTES)
                        output.write(chunk)
                if await reader.next() is not None or size == 0:
                    raise JobError('invalid_media', 'Supply one nonempty file')
            else:
                value = await body(request)
                name = value['name']
                media_kind(name)
                try:
                    data = base64.b64decode(value['data_base64'], validate=True)
                except (binascii.Error, ValueError):
                    raise JobError('invalid_media', 'Invalid base64') from None
                if len(data) > contract.MAX_UPLOAD_BYTES:
                    raise JobError('too_large', 'Upload exceeds limit', limit_bytes=contract.MAX_UPLOAD_BYTES)
                if not data:
                    raise JobError('invalid_media', 'Empty file')
                target = Path(temporary) / ('media' + Path(name).suffix.lower())
                target.write_bytes(data)
            async with upload_decoders:
                try:
                    info, suffix = await asyncio.to_thread(media.validate_upload, target)
                except (OSError, ValueError, SyntaxError):
                    raise JobError('invalid_media', 'Media cannot be decoded within the upload limits') from None
            info.pop('path', None)
            def digest():
                with target.open('rb') as stream:
                    return hashlib.file_digest(stream, 'sha256').hexdigest()
            identity = await asyncio.to_thread(digest)
            relative = 'freevideo/agent/assets/' + identity + suffix
            out = port.input_path(relative, create=True)
            os.replace(target, out)
            info['name'] = identity + suffix
            info['original_name'] = name
            if info['kind'] in ('audio', 'video') and info.get('has_audio', info['kind'] == 'audio'):
                try:
                    voice = await asyncio.to_thread(port.voice_window, out, info['seconds'])
                except Exception:  # noqa: BLE001 - the check is advice; an upload never fails for it
                    voice = None
                if voice is not None:
                    info['voice'] = voice
            return reply(dict(**assets.view(relative), **info), 201)

    @routes.get(PREFIX + '/media/{kind}/{file:.+}/file')
    @guarded
    async def media_file(request):
        from ..comfy_assets import media_kind
        kind, relative = request.match_info['kind'], request.match_info['file']
        contract.validate(contract.FILE, relative)
        if kind not in ('input', 'output'):
            raise JobError('not_found', 'No such media kind')
        media_kind(relative)
        def resolve():
            root = port.input_root if kind == 'input' else port.output_root
            path = root / relative
            # Refuse symlinks even if they point back inside the asset root.
            if any(p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)):
                raise JobError('not_found', 'Media is unavailable')
            path = port.input_path(relative) if kind == 'input' else port.output_path(relative)
            if not path.is_file() or not path.stat().st_size:
                raise JobError('not_found', 'Media is unavailable')
            if request.headers.get('Range'):
                try:
                    selected = request.http_range
                    if selected.start is not None and selected.start >= path.stat().st_size:
                        raise ValueError
                except ValueError:
                    raise JobError('invalid_range', 'Invalid byte range') from None
            return path
        path = await asyncio.to_thread(resolve)
        return web.FileResponse(path, headers={'Cache-Control': 'private, no-store',
            'Content-Disposition': 'attachment', 'X-Content-Type-Options': 'nosniff'})

    @routes.post(PREFIX + '/media/inspect')
    @guarded
    async def inspect(request):
        from . import media
        value = await body(request)
        item = specs.media_item(value['source'], '/source')
        def read():
            path = source_path(item)
            info = media.inspect(path)
            view = assets.view(item['file']) if 'file' in item else library_view(port, port.output_relative(path))
            return assets.public(dict(info, **view))
        return reply(await asyncio.to_thread(read))

    def source_path(item):
        if 'file' in item:
            path = port.input_path(item['file'])
            if not path.is_file():
                raise KeyError(item['file'])
            return path
        return jobs.source_video(item)

    @routes.post(PREFIX + '/media/frame')
    @guarded
    async def frame(request):
        value = await body(request)
        item = specs.media_item(value['source'], '/source')
        at = value.get('at', item.get('frame', 'last'))
        source = await asyncio.to_thread(source_path, item)
        made = await asyncio.to_thread(publish_media, lambda out: port.extract_frame(source, out, at), '.png')
        return reply(made, 201)

    @routes.post(PREFIX + '/media/edit')
    @guarded
    async def edit(request):
        value = await body(request)
        item = specs.media_item(value['source'], '/source', image=True)
        target = value.get('target')
        def work(out):
            source = item.get('file')
            if not source:
                extracted = out.with_name('source.png')
                port.extract_frame(jobs.source_video(item), extracted, item['frame'])
                source = extracted.relative_to(port.input_root).as_posix()
            made = port.edit(source, value.get('recipe') or value.get('document'), out,
                             target=tuple(target) if target else None)
            return dict(document=made['doc'])
        return reply(await asyncio.to_thread(publish_media, work, '.png'), 201)

    @routes.post(PREFIX + '/media/contact-sheet')
    @guarded
    async def sheet(request):
        from . import media
        value = await body(request)
        item = specs.media_item(value.get('source'), '/source')
        fields = contracts['POST', '/media/contact-sheet']['body']
        value = contract.defaults(fields, value)
        source = await asyncio.to_thread(source_path, item)
        made = await asyncio.to_thread(publish_media, lambda out: media.contact_sheet(source, out,
            count=value['count'], columns=value['columns']), '.jpg')
        return reply(made, 201)

    @routes.get(PREFIX + '/library')
    @guarded
    async def library_route(request):
        return reply(await asyncio.to_thread(library, port, jobs, limit=int(request[query_key].get('limit', '24')),
                                             before=request[query_key].get('before'), query=request[query_key].get('query'),
                                             project=request[query_key].get('project')))

    @routes.get(PREFIX + '/library/{day}/{run}')
    @guarded
    async def library_item(request):
        def read():
            identity = saved_identity(port, request.match_info['day'], request.match_info['run'])
            try:
                video = port.library_video(identity)
            except (JobError, OSError, ValueError):
                raise JobError('not_found', 'Library item does not exist') from None
            folder = video.parent
            from ..comfy_library import _report
            from ..comfy_assets import output_summary
            report = _report(video)
            summary = output_summary(report, Path(port.output_relative(video)))
            if summary.get('geometry'):
                from .media import saved_geometry
                summary['geometry'] = saved_geometry(video, summary['geometry'])
            prompt = (folder / 'prompt.txt').read_text(encoding='utf-8') if (folder / 'prompt.txt').is_file() else None
            return dict(id=identity, video=library_view(port, port.output_relative(video)), prompt=prompt,
                        seed=report.get('seed'), geometry={k: v for k, v in (summary.get('geometry') or {}).items()
                                                           if k in ('width', 'height', 'frames', 'seconds', 'fps')},
                        sampling_plan=summary.get('sampling_plan'), preview=summary.get('preview'),
                        request_seconds=summary.get('request_seconds'), sample_seconds=summary.get('sample_seconds'))
        return reply(await asyncio.to_thread(read))

    @routes.get(PREFIX + '/library/{day}/{run}/file')
    @guarded
    async def library_file(request):
        from ..comfy_library import video_download
        def read():
            identity = saved_identity(port, request.match_info['day'], request.match_info['run'])
            try:
                path, name, copy = video_download(port.output_root, identity)
            except (OSError, ValueError, TypeError):
                return None
            try:
                if request.headers.get('Range'):
                    try:
                        byte_range = request.http_range
                        size = path.stat().st_size
                        if byte_range.start is not None and byte_range.start >= size:
                            raise ValueError
                    except ValueError:
                        raise JobError('invalid_range', 'Invalid byte range') from None
            except BaseException:
                if copy is not None:
                    copy.unlink(missing_ok=True)
                raise
            return path, name, copy
        value = await asyncio.to_thread(read)
        if value is None:
            return problem('not_found', 'The saved video is unavailable.', 404, details=[], retryable=False,
                           next='GET /freevideo/agent/v1/library and select an existing video ID.')
        path, name, copy = value
        headers = {'Content-Type': 'video/mp4', 'Content-Disposition': 'attachment; filename="%s"' % name,
                   'Cache-Control': 'private, no-store'}
        if copy is None:
            return web.FileResponse(path, headers=headers)
        return _copy_response(web, copy, headers)

    @routes.get(PREFIX + '/library/{day}/{run}/thumbnail')
    @guarded
    async def library_thumbnail(request):
        from ..comfy_library import thumbnail
        identity = await asyncio.to_thread(saved_identity, port, request.match_info['day'], request.match_info['run'])
        async with thumbnails:
            try:
                data = await asyncio.to_thread(thumbnail, port.output_root, identity)
            except Exception:
                return problem('not_found', 'The saved thumbnail is unavailable.', 404, details=[], retryable=False,
                               next='GET /freevideo/agent/v1/library and select an existing video ID.')
        return web.Response(body=data, content_type='image/jpeg', headers={'Cache-Control': 'private, no-store'})
