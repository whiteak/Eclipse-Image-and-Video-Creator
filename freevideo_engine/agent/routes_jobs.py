"""Agent contract, planning and job routes."""

import asyncio
import json
from . import spec as specs
from .jobs import DONE, chain_error

from .routes_support import capabilities, job_answer, plan, PREFIX, wait_for_job


def register_jobs(server, ctx):
    routes = server.routes
    body = ctx.body
    guarded = ctx.guarded
    jobs = ctx.jobs
    port = ctx.port
    query_key = ctx.query_key
    reply = ctx.reply
    web = ctx.web

    @routes.get(PREFIX)
    @guarded
    async def info(request):
        return reply(await asyncio.to_thread(capabilities, port, jobs))

    @routes.get(PREFIX + '/capabilities')
    @guarded
    async def capability_route(request):
        try:
            value = await port.capability_view({k: str(v) for k, v in request[query_key].items()})
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise chain_error('invalid_capabilities_query', 'The capabilities query has invalid size, task or material metadata.',
                'Use both width and height (256-4096, multiples of 32), task=t2va and adapters=0; see GET /guide.',
                details=[dict(field='/query', allowed='the same parameters as /freevideo/capabilities')]) from None
        return reply(value)

    @routes.get(PREFIX + '/guide')
    @guarded
    async def guide(request):
        from .guide import GUIDE
        return reply(GUIDE)

    @routes.get(PREFIX + '/schema')
    @guarded
    async def schema(request):
        from .schema import schemas
        return reply(schemas())

    @routes.get(PREFIX + '/openapi.json')
    @guarded
    async def openapi(request):
        from .schema import openapi as document
        return reply(document())

    @routes.post(PREFIX + '/plan')
    @guarded
    async def plan_route(request):
        return reply(await asyncio.to_thread(plan, port, await body(request), jobs))

    @routes.post(PREFIX + '/jobs')
    @guarded
    async def submit(request):
        value = await body(request)
        client = request.headers.get('X-FreeVideo-Client', '')[:80] or None
        rows, replay = await asyncio.to_thread(jobs.submit_request, value, client=client,
                                               key=request.headers.get('Idempotency-Key'))
        await jobs.tick()
        def read():
            return [jobs.view(row) for row in rows]
        views = await asyncio.to_thread(read)
        notes = list(dict.fromkeys(note for row in rows for note in specs.ignored_settings(row['spec'])))
        return reply(dict(job=views[0], jobs=views, **({'warnings': notes} if notes else {})), 200 if replay else 201)

    @routes.get(PREFIX + '/jobs')
    @guarded
    async def list_jobs(request):
        def read():
            status = request[query_key].get('status')
            rows = jobs.list(status=status.split(',') if status else None, project=request[query_key].get('project'),
                             kind=request[query_key].get('kind'), limit=min(200, int(request[query_key].get('limit', '50'))))
            return dict(jobs=[jobs.view(row, detail=False) for row in rows])
        return reply(await asyncio.to_thread(read))

    @routes.get(PREFIX + '/jobs/{id}')
    @guarded
    async def get_job(request):
        row = await asyncio.to_thread(jobs.get, request.match_info['id'])
        return reply(job_answer(await wait_for_job(jobs, row, float(request[query_key].get('wait', '0') or 0))))

    @routes.post(PREFIX + '/gpu/release')
    @guarded
    async def gpu_release(request):
        from ..resident_process import OWNER
        return reply(await asyncio.to_thread(OWNER.release_idle, 'agent_requested'))

    @routes.post(PREFIX + '/jobs/{id}/cancel')
    @guarded
    async def cancel(request):
        def work():
            return jobs.view(jobs.cancel(request.match_info['id']))
        return reply(job_answer(await asyncio.to_thread(work)))

    @routes.post(PREFIX + '/jobs/{id}/resume')
    @guarded
    async def resume(request):
        row, replay = await asyncio.to_thread(jobs.resume, request.match_info['id'],
            key=request.headers.get('Idempotency-Key'), value=await body(request), replay_result=True,
            client=request.headers.get('X-FreeVideo-Client', '')[:80] or None)
        await jobs.tick()
        return reply(job_answer(await asyncio.to_thread(jobs.view, row)))

    @routes.get(PREFIX + '/jobs/{id}/events')
    @guarded
    async def events(request):
        row = await asyncio.to_thread(jobs.get, request.match_info['id'])
        stream = web.StreamResponse(headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store'})
        await stream.prepare(request)
        last = None
        while True:
            view = await asyncio.to_thread(jobs.view, row, detail=False)
            text = json.dumps(view, ensure_ascii=False, sort_keys=True)
            if text != last:
                await stream.write(('event: %s\ndata: %s\n\n' % (
                    'done' if row['status'] in DONE else 'progress', text)).encode())
                last = text
            if row['status'] in DONE:
                break
            await asyncio.sleep(.5)
        return stream
