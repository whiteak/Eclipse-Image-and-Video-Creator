"""Work sessions and confirmation routes."""

import asyncio
import json
from inspect import isawaitable
from . import spec as specs
from . import schema as contract
from .jobs import JobError

from .routes_support import MOVED, PREFIX


def register_sessions(server, ctx):
    routes = server.routes
    body = ctx.body
    chat_attachments = ctx.chat_attachments
    chat_text = ctx.chat_text
    confirmations = ctx.confirmations
    guarded = ctx.guarded
    query_key = ctx.query_key
    reply = ctx.reply
    session_caller = ctx.session_caller
    session_client = ctx.session_client
    sessions = ctx.sessions
    web = ctx.web

    @routes.post(PREFIX + '/sessions')
    @guarded
    async def session_create(request):
        by = session_caller(request)
        value = await body(request)
        return reply(await asyncio.to_thread(sessions.create, title=value.get('title'),
            client=session_client(request, by), by=by), 201)

    @routes.get(PREFIX + '/sessions')
    @guarded
    async def session_list(request):
        session_caller(request)
        return reply(await asyncio.to_thread(sessions.list, **request[query_key]))

    @routes.get(PREFIX + '/sessions/{id}')
    @guarded
    async def session_get(request):
        session_caller(request)
        return reply(await asyncio.to_thread(sessions.get, request.match_info['id']))

    # No route options: ComfyUI copies every route under /api as route(method, path)(handler) and
    # cannot pass them on. HEAD is answered by guarded without opening the stream.
    @routes.get(PREFIX + '/sessions/{id}/events')
    @guarded
    async def session_events(request):
        session_caller(request)
        sid = request.match_info['id']
        query = request[query_key]
        after, limit = query['after'], query['limit']
        await asyncio.to_thread(sessions.get, sid)
        if 'text/event-stream' not in request.headers.get('Accept', '').lower():
            if query['wait']:
                rows = (await sessions.wait(sid, after=after, seconds=query['wait']))[:limit]
            else:
                rows = await asyncio.to_thread(sessions.events, sid, after=after, limit=limit)
            meta = await asyncio.to_thread(sessions.get, sid)
            return reply(dict(events=rows, last_seq=meta['last_seq'], stopped=meta['stopped']))
        cursor = request.headers.get('Last-Event-ID')
        if cursor is not None:
            if len(request.headers.getall('Last-Event-ID')) != 1 or not cursor.isascii() or not cursor.isdecimal():
                raise specs.SpecError(contract.diagnostic('/headers/Last-Event-ID', 'a nonnegative integer', None))
            after = int(cursor)
        stream = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store'})
        async def disconnected():
            while request.transport is not None and not request.transport.is_closing():
                await asyncio.sleep(.25)
        disconnect = asyncio.create_task(disconnected())
        pending = None
        try:
            await stream.prepare(request)
            while request.transport is not None and not request.transport.is_closing():
                pending = asyncio.create_task(sessions.wait(sid, after=after, seconds=15))
                ready, _ = await asyncio.wait((disconnect, pending), return_when=asyncio.FIRST_COMPLETED)
                if disconnect in ready:
                    break
                rows = pending.result()
                if not rows:
                    await stream.write(b': keepalive\n\n')
                    continue
                for row in rows:
                    payload = json.dumps(row, ensure_ascii=False, separators=(',', ':'))
                    await stream.write(('id: %d\nevent: %s\ndata: %s\n\n' %
                                        (row['seq'], row['type'], payload)).encode('utf-8'))
                    after = row['seq']
        except (ConnectionError, asyncio.CancelledError):
            pass
        except JobError as error:
            if error.code != 'not_found':
                raise  # A deleted conversation ends its stream; the next request for it says it is gone.
        finally:
            tasks = [task for task in (disconnect, pending) if task is not None]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return stream

    async def stop_session(sid):
        row = await asyncio.to_thread(sessions.append, sid, dict(type='control', action='stopped'), by='user')
        for callback in tuple(sessions.on_stop):
            result = callback(sid)
            if isawaitable(result):
                await result
        return row

    @routes.post(PREFIX + '/sessions/{id}/events')
    @guarded
    async def session_post(request):
        by = session_caller(request)
        sid = request.match_info['id']
        value = await body(request)
        if value['type'] == 'step' or value['type'] == 'confirm' and (by != 'user' or value['state'] == 'asked'):
            raise JobError('forbidden', 'This event is written by the server or user only')
        if value['type'] == 'control' and value['action'] != 'renamed':
            if by != 'user':
                raise JobError('forbidden', 'Only the page user may stop or continue')
            if value['action'] == 'stopped':
                return reply(await stop_session(sid), 201)
        if by == 'agent' and value['type'] in ('message', 'plan') and sessions.abandoned(sid):
            raise JobError('turn_abandoned', 'The user gave up on this turn')
        if by == 'agent' and value['type'] == 'message' and isinstance(value.get('text'), str):
            value['text'] = chat_text(value['text'])
        client = session_client(request, by)
        def write():
            if value.get('attachments'):
                value['attachments'] = chat_attachments(value['attachments'])
            row = sessions.append(sid, value, by=by, client=client)
            here = sessions.current_for(client) if client and value['type'] == 'message' else None
            if here not in (None, sid):
                # Said where the user no longer looks: the answer itself tells the agent where to say it.
                row['next'] = MOVED % here
            return row
        return reply(await asyncio.to_thread(write), 201)

    @routes.get(PREFIX + '/confirmations')
    @guarded
    async def confirmations_get(request):
        session_caller(request)
        return reply(await asyncio.to_thread(confirmations.settings))

    @routes.put(PREFIX + '/confirmations')
    @guarded
    async def confirmations_put(request):
        if session_caller(request) != 'user':
            raise JobError('forbidden', 'Only the page user may change confirmations')
        return reply(await asyncio.to_thread(confirmations.update, await body(request)))

    @routes.post(PREFIX + '/sessions/{id}/stop')
    @guarded
    async def session_stop(request):
        if session_caller(request) != 'user':
            raise JobError('forbidden', 'Only the page user may stop')
        return reply(await stop_session(request.match_info['id']))

    @routes.post(PREFIX + '/sessions/{id}/resume')
    @guarded
    async def session_resume(request):
        if session_caller(request) != 'user':
            raise JobError('forbidden', 'Only the page user may continue')
        return reply(await asyncio.to_thread(sessions.append, request.match_info['id'],
            dict(type='control', action='resumed'), by='user'))

    @routes.post(PREFIX + '/sessions/{id}/stage')
    @guarded
    async def session_stage(request):
        if session_caller(request) == 'user':
            raise JobError('forbidden', 'Only the agent reports a stage')
        sid, value = request.match_info['id'], await body(request)
        def write():
            if sessions.abandoned(sid):
                raise JobError('turn_abandoned', 'The user gave up on this turn')
            sessions.report_stage(sid, value['stage'])
            return dict(stage=value['stage'])
        return reply(await asyncio.to_thread(write))
