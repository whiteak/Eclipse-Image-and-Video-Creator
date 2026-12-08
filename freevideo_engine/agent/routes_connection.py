"""Activity and agent connection routes."""

import asyncio
import math
import os
import time
from .jobs import ACTIVE, JobError

from .routes_support import _activity_cursor, local_address, PREFIX, token_path


def register_connection(server, ctx):
    routes = server.routes
    activity_item = ctx.activity_item
    agent_state = ctx.agent_state
    body = ctx.body
    chat = ctx.chat
    connection = ctx.connection
    guarded = ctx.guarded
    jobs = ctx.jobs
    link_state = ctx.link_state
    note_connect_refusal = ctx.note_connect_refusal
    prepare_token = ctx.prepare_token
    problem = ctx.problem
    query_key = ctx.query_key
    reply = ctx.reply
    tokens = ctx.tokens
    web = ctx.web
    work_sessions = ctx.work_sessions

    @routes.get('/freevideo/agent/activity')
    @guarded
    async def activity(request):
        def read():
            # For the studio: what agents are doing, as ComfyUI's own queue and history already show.
            now = time.time()
            rows = sorted(jobs.rows(), key=lambda r: (r['created_at'], r['id']), reverse=True)
            active = sum(1 for r in rows if r['status'] in ACTIVE)
            cursor = request.query.get('cursor')
            unreadable = jobs.unreadable if cursor is None else 0
            if cursor is None:
                shown = [r for r in rows if r['status'] in ACTIVE or (r.get('finished_at') or 0) > now - 1800][:12]
                after = shown[-1] if shown else None
                older = [r for r in rows if after is None or (r['created_at'], r['id']) < (after['created_at'], after['id'])]
                if after is None and older:
                    # Nothing recent: history starts from the newest job.
                    return dict(active=active, jobs=[], unreadable=unreadable,
                                next_cursor=_activity_cursor({'created_at': older[0]['created_at'] + 1, 'id': ''}))
            else:
                try:
                    stamp, _, ident = cursor.partition(':')
                    key = (float(stamp), ident)
                    if not math.isfinite(key[0]) or len(cursor) > 80:
                        raise ValueError
                except ValueError:
                    return None
                page = [r for r in rows if (r['created_at'], r['id']) < key]
                shown, older = page[:30], page[30:]
            return dict(active=active, jobs=[activity_item(r) for r in shown], unreadable=unreadable,
                        next_cursor=_activity_cursor(shown[-1]) if shown and older else None)
        value = await asyncio.to_thread(read)
        return problem('invalid_request', 'Invalid cursor') if value is None else reply(value)

    @routes.post('/freevideo/agent/activity/cancel')
    @guarded
    async def activity_cancel(request):
        # JSON only, so another site cannot send it without a CORS preflight.
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        value = await body(request)
        try:
            row = await asyncio.to_thread(jobs.cancel, value.get('id') if isinstance(value, dict) else None, by='user')
        except KeyError:
            return problem('not_found', 'No such job', 404)
        return reply(dict(id=row['id'], status=row['status']))

    @routes.post('/freevideo/agent/activity/resume')
    @guarded
    async def activity_resume(request):
        # The page's Retry: the same job again, keeping a video's finished parts. Only the page may ask.
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        value = await body(request)
        def work():
            row = jobs.run_again(value['id'])
            store = work_sessions()
            if store is not None and row.get('session'):
                try:
                    # The agent hears it was the user, and does not plan that job again.
                    store.append(row['session'], dict(type='control', action='retried', refs=dict(job=row['id'])), by='user')
                except JobError:
                    pass  # A deleted or full conversation: the job runs again all the same.
            return dict(id=row['id'], status=row['status'])
        try:
            answer = await asyncio.to_thread(work)
        except KeyError:
            return problem('not_found', 'No such job', 404)
        await jobs.tick()
        return reply(answer)

    @routes.get('/freevideo/agent/connect')
    @guarded
    async def connect(request):
        # For the Autopilot view: how to connect an agent on this computer. The token itself stays in its file.
        from ..comfy_bridge import installation_root, source_root
        from .guide import page_language
        from .mcp import client_config, linux_wrapper_supported, python_shell_command, shell_quote
        page_language(request[query_key].get('lang'))
        try:
            root = installation_root()
            prepare_token(root)
        except (OSError, ValueError) as error:
            note_connect_refusal('not_ready', request)
            return problem('not_ready', str(error), 503)
        config = await asyncio.to_thread(client_config, root)
        if os.name != 'nt' and not linux_wrapper_supported():
            cli = python_shell_command(config, 'freevideo_engine.agent.cli') + ' status'
        else:
            script = next((folder / name for folder in (root, source_root())
                           for name in (('freevideo.cmd',) if os.name == 'nt' else ('freevideo',))
                           if (folder / name).is_file()), None)
            cli = shell_quote(str(script), windows=os.name == 'nt') + ' agent status' if script else None
        seen = {}
        for row in jobs.rows():
            if row.get('client'):
                seen[row['client']] = max(seen.get(row['client'], 0), row['created_at'])
        return reply(dict(address=local_address(request), api=PREFIX, token_file=str(token_path(root)), claude_code=config['claude_code'],
                          mcp_json=config['mcp_json'], cli=cli,
                          token_from_environment=False,
                          agents=[dict(client=name, last_seen=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(stamp)))
                                  for name, stamp in sorted(seen.items(), key=lambda item: -item[1])[:5]]))

    @routes.post('/freevideo/agent/connect/reset')
    @guarded
    async def reset(request):
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        await body(request)
        from ..comfy_bridge import installation_root
        root = installation_root()
        token_path(root).unlink(missing_ok=True)
        tokens.pop(root, None)
        prepare_token(root)
        return reply(dict(reset=True))

    @routes.post('/freevideo/agent/connect/disconnect')
    @guarded
    async def disconnect(request):
        # Only the page asks: the agent stops hearing the conversation and shows as not connected until it calls again.
        if request.content_type != 'application/json':
            return problem('unsupported_media_type', 'Send JSON', 415)
        await body(request)
        client = chat['client']
        connection.update(connected=False, last_seen_at=None, disconnected_at=time.time())
        store = work_sessions()
        if store is not None and client:
            store.wake(client)
        return reply(dict(agent=agent_state()))

    @routes.get(PREFIX + '/connect')
    @guarded
    async def connect_guide(request):
        from ..comfy_bridge import installation_root
        from .guide import connection_guide, connection_text
        root = installation_root()
        prepare_token(root)
        from .editor_runtime import available
        store = work_sessions()
        def begun():
            here = store.current_for(chat['client']) if store is not None and chat['client'] else None
            return bool(here and store.get(here)['last_seq'])
        value = connection_guide(root, request.scheme + '://' + request.host, request[query_key].get('lang'),
                                 dict(continuation=await asyncio.to_thread(jobs.continuation_ready), editing=available()),
                                 resumed=await asyncio.to_thread(begun))
        if request[query_key].get('format') == 'json':
            return reply(value)
        return web.Response(text=connection_text(value), content_type='text/plain', headers={'Cache-Control': 'no-store'})

    @routes.post(PREFIX + '/connect/hello')
    @guarded
    async def hello(request):
        value = await body(request)
        connection.update(connected=True, client=value['client'], via=value['via'], last_seen_at=time.time())
        chat['told'].pop(request['agent_client'], None)   # a newly connected agent has heard from no conversation yet
        unfinished = await asyncio.to_thread(jobs.productions.list, status='active', limit=5)
        return reply(dict({key: connection[key] for key in ('connected', 'client', 'via', 'last_seen_at')}, unfinished=unfinished))

    @routes.get(PREFIX + '/connect/status')
    @guarded
    async def connect_status(request):
        from .jobs import iso
        from .editor_runtime import available
        seen = connection['last_seen_at']
        # editing: whether this installation can run project and image edits; the card says so when it cannot.
        return reply(dict(client=connection['client'], via=connection['via'], connected=link_state()['connected'],
                          last_seen_at=iso(seen), editing=available()))
