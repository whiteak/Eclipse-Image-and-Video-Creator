"""Discovery, page session and local settings routes."""

import asyncio
import json
import secrets
import time
import uuid
from . import spec as specs
from . import schema as contract, errors, access
from .jobs import JobError


def register_page(server, ctx):
    routes = server.routes
    guarded = ctx.guarded
    page_sessions = ctx.page_sessions
    problem = ctx.problem
    query_key = ctx.query_key
    read_body = ctx.read_body
    reply = ctx.reply
    token_failures = ctx.token_failures
    valid_page_session = ctx.valid_page_session
    web = ctx.web

    @routes.get('/freevideo/agent')
    @guarded
    async def discover(request):
        # Unauthenticated: tells a client where to look, reveals nothing else.
        from ..comfy_bridge import installation_root
        from .guide import connection_discovery
        root = installation_root()
        if root in token_failures:
            # No token this startup: the same single answer as when it is off, so the page shows no agent controls.
            return reply({'enabled': False})
        return reply(connection_discovery(root, request.scheme + '://' + request.host, request[query_key].get('lang')))

    @routes.get('/freevideo/agent/session')
    @guarded
    async def page_session(request):
        stamp = time.monotonic()
        for key, (_, expires) in list(page_sessions.items()):
            if expires < stamp:
                page_sessions.pop(key, None)
        current = request.cookies.get('freevideo_agent_page', '')
        if current not in page_sessions:
            current = secrets.token_urlsafe(32)
            if len(page_sessions) >= 256:
                page_sessions.pop(next(iter(page_sessions)))
            page_sessions[current] = (secrets.token_urlsafe(32), stamp + 12 * 3600)
        response = reply(dict(csrf=page_sessions[current][0]))
        # The cookie follows the copy the page asked: its later calls go to the same one.
        response.set_cookie('freevideo_agent_page', current, httponly=True, samesite='Strict', secure=request.secure,
                            path=('/api' if request.path.startswith('/api/') else '') + '/freevideo', max_age=12 * 3600)
        return response

    # Page controls stay outside the Agent contract and never use its bearer token.
    # ComfyUI mirrors these routes under /api along with the other page routes.
    @routes.get('/freevideo/lan')
    @routes.post('/freevideo/lan')
    async def lan_settings(request):
        from .. import lan_page
        from ..comfy_bridge import installation_root
        identity = errors.REQUEST_ID.set('r-' + uuid.uuid4().hex)
        try:
            access.check(request, local=True)
            root = installation_root()
            if request.method == 'POST':
                if not valid_page_session(request):
                    raise JobError('page_session_required', 'Page session required')
                value = await read_body(request, contract.MAX_BODY_BYTES)
                return reply(await asyncio.to_thread(lan_page.apply, root, value))
            return reply(await asyncio.to_thread(lan_page.read, root))
        except lan_page.InvalidRequest as error:
            field = error.field if error.field in ('enabled', 'password', '') else '<unknown>'
            row = contract.diagnostic('/' + field, error.allowed, error.got)
            if field == 'password' and not isinstance(error.got, str):
                row = contract.diagnostic('/password', error.allowed, None)
                row.update(got='<redacted>', message='/password must be %s.' % error.allowed)
            value = errors.validation([row])
            return reply({'error': value}, 422)
        except lan_page.LanUnavailable:
            return problem('lan_unavailable')
        except JobError as error:
            return reply({'error': error.view()}, errors.ERRORS[error.code][0])
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            return problem('invalid_json')
        except specs.SpecError as error:
            return reply({'error': errors.validation(error.errors)}, 422)
        except web.HTTPException as error:
            return problem('too_large' if error.status == 413 else 'invalid_request')
        except OSError:
            return problem('storage_unavailable')
        except Exception:
            # Do not log exception text or request bodies from password controls.
            return problem('internal_error')
        finally:
            errors.REQUEST_ID.reset(identity)

    # The interface language, shared with the launcher: read anywhere on this computer, changed only by the page.
    @routes.get('/freevideo/language')
    @routes.post('/freevideo/language')
    async def language_setting(request):
        from .. import language_page
        from ..comfy_bridge import installation_root
        identity = errors.REQUEST_ID.set('r-' + uuid.uuid4().hex)
        try:
            access.check(request, local=True)
            root = installation_root()
            if request.method == 'POST':
                if not valid_page_session(request):
                    raise JobError('page_session_required', 'Page session required')
                value = await read_body(request, contract.MAX_BODY_BYTES)
                return reply(await asyncio.to_thread(language_page.apply, root, value))
            return reply(await asyncio.to_thread(language_page.read, root))
        except language_page.InvalidRequest as error:
            field = error.field if error.field in ('language', '') else '<unknown>'
            return reply({'error': errors.validation([contract.diagnostic('/' + field, error.allowed, error.got)])}, 422)
        except JobError as error:
            return reply({'error': error.view()}, errors.ERRORS[error.code][0])
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            return problem('invalid_json')
        except web.HTTPException as error:
            return problem('too_large' if error.status == 413 else 'invalid_request')
        except OSError:
            return problem('storage_unavailable')
        except Exception:
            return problem('internal_error')
        finally:
            errors.REQUEST_ID.reset(identity)
