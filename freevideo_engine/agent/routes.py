"""HTTP API for agents: /freevideo/agent/v1/*, bearer-token protected, JSON in and out.

The token lives in <installation>/agent/token. Local agents (and the MCP server)
read it from disk; web pages cannot, and they cannot send an Authorization header
to ComfyUI without a CORS preflight that ComfyUI does not grant.
"""
import asyncio
import base64
from datetime import datetime
import binascii
import json
import hashlib
from inspect import isawaitable
import logging
import math
import os
import re
from pathlib import Path
import secrets
import stat
import shutil
import tempfile
import time
import uuid

from . import API_VERSION, enabled
from . import assets, attachments
from . import private_file
from . import spec as specs
from .. import tiers as quality_tiers
from . import schema as contract, errors, access
from .jobs import ACTIVE, DONE, JobError, Jobs, chain_error, library_view, user_stop_notice

from .whitebox import MAX_VIDEO_BYTES as MAX_WHITEBOX_VIDEO
from . import whitebox_pick
from .whitebox_presets import PRESETS, preset as whitebox_preset

# Keep the original import surface for callers of this module.
from .routes_support import (
    _activity_cursor, _copy_response, BEFORE_LINES, BEFORE_TEXT, capabilities, DISCONNECTED, ensure_token,
    features, job_answer, JOB_OPERATIONS, KEEP_WAITING, library, local_address, MOVED, MOVED_BACK,
    MOVED_NEW, plan, PREFIX, RESUMED, saved_identity, stems_supported, submit_batch, substitute,
    token_path, TokenUnavailable, voice_later, voice_ready, voice_state, wait_for_job,
    WHITEBOX_ASK_SECONDS, WHITEBOX_PENDING, whitebox_support,
)
from .routes_context import make_context
from .routes_page import register_page
from .routes_chat import register_chat
from .routes_connection import register_connection
from .routes_jobs import register_jobs
from .routes_sessions import register_sessions
from .routes_media import register_media
from .routes_films import register_films
from .routes_studio import register_studio


def register():
    from aiohttp import web
    from server import PromptServer
    server = PromptServer.instance
    if (server is None or getattr(server, '_freevideo_agent', None) is not None
            or getattr(server, '_freevideo_agent_registered', False)):
        return
    from .. import proxy_identity
    hop_secret = os.environ.pop(proxy_identity.ENV, '')
    if getattr(server, 'app', None) is not None:
        server.app[proxy_identity.app_key()] = hop_secret
    if not enabled():
        # Off: a single answer, so the page shows no agent controls. No token, jobs or scheduler.
        if not getattr(server, '_freevideo_agent_off', False):
            server._freevideo_agent_off = True

            @server.routes.get('/freevideo/agent')
            async def off(request):
                return web.json_response({'enabled': False}, headers={'Cache-Control': 'no-store'})
        return
    startup_failed = False
    port = jobs = sessions = confirmations = None
    try:
        from .comfy import ComfyPort
        from .sessions import Confirmations, Sessions
        if os.environ.get('ECLIPSE_FAKE_TAKES') == '1':
            from .fake_port import FakePort
            port = FakePort(server)
            logging.getLogger(__name__).warning('[Eclipse] Test takes: no real video is being made')
        else:
            port = ComfyPort(server)
        jobs = Jobs(port, port.output_root / 'FreeVideo' / '.agent' / 'jobs')
        sessions = Sessions(port.output_root / 'FreeVideo' / '.agent' / 'sessions')
        # The user's stop also cancels this session's queued and running agent work and pauses its productions.
        sessions.on_stop.append(lambda sid: asyncio.to_thread(jobs.stop_session, sid))
        # Operations an agent runs only after the user approves them; the page changes the policy.
        confirmations = Confirmations(port.output_root / 'FreeVideo' / '.agent' / 'confirm.json', sessions)
        jobs.productions.gate = confirmations.gate
        jobs.productions.note = lambda sid, event: sessions.finished_step(sid, event, by='builtin')
        jobs.session_open = sessions.require_open
    except Exception as error:
        # Optional agent state must never prevent the studio or other routes from loading.
        logging.getLogger(__name__).warning('[Eclipse] Agent startup unavailable: %s', error)
        startup_failed = True
    else:
        server._freevideo_agent = jobs
        server._freevideo_agent_sessions = sessions

    ctx = make_context(server, web, proxy_identity, startup_failed, port, jobs, sessions, confirmations)
    register_page(server, ctx)
    register_chat(server, ctx)
    register_connection(server, ctx)
    register_jobs(server, ctx)
    register_sessions(server, ctx)
    register_media(server, ctx)
    register_films(server, ctx)
    register_studio(server, ctx)

    server._freevideo_agent_registered = True
    if startup_failed:
        # Keep the guarded 503 routes, but publish no partial stores, token or scheduler.
        return

    async def scheduler():
        while True:
            try:
                await jobs.tick()
            except Exception:  # noqa: BLE001 - keep scheduling; each job records its own failure
                import logging
                logging.getLogger(__name__).exception('Eclipse agent scheduler')
            await asyncio.sleep(.5 if await asyncio.to_thread(jobs.active) else 2.)

    try:
        server._freevideo_agent_task = asyncio.get_event_loop().create_task(scheduler())
    except RuntimeError:
        pass
    # Write the token and an endpoint file for local clients (MCP server, SDK, CLI).
    try:
        from ..comfy_bridge import installation_root
        from comfy.cli_args import args
        root = installation_root()
        ctx.prepare_token(root)
        listen = (args.listen or '127.0.0.1').split(',')[0]
        host = '127.0.0.1' if listen in ('0.0.0.0', '') else '[::1]' if listen == '::' else listen
        scheme = 'https' if getattr(args, 'tls_keyfile', None) else 'http'
        endpoint = dict(url='%s://%s:%d' % (scheme, host if ':' not in host or host.startswith('[') else '[%s]' % host,
                                            args.port), pid=os.getpid(), api=PREFIX, started_at=time.time())
        path = token_path(root).with_name('endpoint.json')
        path.write_text(json.dumps(endpoint), encoding='utf-8')
    except Exception as error:  # noqa: BLE001 - discovery is a convenience; the API works without it
        logging.getLogger(__name__).warning('[Eclipse] Agent discovery unavailable: %s', error)
