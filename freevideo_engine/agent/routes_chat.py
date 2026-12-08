"""Autopilot conversation routes and their helpers."""

import asyncio
from datetime import datetime
import json
import hashlib
import logging
import math
import re
from pathlib import Path
import shutil
import tempfile
import time
from . import attachments
from . import spec as specs
from . import schema as contract, errors
from .jobs import ACTIVE, JobError, user_stop_notice

from .routes_support import _LOGGER_NAME


def register_chat(server, ctx):
    routes = server.routes
    body = ctx.body
    body_key = ctx.body_key
    chat = ctx.chat
    chat_writes = ctx.chat_writes
    connection = ctx.connection
    guarded = ctx.guarded
    jobs = ctx.jobs
    port = ctx.port
    query_key = ctx.query_key
    reply = ctx.reply
    upload_decoders = ctx.upload_decoders
    web = ctx.web
    work_sessions = ctx.work_sessions

    def activity_item(row, *, card=False):
        view = jobs.view(row, detail=False)
        value = {k: view.get(k) for k in ('id', 'kind', 'status', 'label', 'project', 'client', 'take',
                                          'created_at', 'finished_at')}
        progress = view.get('progress') or {}
        value['progress'] = {k: progress[k] for k in ('phase', 'step', 'fraction', 'remaining_seconds',
                             'queue_position') + (('block',) if card else ()) if progress.get(k) is not None}
        if view.get('kind') in ('export', 'listen', 'music', 'stems', 'finish_sound', 'voice_lines', 'voice', 'voice_say'):
            # A job that runs outside ComfyUI reports its share of the work as a small JSON detail; dubbing also
            # reports the line it is on and the time left.
            try:
                detail = json.loads(progress.get('detail') or '{}')
            except ValueError:
                detail = {}
            detail = detail if isinstance(detail, dict) else {}
            try:
                share = float(detail.get('fraction'))
            except (TypeError, ValueError):
                share = None
            if 'fraction' not in value['progress'] and share is not None and 0 <= share <= 1:
                value['progress']['fraction'] = share
            done, total = detail.get('index'), detail.get('count')
            if 'step' not in value['progress'] and type(done) is int and type(total) is int and 0 < done <= total:
                value['progress']['step'] = dict(done=done, total=total)
            remaining = detail.get('remaining_seconds')
            if 'remaining_seconds' not in value['progress'] and type(remaining) in (int, float) and 0 < remaining < math.inf:
                value['progress']['remaining_seconds'] = remaining
        if view.get('waiting_for'):
            value['waiting_for'] = len(view['waiting_for'])
        if view.get('error'):
            value['error'] = view['error']
        report_id = (view.get('error') or {}).get('report_id') or (view.get('result') or {}).get('report_id')
        if isinstance(report_id, str) and re.fullmatch(r'[a-f0-9]{32}', report_id):
            value['report_id'] = report_id
        video = (view.get('result') or {}).get('video') or {}
        if video.get('url'):
            value['video'] = video['url']
        if (view.get('result') or {}).get('library_id'):
            # The work this video became, for the page to show it in My works.
            value['work'] = view['result']['library_id']
        from urllib.parse import quote
        work = value.get('work')
        # The saved work the page can play and picture without the agent's token.
        value['play'] = '/freevideo/agent/chat/video?id=' + quote(work, safe='') if work else None
        value['thumbnail'] = '/freevideo/library/thumbnail?id=' + quote(work, safe='') if work else None
        picture = view.get('result') or {}
        if row['kind'] == 'image' and picture.get('file'):
            # ComfyUI's own view of the input file, which the page can show without the agent's token.
            folder, _, leaf = picture['file'].rpartition('/')
            value['thumbnail'] = '/view?filename=%s&subfolder=%s&type=input' % (quote(leaf, safe=''), quote(folder, safe=''))
        if card:
            # A conversation card: the page plays and pictures the saved work itself.
            value.pop('client')
            value.setdefault('work', None)
            seconds = row['spec'].get('seconds')
            size = [row['spec'].get(k) if type(row['spec'].get(k)) is int else None for k in ('width', 'height')]
            value.update(seconds=seconds if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else None,
                         width=size[0], height=size[1])
            if row['kind'] == 'image' and picture.get('file'):
                value.update(width=picture.get('width'), height=picture.get('height'))
        return value

    def link_state(now=None):
        """Whether an agent is connected and, when not, why: 'user' (disconnected from the page), 'refused' (its last
        call came with a key that is not this installation's), 'quiet' (no call for ten minutes; quiet_s says how long)
        or 'never' (none has called since Eclipse started)."""
        seen, now = connection['last_seen_at'], time.time() if now is None else now
        connected = seen is not None and 0 <= now - seen < 600
        refused = connection['refused_at']
        if connected:
            reason = None
        elif connection['disconnected_at'] is not None:
            reason = 'user'
        elif refused is not None and (seen is None or refused > seen):
            reason = 'refused'
        else:
            reason = 'never' if seen is None else 'quiet'
        return dict(connected=connected, reason=reason,
                    quiet_s=int(now - seen) if reason == 'quiet' and now >= seen else None)

    def agent_state():
        now = time.time()
        state = link_state(now)
        name = (connection['client'] or '').strip()
        # Programs report their own identifiers; the page shows the name a person knows.
        shown = ('Claude Code' if name.lower() in ('claude-code', 'claude code', 'claude') else
                 'Codex' if name.lower().startswith('codex') else name or None)
        # Every answer to the agent carries the user's unread words, so a recent call will hear them too.
        return dict(state, name=shown,
                    listening=state['connected'] and (chat['waiting'] > 0 or now - connection['last_seen_at'] < 90))

    def chat_name(said):
        """A job the agent left unnamed is called by what the user asked for: the first words after a colon."""
        text = re.split(r'[:：]', said or '', maxsplit=1)[-1].strip()
        text = re.split(r'[，。！？；、,.!?;\n]', text, maxsplit=1)[0].strip() or text
        if not text:
            return None
        if text.isascii():
            return text if len(text) <= 24 else text[:25].rsplit(' ', 1)[0][:24]
        return text[:8]

    wide = str.maketrans(',:;!?', '，：；！？')

    def chat_text(text):
        """Chinese an agent writes keeps Chinese punctuation: a mark right after a Chinese character is the wide one."""
        return re.sub(r'(?<=[\u3400-\u4dbf\u4e00-\u9fff])[,:;!?]', lambda found: found.group().translate(wide), text)

    def chat_card(row, fold):
        card = activity_item(row, card=True)
        if not card.get('label') and fold is not None:
            card['label'] = fold['names'].get(row['id'])
        estimate = jobs.estimate(row)
        if estimate:
            card['progress']['estimate'] = estimate
        again = jobs.again(row)
        if again:
            card['again'] = again
        # The user stopped it here: a video card says so, with no report to download.
        card.update({k: v for k, v in user_stop_notice(row).items() if k == 'cancelled_by'})
        return card

    def chat_fold(store, sid):
        """The session as the page shows it: sentences, the jobs made along the way, and questions."""
        fold = chat['folds'].get(sid)
        if fold is None:
            while len(chat['folds']) >= 8:
                chat['folds'].pop(next(iter(chat['folds'])))
            # Message IDs persist in session events and rebuild deduplication when a fold is evicted.
            fold = chat['folds'][sid] = dict(seq=0, items=[], jobs={}, entities={}, asked={}, sent={}, ids={}, names={}, said=None)
        while store.get(sid)['last_seq'] > fold['seq']:
            rows = store.events(sid, after=fold['seq'], limit=500)
            if not rows:
                break
            for row in rows:
                fold['seq'] = row['seq']
                base = dict(seq=row['seq'], at=row['at'], type=row['type'])
                if row['type'] == 'message':
                    fold['items'].append(dict(base, role='user' if row['by'] == 'user' else 'agent', text=row['text'],
                                              **({'attachments': row['attachments']} if row.get('attachments') else {}),
                                              **({'revises': row['revises']} if row.get('revises') else {})))
                    if row['by'] == 'user':
                        fold['said'] = row['text']
                        if row.get('mid'):
                            fold['sent'][row['mid']] = row['seq']
                            fold['ids'][row['seq']] = row['mid']
                            while len(fold['sent']) > 500:
                                fold['ids'].pop(fold['sent'].pop(next(iter(fold['sent']))), None)
                elif row['type'] == 'step' and row['state'] == 'done':
                    refs = row.get('refs') or {}
                    job = refs.get('job')
                    entity = next(((refs[key], kind) for key, kind in (('drama', 'production'), ('cast', 'cast')) if refs.get(key)), None)
                    new_entity = entity and entity[0] not in fold['entities']
                    if new_entity:
                        fold['entities'][entity[0]] = entity[1]
                    if job and job not in fold['jobs']:
                        fold['jobs'][job] = row['seq']
                        fold['names'][job] = chat_name(fold['said'])
                        fold['items'].append(dict(base, type='job', job=job, **({'entity': entity[0]} if new_entity else {})))
                    elif new_entity:
                        fold['items'].append(dict(base, type=entity[1], entity=entity[0]))
                elif row['type'] == 'confirm':
                    if row['state'] == 'asked':
                        item = dict(base, id=row['id'], question=row.get('question'),
                                    estimate_seconds=row.get('estimate_seconds'), state='asked',
                                    **{key: row[key] for key in ('width', 'height', 'seconds') if row.get(key) is not None})
                        fold['asked'][row['id']] = item
                        fold['items'].append(item)
                    elif row['id'] in fold['asked']:
                        fold['asked'][row['id']]['state'] = row['state']
        return fold

    def chat_current(rows, sid, fold):
        mine = [r for r in rows if r.get('session') == sid or (fold is not None and r['id'] in fold['jobs'])]
        active = sorted((r for r in mine if r['status'] in ACTIVE),
                        key=lambda r: (r['status'] in ('running', 'cancelling'), r['created_at']))
        return mine, active[-1] if active else None

    def chat_session(store, sid=None):
        # The conversation the user is in, or an earlier one of the connected agent that the page names.
        if store is None or chat['client'] is None:
            return None
        if sid is None:
            return store.current_for(chat['client'])
        if not store.has(chat['client'], sid):
            raise JobError('not_found', 'No such conversation')
        return sid

    def chat_moved(store, before):
        # The agent waits in the conversation the user was in; let that wait look again.
        if store.current_for(chat['client']) != before:
            store.wake(chat['client'])

    @routes.get('/freevideo/agent/chat')
    @guarded
    async def chat_read(request):
        after, wanted = request[query_key].get('after'), request[query_key].get('session')
        def read():
            store = work_sessions()
            sid = chat_session(store, wanted)
            rows = jobs.rows()
            value = dict(agent=agent_state(), session=sid, here=chat_session(store), last_seq=0, read_seq=0, items=[], jobs={}, failures={}, finished={}, confirms={}, current=None,
                         active=sum(1 for r in rows if r['status'] in ACTIVE))
            if sid is None:
                return value
            fold = chat_fold(store, sid)
            known = {r['id']: r for r in rows}
            items = [i for i in fold['items'] if i['type'] != 'job' or i['job'] in known]
            if after is None:
                items, more = items[-200:], False
            else:
                items = [i for i in items if i['seq'] > after]
                items, more = items[:200], len(items) > 200
            mark = store.read_until(sid, chat['client'])
            for item in items:
                item = dict(item)
                if item['type'] == 'message' and item['role'] == 'user':
                    item['read'] = item['seq'] <= mark
                    if item['seq'] in fold['ids']:
                        item['id'] = fold['ids'][item['seq']]
                value['items'].append(item)
            value['last_seq'] = items[-1]['seq'] if more else fold['seq']
            # For what the page already holds: how far the agent has read, and how each question stands now.
            value['read_seq'] = mark
            value['confirms'] = {identity: item['state'] for identity, item in list(fold['asked'].items())[-50:]}
            mine, current = chat_current(rows, sid, fold)
            now = time.time()
            shown = {r['id']: r for r in mine if r['status'] in ACTIVE or (r.get('finished_at') or 0) > now - 1800}
            shown.update((i['job'], known[i['job']]) for i in items if i['type'] == 'job')
            value['jobs'] = {identity: chat_card(row, fold) for identity, row in shown.items()}
            for identity, kind in fold['entities'].items():
                try:
                    entity = jobs.productions.get(identity, compact=False) if kind == 'production' else jobs.cast.get(identity)
                except JobError:
                    continue  # A deleted card is no longer part of this conversation.
                error, task = None, None
                if kind == 'cast':
                    error = entity.get('generate_error')
                    task = (error or {}).get('job')
                else:
                    from .productions import failure
                    error, task = failure(entity)
                if error:
                    task_view = jobs.view(known[task], detail=False) if task in known else {}
                    report_id = ((task_view.get('error') or {}).get('report_id')
                                 or (task_view.get('result') or {}).get('report_id'))
                    value['failures'][identity] = dict(id=identity, kind=kind, status='failed',
                        label=entity.get('title') or entity.get('name'), error=errors.with_reason(error), report_id=report_id)
                elif kind == 'production':
                    # A finished film is shown like any finished video: play it, open it, or edit it (its shots already cut).
                    film = next((o for o in reversed(entity.get('outputs') or []) if o.get('library_id')), None)
                    if film:
                        from urllib.parse import quote
                        work, seconds = film['library_id'], film.get('seconds')
                        # The film's line reads like any finished video's: its size, then its length.
                        size = jobs.productions.size(identity)
                        value['finished'][identity] = dict(id=identity, kind=kind, status='succeeded', label=entity.get('title') or None,
                            work=work, play='/freevideo/agent/chat/video?id=' + quote(work, safe=''),
                            thumbnail='/freevideo/library/thumbnail?id=' + quote(work, safe=''),
                            seconds=round(seconds) if isinstance(seconds, (int, float)) and seconds > 0 else None,
                            width=size[0], height=size[1])
            value['abandoned'] = store.abandoned(sid)
            value['stage'] = store.stage(sid)
            value['current'] = current['id'] if current else None
            if current and current['id'] not in value['jobs']:
                value['jobs'][current['id']] = chat_card(current, fold)
            return value
        return reply(await asyncio.to_thread(read))

    @routes.get('/freevideo/agent/chat/now')
    @guarded
    async def chat_now(request):
        def read():
            store = work_sessions()
            sid = chat_session(store)
            rows = jobs.rows()
            fold = chat_fold(store, sid) if sid else None
            current = chat_current(rows, sid, fold)[1] if sid else None
            return dict(agent=agent_state(), current=chat_card(current, fold) if current else None,
                        active=sum(1 for r in rows if r['status'] in ACTIVE))
        return reply(await asyncio.to_thread(read))

    def chat_not_connected():
        return reply({'error': dict(code='not_connected', message='No agent is connected.', retryable=True,
                                    error_zh='尚未连接 Agent', error_en='No agent is connected.',
                                    details=[], next='Connect an agent in the Autopilot view, then say it again.',
                                    request_id=errors.request_id())}, 409)

    @routes.post('/freevideo/agent/chat/attach')
    @guarded
    async def chat_attach(request):
        from . import media
        if work_sessions() is None or chat['client'] is None:
            return chat_not_connected()
        limit = contract.MAX_CHAT_ATTACHMENT_BYTES
        if request.content_length is not None and request.content_length > limit:
            raise JobError('too_large', 'Upload exceeds limit', limit_bytes=limit)
        with tempfile.TemporaryDirectory(prefix='.chat-attach-', dir=port.input_root) as temporary:
            # The suffix selects the image decoder; Pillow recognizes the actual content format.
            target = Path(temporary) / 'image.png'
            size, digest = 0, hashlib.sha256()
            with target.open('xb') as output:
                while True:
                    chunk = await request.content.read(min(256 * 1024, limit - size + 1))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise JobError('too_large', 'Upload exceeds limit', limit_bytes=limit)
                    output.write(chunk)
                    digest.update(chunk)
            async with upload_decoders:
                try:
                    info, suffix = await asyncio.to_thread(media.validate_upload, target)
                    if suffix not in ('.png', '.jpg', '.webp'):
                        raise ValueError('Only PNG, JPEG and WebP chat images are supported')
                except (OSError, ValueError, SyntaxError):
                    raise JobError('invalid_media', 'Image cannot be decoded within the upload limits') from None
            name = digest.hexdigest() + suffix
            original = await asyncio.to_thread(attachments.publish, port.input_root, target, name, request[query_key]['name'])
            return reply(dict(name=name, original_name=original, width=info['width'], height=info['height'], bytes=size), 201)

    @routes.post('/freevideo/agent/chat/attachment/release')
    @guarded
    async def chat_attachment_release(request):
        # A picture taken out of the message before sending: it goes now unless something else names it.
        name = request[body_key]['name']

        def release():
            from ..private_refs import release_attachments, user_directory
            return release_attachments(dict(input_root=port.input_root, output_root=port.output_root, user_root=user_directory(),
                                            queue=getattr(server, 'prompt_queue', None)), [name])
        return reply(dict(released=await asyncio.to_thread(release) > 0))

    @routes.get('/freevideo/agent/chat/attachment')
    @guarded
    async def chat_attachment(request):
        name = request[query_key]['name']
        try:
            path = attachments.path(port.input_root, name)
            async with upload_decoders:
                await asyncio.to_thread(attachments.read, port.input_root, name)
        except (OSError, ValueError, SyntaxError):
            raise JobError('not_found', 'No saved chat image') from None
        kind = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}[path.suffix]
        return web.FileResponse(path, headers={'Content-Type': kind, 'Cache-Control': 'private, no-store',
                                               'X-Content-Type-Options': 'nosniff'})

    def chat_attachments(values):
        result, seen = [], set()
        for i, item in enumerate(values):
            field = '/attachments/%d/name' % i
            if item['name'] in seen:
                raise specs.SpecError(contract.diagnostic(field, 'a distinct attachment name', item['name']))
            seen.add(item['name'])
            try:
                result.append(attachments.read(port.input_root, item['name']))
            except (OSError, ValueError, SyntaxError):
                error = specs.SpecError(contract.diagnostic(field, 'an existing uploaded image', item['name']))
                error.status = 400
                raise error from None
        return result

    def rewrite_from(store, sid, fold, said):
        """The user rewrites their last message: stop what was started after it and decline what it still asks.

        Jobs and films begun before it keep running. Raises when a job cannot be stopped; nothing is said then."""
        since = datetime.fromisoformat(said['at'].replace('Z', '+00:00')).timestamp()
        for row in jobs.active():
            # Where the job shows in the conversation; one not shown yet goes by when it was made.
            place = fold['jobs'].get(row['id'])
            if not (place > said['seq'] if place is not None else row.get('session') == sid and row['created_at'] >= since):
                continue
            try:
                jobs.cancel(row['id'], by='user')
            except KeyError:
                pass  # Gone already.
        for item in fold['items']:
            if item['seq'] > said['seq'] and item.get('entity') and fold['entities'].get(item['entity']) == 'production':
                try:
                    jobs.productions.pause(item['entity'], by='user')
                except JobError:
                    pass  # Finished, stopped or paused already.
        for identity, item in list(fold['asked'].items()):
            if item['seq'] > said['seq'] and item['state'] == 'asked':
                store.append(sid, dict(type='confirm', id=identity, state='declined'), by='user')

    @routes.post('/freevideo/agent/chat')
    @guarded
    async def chat_say(request):
        value = await body(request)
        def write():
            store, client = work_sessions(), chat['client']
            if store is None or client is None:
                return None
            before = store.current_for(client)
            sid = chat_session(store, value.get('session'))
            fold = chat_fold(store, sid) if sid else None
            if fold is not None and value['id'] in fold['sent']:
                seq = fold['sent'][value['id']]
                first = next(i for i in fold['items'] if i['seq'] == seq)
                return 200, dict(seq=seq, id=value['id'], at=first['at'], session=sid,
                                 read=seq <= store.read_until(sid, client), agent=agent_state())
            pictures = chat_attachments(value.get('attachments', []))
            sid = sid or store.create(client=client, by='user')['id']
            fold = fold or chat_fold(store, sid)
            revised = value.get('revises')
            if revised is not None:
                said = [i for i in fold['items'] if i['type'] == 'message' and i['role'] == 'user']
                if not said or said[-1]['seq'] != revised:
                    raise specs.SpecError(contract.diagnostic('/revises', 'the seq of the last user message (%s)' % (
                        said[-1]['seq'] if said else 'none yet'), revised))
                rewrite_from(store, sid, fold, said[-1])
            if store.stopped(sid):
                # Speaking again continues a conversation the user stopped earlier.
                store.append(sid, dict(type='control', action='resumed'), by='user')
            message = dict(type='message', text=value['text'], mid=value['id'])
            if pictures:
                message['attachments'] = pictures
            if value.get('whitebox'):
                message['whitebox'] = True
            if revised is not None:
                message['revises'] = revised
            row = store.append(sid, message, by='user')
            fold['sent'][value['id']] = row['seq']
            fold['ids'][row['seq']] = value['id']
            while len(fold['sent']) > 500:
                fold['ids'].pop(fold['sent'].pop(next(iter(fold['sent']))), None)
            chat_moved(store, before)
            return 201, dict(seq=row['seq'], id=value['id'], at=row['at'], session=sid, read=False, agent=agent_state())
        async with chat_writes, upload_decoders:
            done = await asyncio.to_thread(write)
        if done is None:
            # Nothing is kept: no agent has connected since Eclipse started, so nobody would read it.
            return chat_not_connected()
        return reply(done[1], done[0])

    @routes.post('/freevideo/agent/chat/abandon')
    @guarded
    async def chat_abandon(request):
        value = await body(request)
        def write():
            store = work_sessions()
            sid = chat_session(store, value.get('session'))
            if sid is None:
                raise JobError('not_found', 'No conversation')
            if not store.abandoned(sid):
                store.append(sid, dict(type='control', action='abandoned'), by='user')
            return dict(abandoned=True)
        return reply(await asyncio.to_thread(write))

    @routes.post('/freevideo/agent/chat/confirm')
    @guarded
    async def chat_confirm(request):
        value = await body(request)
        def write():
            store = work_sessions()
            before = chat_session(store)
            sid = chat_session(store, value.get('session'))
            if sid is None:
                raise JobError('not_found', 'No conversation')
            row = store.append(sid, dict(type='confirm', id=value['id'],
                                         state='approved' if value['approve'] else 'declined'), by='user')
            chat_moved(store, before)
            return dict(id=row['id'], state=row['state'])
        return reply(await asyncio.to_thread(write))

    @routes.get('/freevideo/agent/chat/list')
    @guarded
    async def chat_list(request):
        def read():
            from urllib.parse import quote
            store = work_sessions()
            here = chat_session(store)
            rows = store.history(chat['client']) if here else []
            listed = {row['id'] for row in rows}
            running, covers = {}, {}
            # One job snapshot supplies both counts and the first completed video, without reading session logs or files.
            for job in jobs.rows():
                sid = job.get('session')
                if sid not in listed:
                    continue
                if job['status'] in ACTIVE:
                    running[sid] = running.get(sid, 0) + 1
                if job['status'] != 'succeeded' or job['kind'] == 'image':
                    continue
                work = (job.get('result') or {}).get('library_id')
                if not isinstance(work, str) or not work:
                    continue
                finished = job.get('finished_at')
                order = (finished if finished is not None else job['created_at'], job['created_at'], job['id'])
                if sid not in covers or order < covers[sid][0]:
                    covers[sid] = (order, work)
            return dict(agent=agent_state(), here=here, unreadable=store.unreadable if store is not None else 0,
                        conversations=[dict(row, running=running.get(row['id'], 0),
                                            cover='/freevideo/library/thumbnail?id=' + quote(covers[row['id']][1], safe='')
                                            if row['id'] in covers else None) for row in rows])
        return reply(await asyncio.to_thread(read))

    @routes.post('/freevideo/agent/chat/new')
    @guarded
    async def chat_new(request):
        def write():
            store, client = work_sessions(), chat['client']
            if store is None or client is None:
                return None
            before = store.current_for(client)
            # A conversation the user has not spoken in yet is the new one already.
            if before is not None and not store.spoken(before):
                return 200, dict(session=before, agent=agent_state())
            sid = store.create(client=client, by='user')['id']
            chat_moved(store, before)
            return 201, dict(session=sid, agent=agent_state())
        done = await asyncio.to_thread(write)
        if done is None:
            return reply({'error': dict(code='not_connected', message='No agent is connected.', retryable=True,
                                        error_zh='尚未连接 Agent', error_en='No agent is connected.',
                                        details=[], next='Connect an agent in the Autopilot view, then try again.',
                                        request_id=errors.request_id())}, 409)
        return reply(done[1], done[0])

    @routes.post('/freevideo/agent/chat/rename')
    @guarded
    async def chat_rename(request):
        value = await body(request)
        def write():
            store = work_sessions()
            sid = chat_session(store, value['session'])
            if sid is None:
                raise JobError('not_found', 'No conversation')
            # An empty name gives the conversation back the first thing the user said.
            store.append(sid, dict(type='control', action='renamed', title=value['title'].strip()), by='user')
            return dict(session=sid, title=next((r['title'] for r in store.history(chat['client'], limit=None) if r['id'] == sid), None))
        return reply(await asyncio.to_thread(write))

    @routes.post('/freevideo/agent/chat/delete')
    @guarded
    async def chat_delete(request):
        value = await body(request)
        def write():
            store = work_sessions()
            before = chat_session(store)
            sid = chat_session(store, value['session'])
            if sid is None:
                raise JobError('not_found', 'No conversation')
            # Work in progress still writes into its conversation; finished videos stay in the library.
            # New work is refused first, so what is counted below cannot grow before the file goes.
            def busy(leaving=()):
                return (any(r.get('session') == sid and r['status'] in ACTIVE and r['status'] not in leaving for r in jobs.rows())
                        or any(f['session'] == sid and not f['paused']
                               for f in jobs.productions.list(status='active', limit=None)))
            stop = value.get('stop') is True
            if stop:  # The user confirmed: stop its jobs and pause its films first, as the stop button does.
                jobs.stop_session(sid)
                for _ in range(20):  # A running job takes a moment to reach its cancelled state.
                    with jobs.lock:
                        if not busy():
                            break
                    time.sleep(0.25)
            owned = jobs.session_folders(sid)  # read before its jobs are forgotten
            store.begin_delete(sid)
            try:
                with jobs.lock:  # Productions share it.
                    # After the user's stop, a job still winding down no longer holds the conversation: its
                    # writes are refused once deletion begins, so a stuck one cannot block deleting forever.
                    if busy(('cancelling',) if stop else ()):
                        raise JobError('conflict', 'Work is in progress in this conversation')
                    named = store.delete(sid)
            except BaseException:
                store.end_delete(sid)
                raise
            # Its chat pictures go too, unless another conversation, job or card still names them.
            try:
                from ..private_refs import release_attachments, user_directory
                release_attachments(dict(input_root=port.input_root, output_root=port.output_root, user_root=user_directory(),
                                         queue=getattr(server, 'prompt_queue', None)), named or [])
            except Exception:
                logging.getLogger(_LOGGER_NAME).warning('[Eclipse] Could not remove the pictures of a deleted conversation.')
            try:
                named_folders = set(getattr(store, 'folders_of_deleted', ())) | owned
                elsewhere = store.other_text(sid) + jobs.text_outside_session(sid)
                for folder in sorted(named_folders):
                    if folder not in elsewhere:
                        shutil.rmtree(port.input_root / folder, ignore_errors=True)
                        if folder.rsplit('/', 1)[-1].startswith('i-'):  # an image-editing session goes with its folder
                            try:
                                jobs.images._path(folder.rsplit('/', 1)[-1]).unlink(missing_ok=True)
                            except Exception:
                                pass
            except Exception:
                logging.getLogger(_LOGGER_NAME).warning('[Eclipse] Could not remove the files of a deleted conversation.')
            try:
                jobs.productions.delete_session(sid)  # its finished films (script, shots) go before the jobs they name
            except Exception:
                logging.getLogger(_LOGGER_NAME).warning('[Eclipse] Could not remove the films of a deleted conversation.')
            try:
                jobs.forget_session(sid)  # its finished jobs, with their prompts, go with it
            except Exception:
                logging.getLogger(_LOGGER_NAME).warning('[Eclipse] Could not remove the jobs of a deleted conversation.')
            chat['folds'].pop(sid, None)  # The page cache held its whole text.
            chat_moved(store, before)
            return dict(deleted=sid, here=chat_session(store), agent=agent_state())
        return reply(await asyncio.to_thread(write))

    @routes.get('/freevideo/agent/chat/video')
    @guarded
    async def chat_video(request):
        # The finished video of a work, for the local page to play in the conversation.
        path = await asyncio.to_thread(port.library_video, request[query_key]['id'])
        return web.FileResponse(path, headers={'Content-Type': 'video/mp4', 'Cache-Control': 'private, no-store'})

    ctx.activity_item = activity_item
    ctx.agent_state = agent_state
    ctx.chat_attachments = chat_attachments
    ctx.chat_text = chat_text
    ctx.link_state = link_state
