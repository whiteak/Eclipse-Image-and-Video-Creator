"""Shut Eclipse down from this computer: POST /freevideo/server/quit.

Eclipse runs in a console window. Closing that window or pressing Ctrl+C stops it,
but a helper on the same computer (a script, a scheduled task, a coding assistant)
should not have to kill the process by its number. This route lets the server stop
itself the way Ctrl+C does, and only when nothing is being made.

Guards:
- Only from this computer (loopback address), never through the LAN/remote proxy.
- Needs the header X-Eclipse-Quit: yes, so a web page in a browser cannot send it
  (a custom header forces a CORS check that this server never grants).
- Refused with 409 and a list of what is running while a film, agent job or queued
  picture/video is in progress, unless ?force=1.
"""
import ipaddress
import logging
import os
import signal
import threading

HEADER = 'X-Eclipse-Quit'
GRACE_SECONDS = 0.5      # lets the answer reach the caller first
HARD_STOP_SECONDS = 30   # if a clean stop hangs, the process ends anyway
WORKING = ('shooting', 'joining')  # production statuses that are making something


def from_this_computer(remote, headers):
    """True for a direct loopback caller that asked on purpose."""
    from . import proxy_identity
    if headers.get(HEADER, '').strip().lower() != 'yes':
        return False
    # The LAN/remote proxy forwards from 127.0.0.1 too, and always adds its hop header.
    if any(headers.get(name) for name in (proxy_identity.HEADER, proxy_identity.PEER, proxy_identity.DEVICE)):
        return False
    try:
        return ipaddress.ip_address((remote or '').split('%')[0]).is_loopback
    except ValueError:
        return False


def running_work(queue=None, jobs=None):
    """What would be lost by stopping now, as short readable lines."""
    work = []
    if queue is not None:
        try:
            running, pending = queue.get_current_queue()
            if running:
                work.append('%d picture/video generation running' % len(running))
            if pending:
                work.append('%d waiting in the queue' % len(pending))
        except Exception:
            logging.getLogger(__name__).debug('Queue unreadable', exc_info=True)
    if jobs is not None:
        try:
            active = jobs.active()
            if active:
                work.append('%d agent job(s) running' % len(active))
        except Exception:
            logging.getLogger(__name__).debug('Agent jobs unreadable', exc_info=True)
        try:
            # Only films working right now: one waiting on a choice, ready, paused or stalled loses nothing.
            films = [f for f in jobs.productions.list(status='active', limit=None)
                     if f.get('status') in WORKING and not f.get('paused') and not f.get('stalled')]
            if films:
                work.append('%d film(s) being made' % len(films))
        except Exception:
            logging.getLogger(__name__).debug('Films unreadable', exc_info=True)
    return work


def stop_process(loop, *, interrupt=None, hard_exit=None):
    """Stop like Ctrl+C on the server's own thread; end the process if that hangs."""
    interrupt = interrupt or (lambda: signal.raise_signal(signal.SIGINT))
    hard_exit = hard_exit or (lambda: os._exit(0))
    timer = threading.Timer(HARD_STOP_SECONDS, hard_exit)
    timer.daemon = True
    timer.start()
    loop.call_later(GRACE_SECONDS, interrupt)
    return timer


def register():
    from aiohttp import web
    from server import PromptServer
    import asyncio
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_quit', False):
        return
    server._freevideo_quit = True

    @server.routes.post('/freevideo/server/quit')
    async def quit_server(request):
        if not from_this_computer(request.remote, request.headers):
            return web.json_response(dict(status='refused', reason='Only from this computer, with header %s: yes' % HEADER),
                                     status=403, headers={'Cache-Control': 'no-store'})
        work = running_work(getattr(server, 'prompt_queue', None), getattr(server, '_freevideo_agent', None))
        if work and request.query.get('force') != '1':
            return web.json_response(dict(status='busy', running=work), status=409, headers={'Cache-Control': 'no-store'})
        logging.getLogger(__name__).warning('[Eclipse] Shutting down on request from this computer%s',
                                            (' (stopping: %s)' % ', '.join(work)) if work else '')
        stop_process(asyncio.get_running_loop())
        return web.json_response(dict(status='stopping', stopped=work), headers={'Cache-Control': 'no-store'})
