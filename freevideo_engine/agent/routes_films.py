"""Inbox, queue, films and cast routes."""

import asyncio
import base64
import time
from . import schema as contract
from .jobs import ACTIVE, JobError

from .routes_support import (
    BEFORE_LINES, BEFORE_TEXT, DISCONNECTED, KEEP_WAITING, MOVED, MOVED_BACK, MOVED_NEW, PREFIX, RESUMED,
    WHITEBOX_PENDING,
)


def register_films(server, ctx):
    routes = server.routes
    body = ctx.body
    chat = ctx.chat
    connection = ctx.connection
    guarded = ctx.guarded
    jobs = ctx.jobs
    port = ctx.port
    query_key = ctx.query_key
    reply = ctx.reply
    work_sessions = ctx.work_sessions

    @routes.get(PREFIX + '/inbox')
    @guarded
    async def inbox(request):
        # The hook already attached this request to the caller's session; answer with its unread user words.
        store, sid = work_sessions(), request.get('agent_session')
        client = request['agent_client']
        if store is not None and sid is None:
            # An agent that only listens has no session yet: give it one, so the page can speak into it.
            sid = await asyncio.to_thread(lambda: store.current_for(client) or store.create(client=client)['id'])
            request['agent_session'] = sid
        # Without a session of its own choosing, the agent listens wherever its user is.
        follow = store is not None and not request.headers.get('X-FreeVideo-Session', '').strip()
        dropped = lambda: connection['disconnected_at'] is not None
        def let_go():
            return reply(dict(session=sid, inbox=[], disconnected=True, next=DISCONNECTED))
        if dropped():
            # Waited out as asked, so an agent that keeps calling does not spin; any other call connects it again.
            deadline = time.monotonic() + min(50., float(request[query_key].get('wait', '0') or 0))
            while dropped() and time.monotonic() < deadline:
                await asyncio.sleep(min(1., deadline - time.monotonic()))
            if dropped():
                return let_go()
        def answer(value):
            told, chat['told'][client] = chat['told'].get(client), value['session']
            scenes = jobs.whitebox.open_for(value['session']) if value['inbox'] else []
            if scenes:
                value['whitebox'] = scenes
                value['next'] = (WHITEBOX_PENDING + ' ' + value.get('next', '')).strip()
            if follow and told != value['session']:
                first = value['inbox'][0]['seq'] if value['inbox'] else store.get(value['session'])['last_seq'] + 1
                if first > 1:
                    # What the user sees above these words. An agent that has to fetch it answers from the conversation it left.
                    value['before'] = [dict(e, text=e['text'][:BEFORE_TEXT]) if isinstance(e.get('text'), str) else e
                                       for e in store.events(value['session'], after=max(0, first - 1 - BEFORE_LINES),
                                                             limit=BEFORE_LINES) if e['seq'] < first]
                said = (RESUMED if first > 1 else '') if told is None else (
                    MOVED % value['session'] + (MOVED_BACK % value['session'] if first > 1 else MOVED_NEW))
                value['next'] = (said + ' ' + value.get('next', '')).strip()
            return reply(value)
        deadline = time.monotonic() + min(50., float(request[query_key].get('wait', '0') or 0))
        chat['waiting'] += 1
        try:
            while True:
                if follow:
                    # The user may delete the conversation the agent waits in; with none left, it listens in a new one.
                    sid = request['agent_session'] = await asyncio.to_thread(
                        lambda: store.current_for(client) or (sid if store.has(client, sid) else store.create(client=client)['id']))
                if store is not None and sid is not None:
                    # Mark before reading so words arriving in between wake the wait below.
                    def read():
                        mark = store.get(sid)['last_seq']
                        return mark, store.unread(sid, client)
                    mark, pending = await asyncio.to_thread(read)
                    if pending:
                        return answer(dict(session=sid, inbox=pending[-20:]))
                left = deadline - time.monotonic()
                if left <= 0:
                    # again: nothing new this time; the caller simply waits once more. An agent decides what to
                    # do next from the last answer it read, so the empty one says it in words as well.
                    return answer(dict(session=sid, inbox=[], again=True, next=KEEP_WAITING))
                if store is None or sid is None:
                    await asyncio.sleep(min(left, 1.))
                else:
                    await store.wait(sid, after=mark, seconds=min(left, 25.), by='user',
                                     leave=(lambda here=sid: dropped() or store.current_for(client) != here) if follow else dropped)
                if dropped():
                    return let_go()
        finally:
            chat['waiting'] -= 1
            # The agent was here for the whole wait, not only when it began; not one the user disconnected.
            if not dropped():
                connection['last_seen_at'] = time.time()

    @routes.get(PREFIX + '/queue')
    @guarded
    async def queue(request):
        def read():
            running, pending = port.snapshot()
            active = [jobs.view(row, detail=False) for row in jobs.list(status=list(ACTIVE), limit=200)]
            return dict(running=len(running), pending=len(pending), vlm_busy=port.vlm_busy(), agent_jobs=active,
                              **jobs.queue_view())
        return reply(await asyncio.to_thread(read))

    def drama_handler(operation, *, local=False):
        async def handler(request):
            productions = jobs.productions
            identity = request.match_info.get('id')
            shot = request.match_info.get('shot')
            if operation == 'list':
                return reply(dict(productions=await asyncio.to_thread(productions.list, **request[query_key])))
            if operation == 'get':
                # Long waits are asynchronous: they hold no worker thread, so user controls never queue behind them.
                return reply(await productions.get_async(identity, **request[query_key]))
            if operation == 'segments':
                return reply(await asyncio.to_thread(productions.segments_view, identity, shot))
            if operation == 'sheet':
                value = await asyncio.to_thread(productions.sheet, identity, shot, **request[query_key])
                def picture(data):
                    return dict(mimeType='image/png' if data.startswith(b'\x89PNG') else 'image/jpeg',
                                data=base64.b64encode(data).decode('ascii'))
                for row in value['takes']:
                    row['image'] = picture(row['image'])
                if value['previous'] is not None:
                    value['previous'] = picture(value['previous'])
                return reply(value)
            value = dict(await body(request))
            ref = value.pop('ref', None)
            key = request.headers.get('Idempotency-Key')
            if key is not None:
                contract.validate(contract.REF, key)
            if key and ref and key != ref:
                raise JobError('idempotency_conflict', 'Conflicting keys')
            ref = key or ref
            client = request.headers.get('X-FreeVideo-Client', '')[:80] or None
            # Credentials always identify an agent, even on the Studio route.
            authenticated = bool(request.headers.get('Authorization') or request.headers.get('X-FreeVideo-Agent'))
            by = 'user' if local and not authenticated else 'agent'
            if operation == 'plan':
                return reply(await asyncio.to_thread(productions.plan, value, local=False))
            if operation == 'start':
                return reply(await asyncio.to_thread(productions.start, value, by=by, ref=ref, local=False, client=client))
            args = [identity] + ([shot] if shot else [])
            return reply(await asyncio.to_thread(getattr(productions, operation), *args, by=by, ref=ref, client=client, **value))
        return guarded(handler)

    for operation, (method, suffix, _) in contract.DRAMA_OPERATIONS.items():
        getattr(routes, method.lower())(PREFIX + suffix)(drama_handler(operation))
    for operation in ('pause', 'resume', 'delete'):
        routes.post('/freevideo/agent/drama/{id}/' + operation)(drama_handler(operation, local=True))
    # Paste a film: the page plans and starts a pasted screenplay as the user (schema: page-only copies of the routes).
    routes.post('/freevideo/agent/drama/plan')(drama_handler('plan', local=True))
    routes.post('/freevideo/agent/drama/start')(drama_handler('start', local=True))
    # Changing a finished film on its page, as the user: another take of a shot, a shot filmed again, the film joined again.
    routes.post('/freevideo/agent/drama/{id}/shots/{shot}/choose')(drama_handler('choose', local=True))
    routes.post('/freevideo/agent/drama/{id}/shots/{shot}/reshoot')(drama_handler('reshoot', local=True))
    routes.post('/freevideo/agent/drama/{id}/finish')(drama_handler('finish', local=True))

    def cast_handler(operation, *, local=False):
        async def handler(request):
            cast = jobs.cast
            identity = request.match_info.get('id')
            if operation == 'list':
                return reply(await asyncio.to_thread(cast.list, **request[query_key]))
            if operation == 'get':
                return reply(await asyncio.to_thread(cast.get, identity))
            value = dict(await body(request))
            ref = value.pop('ref', None)
            key = request.headers.get('Idempotency-Key')
            if key is not None:
                contract.validate(contract.REF, key)
            if key and ref and key != ref:
                raise JobError('idempotency_conflict', 'Conflicting keys')
            ref = key or ref
            client = request.headers.get('X-FreeVideo-Client', '')[:80] or None
            # The library page acts for the user; any credential identifies an agent.
            authenticated = bool(request.headers.get('Authorization') or request.headers.get('X-FreeVideo-Agent'))
            by = 'user' if local and not authenticated else 'agent'
            if operation == 'create':
                return reply(await asyncio.to_thread(cast.create, value, by=by, ref=ref, local=False, client=client), 201)
            revision = request.headers.get('If-Match')
            # HTTP callers never name local paths; only in-process callers may pass local=True.
            options = dict(local=False) if operation == 'update' else {}
            return reply(await asyncio.to_thread(getattr(cast, operation), identity, value, by=by, ref=ref,
                                                 revision=revision, client=client, **options), 201 if operation == 'generate' else 200)
        return guarded(handler)

    for operation, (method, suffix, _) in contract.CAST_OPERATIONS.items():
        getattr(routes, method.lower())(PREFIX + suffix)(cast_handler(operation))
        getattr(routes, method.lower())('/freevideo/agent' + suffix)(cast_handler(operation, local=True))
