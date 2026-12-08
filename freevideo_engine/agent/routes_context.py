"""Shared state, authentication and work-session hooks."""

import asyncio
import json
import hashlib
import logging
import os
import secrets
import time
from types import SimpleNamespace
import uuid
from . import spec as specs
from . import schema as contract, errors, access
from .jobs import JobError

from .routes_support import _LOGGER_NAME, ensure_token, PREFIX, TokenUnavailable


def make_context(server, web, proxy_identity, startup_failed, port, jobs, sessions, confirmations):
    tokens = {}
    token_failures = set()
    thumbnails = asyncio.Semaphore(1)
    upload_decoders = asyncio.Semaphore(1)
    import_lock = asyncio.Lock()

    def expected(root=None):
        from ..comfy_bridge import installation_root
        root = installation_root() if root is None else root
        if root in token_failures:
            raise TokenUnavailable()
        if root not in tokens:
            try:
                tokens[root] = ensure_token(root)
            except (OSError, ValueError):
                if os.name != 'nt':
                    raise
                # Do not retry/enable an unsafe Windows token during this server startup.
                token_failures.add(root)
                logging.getLogger(_LOGGER_NAME).warning('%s', TokenUnavailable())
                raise TokenUnavailable() from None
        return tokens[root]

    def prepare_token(root):
        # Startup and public connection help share authentication's Windows cache.
        try:
            return expected(root) if os.name == 'nt' else ensure_token(root)
        except (OSError, ValueError):
            raise TokenUnavailable() from None

    def reply(value, status=200):
        return web.json_response(value, status=status, headers={'Cache-Control': 'no-store'},
                                 dumps=lambda v: json.dumps(v, ensure_ascii=False))

    query_key = web.AppKey('agent_query', dict)
    body_key = web.AppKey('agent_body', dict)
    contracts = contract.contracts()
    page_sessions = {}
    # disconnected_at: when the user disconnected the agent from the page (until its next call that is not a wait);
    # refused_at: when a call last came with a key that is not this installation's (an old one, after a reset).
    connection = dict(connected=False, client=None, via=None, last_seen_at=None, disconnected_at=None, refused_at=None)
    refused_connects = set()

    def note_connect_refusal(code, request):
        # The card only says the address could not be had; the log says why, once per reason and kind of address.
        # The kind, never the name: a computer or network name does not belong in a log that may be sent along.
        import ipaddress
        from urllib.parse import urlsplit
        try:
            host = urlsplit('//' + request.host).hostname or ''
        except ValueError:
            host = ''
        try:
            ipaddress.ip_address(host)
            kind = 'IP address'
        except ValueError:
            kind = 'localhost' if host == 'localhost' else 'name'
        if (code, kind) not in refused_connects:
            refused_connects.add((code, kind))
            logging.getLogger(_LOGGER_NAME).warning('[Eclipse] Agent connection address refused: %s (opened by %s)', code, kind)
    # The conversation in the Autopilot view: the page and the connected agent talk in the agent's latest session.
    chat = dict(client=None, waiting=0, folds={}, told={})
    chat_writes = asyncio.Lock()
    server._freevideo_agent_connection = connection

    def problem(code, message=None, status=None, **details):
        error = errors.build(code, details=details.get('details'), owner=details.get('owner'))
        return reply({'error': error}, errors.ERRORS[error['code']][0] or 500)

    def work_sessions():
        return getattr(server, '_freevideo_agent_sessions', None)

    def guarded(handler):
        async def wrapped(request):
            response = await respond(request)
            try:
                return await session_after(request, response)
            except Exception:
                # The session record is a view of the work; it never fails the work itself.
                logging.getLogger(_LOGGER_NAME).warning('Session record failed', exc_info=True)
                return response

        async def respond(request):
            identity = errors.REQUEST_ID.set('r-' + uuid.uuid4().hex)
            attached = None
            suffix = ''
            try:
                if startup_failed:
                    raise JobError('not_ready', 'Agent startup unavailable')
                suffix = request.match_info.route.resource.canonical
                # ComfyUI serves every route again under /api, and its page calls that copy.
                suffix = suffix[4:] if suffix.startswith('/api/freevideo/agent') else suffix
                suffix = suffix[len(PREFIX):] if suffix.startswith(PREFIX) else suffix
                method = 'GET' if request.method == 'HEAD' else request.method
                definition = contracts.get((method, suffix))
                if definition is None:
                    raise JobError('method_not_allowed' if any(p == suffix for _, p in contracts) else 'not_found', 'No contract')
                access.check(request, local=definition.get('local', False), lan=definition.get('lan', False))
                if definition.get('auth') is False and definition.get('local') and method not in ('GET', 'HEAD'):
                    if proxy_identity.HEADER in request.headers:
                        valid = definition.get('lan') and proxy_identity.check_csrf(request)
                    else:
                        valid = valid_page_session(request)
                elif definition.get('page_cookie'):
                    session = page_sessions.get(request.cookies.get('freevideo_agent_page', ''))
                    valid = session is not None and session[1] >= time.monotonic()
                else:
                    valid = True
                if not valid:
                        raise JobError('page_session_required', 'Page session required')
                header = request.headers.get('Authorization', '')
                given = header[7:].strip() if header[:7].lower() == 'bearer ' else request.headers.get('X-FreeVideo-Agent', '')
                # The editor page may drive a few routes with its page session instead of the token.
                by_page = bool(definition.get('page_ok')) and not given and valid_page_session(request)
                if (definition.get('auth', True) and not by_page) or given:
                    try:
                        token = expected()
                    except (OSError, ValueError):
                        raise JobError('not_ready', 'Installation not ready') from None
                    if not given or not secrets.compare_digest(given.encode('utf-8'), token.encode('utf-8')):
                        if given:
                            connection['refused_at'] = time.time()
                        raise JobError('unauthorized', 'Token missing or incorrect')
                    # A wait after the user disconnected is not a new connection; any other call is.
                    if not (connection['disconnected_at'] is not None and suffix == '/inbox'):
                        connection.update(connected=True, last_seen_at=time.time(), disconnected_at=None)
                    connection['client'] = connection['client'] or request.headers.get('X-FreeVideo-Client', 'HTTP client')[:80]
                    connection['via'] = connection['via'] or 'http'
                    request['agent_client'] = request.headers.get('X-FreeVideo-Client', '')[:80] or 'HTTP client'
                    chat['client'] = request['agent_client']
                if definition.get('path'):
                    contract.validate(definition['path'], dict(request.match_info))
                for key in request.query:
                    if len(request.query.getall(key)) != 1:
                        raise specs.SpecError(contract.diagnostic('/query/' + (contract.pointer(key) if key in definition['query']['properties'] else '<unknown>'), 'supplied once', None))
                try:
                    request[query_key] = contract.query_values(definition['query'], request.query)
                except specs.SpecError as error:
                    error.code = 'invalid_capabilities_query' if suffix == '/capabilities' else 'invalid_wait' if suffix == '/jobs/{id}' else 'invalid_request'
                    raise
                if definition['body'] is not None:
                    if definition.get('multipart') and request.content_type == 'multipart/form-data':
                        pass
                    else:
                        limit = contract.MAX_JSON_UPLOAD_BYTES if suffix in ('/media', '/imports') else contract.MAX_BODY_BYTES
                        value = await read_body(request, limit, definition.get('optional_body', False))
                        try:
                            contract.validate(definition['body'], value)
                        except specs.SpecError as error:
                            error.code = 'invalid_resume' if suffix.endswith('/resume') else 'invalid_request'
                            raise
                        request[body_key] = value
                if request.method == 'HEAD' and suffix.endswith('/events'):
                    if suffix.startswith('/sessions/'):
                        session_caller(request)
                        await asyncio.to_thread(sessions.get, request.match_info['id'])
                    else:
                        await asyncio.to_thread(jobs.get, request.match_info['id'])
                    return web.Response(content_type='text/event-stream', headers={'Cache-Control': 'no-store'})
                attached = await session_before(request, suffix, method, definition)
                return await handler(request)
            except specs.SpecError as error:
                value = errors.validation(error.errors, getattr(error, 'code', 'invalid_request'))
                return reply({'error': value}, getattr(error, 'status', errors.ERRORS[value['code']][0]))
            except JobError as error:
                value = error.view()
                if suffix.endswith('/connect'):
                    note_connect_refusal(error.code, request)
                if value.get('next') and request.match_info.get('id'):
                    value['next'] = value['next'].replace('{id}', request.match_info['id'])
                if error.code == 'too_large':
                    limit = error.details.get('limit_bytes', contract.MAX_UPLOAD_BYTES)
                    location = ({'path': '/file' if request.content_type == 'multipart/form-data' else '/data_base64'}
                                if suffix == '/imports' else {})
                    value.update(message='The upload must be at most %d bytes; a larger payload was received.' % limit,
                                 details=[dict(limit_bytes=limit, **location)], next='Reduce the payload to at most %d bytes and retry.' % limit)
                if error.code == 'busy':
                    entries = (await asyncio.to_thread(jobs.queue_view))['entries']
                    value = errors.build('busy', owner=entries[0]['owner'] if entries else 'ui')
                return reply({'error': value}, getattr(error, 'status', errors.ERRORS[value['code']][0]))
            except KeyError:
                return problem('not_found')
            except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
                return problem('invalid_json')
            except OSError:
                return reply({'error': errors.build('storage_unavailable', stage='submission_unknown' if suffix == '/jobs' else 'request')}, 503)
            except ValueError:
                return problem('invalid_edit' if suffix == '/media/edit' else 'invalid_media' if suffix.startswith('/media') else 'invalid_request')
            except web.HTTPException as error:
                return problem('too_large' if error.status == 413 else 'invalid_request')
            except Exception:
                value = errors.build('internal_error', stage='submission_unknown' if suffix == '/jobs' else 'request')
                logging.exception('[Eclipse] Agent request %s failed', value['request_id'])
                return reply({'error': value}, 500)
            finally:
                for variable, token in attached or ():
                    variable.reset(token)
                errors.REQUEST_ID.reset(identity)
        return wrapped

    # Work sessions (sessions.py): which session a token request belongs to, its step events,
    # the user's stop, and the user's unread words returned with each answer.
    SESSION_FREE = ('/sessions', '/connect')
    REF_KINDS = {'/jobs/': 'job', '/drama/': 'drama', '/projects/': 'project', '/images/': 'image', '/cast/': 'cast'}

    async def session_before(request, suffix, method, definition):
        store = work_sessions()
        client = request.get('agent_client')
        if store is None or client is None or suffix.startswith(SESSION_FREE):
            return None
        write = method not in ('GET', 'HEAD')
        def attach():
            sid = request.headers.get('X-FreeVideo-Session', '').strip()
            if sid:
                store.get(sid)  # not_found for an unknown session
            else:
                # Work belongs to the conversation the agent last heard from; until its next wait it has
                # not learned that the user opened another one.
                told = chat['told'].get(client)
                sid = told if told is not None and store.has(client, told) else (
                    store.current_for(client) or (store.create(client=client)['id'] if write else None))
            if sid is None:
                return None
            request['agent_session'] = sid
            if not write:
                return None
            if store.stopped(sid) and not suffix.endswith('/cancel'):
                raise JobError('stopped_by_user', 'The user stopped this session')
            refs = {}
            for prefix, kind in REF_KINDS.items():
                if suffix.startswith(prefix) and 'id' in request.match_info:
                    refs[kind] = request.match_info['id']
            tool = request.headers.get('X-FreeVideo-Tool', '')[:80] or None
            step = dict(type='step', tool=tool or method + ' ' + suffix, summary=definition.get('summary') or suffix,
                        state='started', refs=refs, thumbs=[])
            request['agent_step'] = store.append(sid, step, by='agent', client=client)
            return sid
        sid = await asyncio.to_thread(attach)
        if sid is None:
            return None
        # A confirmation approves exactly this operation; a new idempotency ref is the same operation.
        value = request.get(body_key)
        value = {k: v for k, v in value.items() if k != 'ref'} if isinstance(value, dict) else value
        digest = hashlib.sha256(json.dumps([method, suffix, dict(request.match_info), value], sort_keys=True,
                                           separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()
        return (errors.SESSION, errors.SESSION.set(sid)), (errors.CONFIRM, errors.CONFIRM.set(digest))

    def response_refs(value):
        refs = {}
        if not isinstance(value, dict):
            return refs
        job = value.get('job') if isinstance(value.get('job'), dict) else value if str(value.get('id', '')).startswith('j') else None
        if job and isinstance(job.get('id'), str):
            refs['job'] = job['id']
        for key in ('drama', 'project', 'image'):
            if isinstance(value.get(key), str):
                refs[key] = value[key]
        identity = value.get('id')
        if isinstance(identity, str):
            if identity.startswith('d') and 'shots' in value:
                refs['drama'] = identity
            elif identity.startswith('c') and value.get('kind') in ('character', 'setting', 'prop', 'image'):
                refs['cast'] = identity
        return refs

    async def session_after(request, response):
        store = work_sessions()
        sid = request.get('agent_session')
        if store is None or sid is None or not isinstance(response, web.Response) or response.content_type != 'application/json':
            return response
        value = json.loads(response.body) if response.body else None
        step = request.get('agent_step')
        if step is not None:
            failed = response.status >= 400
            refs = dict(step['refs'], **response_refs(value))
            done = dict(type='step', id=step['id'], tool=step['tool'], summary=step['summary'],
                        state='failed' if failed else 'done', refs=refs, thumbs=[])
            if failed and isinstance(value, dict) and isinstance(value.get('error'), dict):
                done['error'] = value['error'].get('code')
            await asyncio.to_thread(store.append, sid, done, by='agent', client=request['agent_client'])
        unread = await asyncio.to_thread(store.unread, sid, request['agent_client']) if isinstance(value, dict) else []
        headers = {'X-FreeVideo-Session': sid}
        if unread:
            value = dict(value, inbox=unread[-20:])
            headers['X-FreeVideo-Inbox'] = str(len(unread))
            fresh = reply(value, response.status)
            for key, item in response.headers.items():
                if key.lower() not in ('content-length', 'content-type'):
                    fresh.headers[key] = item
            response = fresh
        response.headers.update(headers)
        return response

    async def read_body(request, limit, optional=False):
        if optional and not request.can_read_body:
            return {}
        if request.content_type != 'application/json':
            raise JobError('unsupported_media_type', 'JSON required')
        data = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            data.extend(chunk)
            if len(data) > limit:
                raise JobError('too_large', 'Body exceeds limit', limit_bytes=limit)
        text = data.decode('utf-8')
        value = json.loads(text, parse_constant=lambda _: (_ for _ in ()).throw(json.JSONDecodeError('Nonfinite JSON', '', 0)))
        if '\\u' in text:
            # An escape may spell half of a character pair. No file or page can hold that text, and the
            # script runtime behind the editing rules ends the whole program on it.
            try:
                json.dumps(value, ensure_ascii=False).encode('utf-8')
            except UnicodeEncodeError:
                row = contract.diagnostic('/', 'text made of whole characters', None)
                row.update(got='half of a character pair', next='Send whole characters and retry.',
                           message='The body holds half of a character pair (a lone \\ud800 to \\udfff escape); '
                                   'no text can be stored that way.')
                raise specs.SpecError(row) from None
        return value

    async def body(request, **ignored):
        return request[body_key]

    def valid_page_session(request):
        page = page_sessions.get(request.cookies.get('freevideo_agent_page', ''))
        csrf = request.headers.get('X-FreeVideo-CSRF', '')
        return (page is not None and page[1] >= time.monotonic() and bool(csrf)
                and secrets.compare_digest(csrf.encode(), page[0].encode()))

    def session_caller(request):
        """guarded verifies supplied tokens; otherwise require a local page and CSRF."""
        header = request.headers.get('Authorization', '')
        given = header[7:].strip() if header[:7].lower() == 'bearer ' else request.headers.get('X-FreeVideo-Agent', '')
        if given:
            return 'agent'
        if valid_page_session(request):
            access.check(request, local=True)
            return 'user'
        raise JobError('unauthorized', 'Token or valid page session required')

    def session_client(request, by):
        return (request.headers.get('X-FreeVideo-Client', '')[:80] or None) if by == 'agent' else None

    def agent_path(path):
        path = path[4:] if path.startswith('/api/') else path
        return path == '/freevideo/agent' or path.startswith('/freevideo/agent/')

    async def no_cross_site_headers(request, response):
        if agent_path(request.path) or request.path in ('/freevideo/lan', '/api/freevideo/lan', '/freevideo/language',
                                                         '/api/freevideo/language'):
            for key in list(response.headers):
                if key.lower().startswith('access-control-'):
                    del response.headers[key]
    if getattr(server, 'app', None) is not None:
        server.app.on_response_prepare.append(no_cross_site_headers)

        @web.middleware
        async def unregistered(request, handler):
            if agent_path(request.path):
                exception = request.match_info.http_exception
                if exception is not None:
                    return problem('method_not_allowed' if exception.status == 405 else 'not_found')
            return await handler(request)
        server.app.middlewares.append(unregistered)
    return SimpleNamespace(
        body=body,
        body_key=body_key,
        chat=chat,
        chat_writes=chat_writes,
        confirmations=confirmations,
        connection=connection,
        contracts=contracts,
        guarded=guarded,
        import_lock=import_lock,
        jobs=jobs,
        note_connect_refusal=note_connect_refusal,
        page_sessions=page_sessions,
        port=port,
        prepare_token=prepare_token,
        problem=problem,
        proxy_identity=proxy_identity,
        query_key=query_key,
        read_body=read_body,
        reply=reply,
        session_caller=session_caller,
        session_client=session_client,
        sessions=sessions,
        thumbnails=thumbnails,
        token_failures=token_failures,
        tokens=tokens,
        upload_decoders=upload_decoders,
        valid_page_session=valid_page_session,
        web=web,
        work_sessions=work_sessions,
    )
