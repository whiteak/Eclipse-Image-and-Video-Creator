"""Keeping work safe while nobody watches (6 Dec 2026, roadmap item 13).

Phone notices: when a film is ready or stops, a short line is sent to a notification address the user set, such as an
ntfy topic (https://ntfy.sh/<topic>, read by the free ntfy phone app). Only the film's title and what happened are
sent. Nothing is sent until an address is set.

Backups: once a day (and when asked) the things that cannot be made again are copied to a folder the user picked:
cast cards with their pictures and voices, films' scripts and records, brand presets, LoRAs, the editor's projects
(with their imported media, pictures and LUTs), finished masters, and the sound and music made here. Only new or changed
files are copied, so a backup after the first is quick; nothing in the backup folder is ever deleted.

Settings live in ~/.eclipse/keeping.json: {"notify_url": "https://ntfy.sh/...", "backup_folder": "D:\\Eclipse-backup"}.
"""
import json
import logging
import os
from pathlib import Path
import shutil
import threading
import time

BACKUP_EVERY = 24 * 3600
FIRST_BACKUP = 15 * 60      # after a start, the first daily backup waits this long (start-up work goes first)
NOTIFY_SECONDS = 10


def settings_file():
    return Path(os.environ.get('ECLIPSE_HOME') or Path.home() / '.eclipse') / 'keeping.json'


def settings():
    try:
        value = json.loads(settings_file().read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(value):
    """Keeps notify_url (https only, or empty) and backup_folder (an absolute folder, or empty); returns what was kept."""
    current = settings()
    if 'notify_url' in value:
        url = str(value.get('notify_url') or '').strip()
        if url and (not url.startswith('https://') or len(url) > 500 or any(c.isspace() for c in url)):
            raise ValueError('The notice address must start with https:// (for example https://ntfy.sh/your-topic)')
        current['notify_url'] = url
    if 'backup_folder' in value:
        folder = str(value.get('backup_folder') or '').strip()
        if folder and not Path(folder).expanduser().is_absolute():
            raise ValueError('Give the backup folder as a full path, for example D:\\Eclipse-backup')
        current['backup_folder'] = folder
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=1), encoding='utf-8')
    return current


def notify(title, message, *, url=None, wait=False):
    """Sends one notice (ntfy style: the message as the body, the title as a header). Returns True when sent, False when
    no address is set or sending failed. Runs on its own thread unless wait."""
    url = url if url is not None else settings().get('notify_url')
    if not url:
        return False

    def send():
        import urllib.request
        request = urllib.request.Request(url, data=str(message)[:1000].encode('utf-8'), method='POST',
                                         headers={'Title': str(title)[:120].encode('ascii', 'replace').decode('ascii'),
                                                  'User-Agent': 'Eclipse'})
        try:
            with urllib.request.urlopen(request, timeout=NOTIFY_SECONDS) as response:
                return 200 <= response.status < 300
        except Exception as error:   # noqa: BLE001 - a notice that cannot be sent never stops a film
            logging.getLogger(__name__).warning('[Eclipse] Notice not sent (%s)', type(error).__name__)
            return False
    if wait:
        return send()
    threading.Thread(target=send, daemon=True, name='eclipse-notice').start()
    return True


def sources(output_root, input_root, loras=None):
    """(name in the backup, folder) for everything worth keeping."""
    output_root, input_root = Path(output_root), Path(input_root)
    rows = [('cast-cards', output_root / 'FreeVideo' / '.agent' / 'jobs' / 'cast'),
            ('films', output_root / 'FreeVideo' / '.agent' / 'jobs' / 'productions'),
            ('cast-media', input_root / 'freevideo' / 'agent'),
            ('brands', input_root / 'eclipse-brands'),
            ('lora-studio', input_root / 'lora-studio'),
            # Added 9 Dec 2026 (audit): edits, finished masters and made sound were lost with the drive.
            ('editor', output_root / 'FreeVideo' / '.editor'),
            ('finished', output_root / 'finished'),
            ('sound', output_root / 'freevideo-sound'),
            ('music', output_root / 'freevideo-music')]
    for index, folder in enumerate(loras or ()):
        rows.append(('loras' if not index else 'loras-%d' % (index + 1), Path(folder)))
    return rows


def backup(output_root, input_root, folder, *, loras=None, stop=lambda: False):
    """Copies new and changed files into folder/<name>/...; returns {copied, kept, bytes, seconds, missing}."""
    started, target = time.monotonic(), Path(folder).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    copied = kept = size = 0
    missing = []
    for name, source in sources(output_root, input_root, loras):
        if not source.is_dir():
            missing.append(name)
            continue
        for path in source.rglob('*'):
            if stop():
                raise InterruptedError('stopped')
            if not path.is_file() or path.name.endswith(('.part', '.partial', '.tmp')) or '.part.' in path.name:
                continue
            out = target / name / path.relative_to(source)
            try:
                stat = path.stat()
                if out.is_file():
                    there = out.stat()
                    if there.st_size == stat.st_size and int(there.st_mtime) >= int(stat.st_mtime):
                        kept += 1
                        continue
                out.parent.mkdir(parents=True, exist_ok=True)
                partial = out.with_name(out.name + '.copying')
                shutil.copy2(path, partial)
                partial.replace(out)
                copied, size = copied + 1, size + stat.st_size
            except OSError as error:
                logging.getLogger(__name__).warning('[Eclipse] Backup skipped %s (%s)', path.name, error)
    result = dict(copied=copied, kept=kept, bytes=size, seconds=round(time.monotonic() - started, 1), missing=missing,
                  at=time.strftime('%Y-%m-%d %H:%M'))
    try:
        (target / 'last-backup.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    except OSError:
        pass
    return result


def restore(output_root, input_root, folder, *, loras=None, stop=lambda: False):
    """Copies a backup back into Eclipse's folders: files this computer lacks, and files the backup holds a newer copy
    of. Nothing here is deleted and a newer file here is kept, so it is safe on the PC that made the backup and is how
    a new install (another PC) gets the cast, films, brands and LoRAs. Returns {copied, kept, bytes, seconds}."""
    started, source = time.monotonic(), Path(folder).expanduser()
    if not (source / 'last-backup.json').is_file():
        raise ValueError('That folder holds no Eclipse backup')
    copied = kept = size = 0
    for name, target in sources(output_root, input_root, loras):
        root = source / name
        if not root.is_dir():
            continue
        for path in root.rglob('*'):
            if stop():
                raise InterruptedError('stopped')
            if not path.is_file() or path.name.endswith('.copying'):
                continue
            out = target / path.relative_to(root)
            try:
                stat = path.stat()
                if out.is_file() and int(out.stat().st_mtime) >= int(stat.st_mtime):
                    kept += 1
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                partial = out.with_name(out.name + '.copying')
                shutil.copy2(path, partial)
                partial.replace(out)
                copied, size = copied + 1, size + stat.st_size
            except OSError as error:
                logging.getLogger(__name__).warning('[Eclipse] Restore skipped %s (%s)', path.name, error)
    return dict(copied=copied, kept=kept, bytes=size, seconds=round(time.monotonic() - started, 1))


def last_backup():
    folder = settings().get('backup_folder')
    if not folder:
        return None
    try:
        return json.loads((Path(folder).expanduser() / 'last-backup.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


class Daily:
    """Runs the backup once a day while Eclipse is open, when a backup folder is set."""
    def __init__(self, roots):
        self.roots, self.lock, self.stopped = roots, threading.Lock(), threading.Event()

    def run_now(self):
        folder = settings().get('backup_folder')
        if not folder:
            raise ValueError('Pick a backup folder first')
        if not self.lock.acquire(blocking=False):
            raise ValueError('A backup is already running')
        try:
            output_root, input_root, loras = self.roots()
            return backup(output_root, input_root, folder, loras=loras, stop=self.stopped.is_set)
        finally:
            self.lock.release()

    def restore_now(self):
        folder = settings().get('backup_folder')
        if not folder:
            raise ValueError('Pick the backup folder first')
        if not self.lock.acquire(blocking=False):
            raise ValueError('A backup is already running')
        try:
            output_root, input_root, loras = self.roots()
            return restore(output_root, input_root, folder, loras=loras, stop=self.stopped.is_set)
        finally:
            self.lock.release()

    def start(self):
        def loop():
            if self.stopped.wait(FIRST_BACKUP):
                return
            while not self.stopped.is_set():
                try:
                    if settings().get('backup_folder'):
                        self.run_now()
                except Exception as error:   # noqa: BLE001 - tried again tomorrow
                    logging.getLogger(__name__).warning('[Eclipse] Daily backup failed: %s', error)
                if self.stopped.wait(BACKUP_EVERY):
                    return
        threading.Thread(target=loop, daemon=True, name='eclipse-backup').start()


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_eclipse_keeping', False):
        return
    server._eclipse_keeping = True

    def roots():
        try:
            loras = list(folder_paths.get_folder_paths('loras'))
        except Exception:   # noqa: BLE001 - no LoRA folder known
            loras = []
        return folder_paths.get_output_directory(), folder_paths.get_input_directory(), loras
    daily = Daily(roots)
    daily.start()

    def guard(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.get('/freevideo/keeping')
    async def read(request):
        guard(request)
        value = settings()
        return web.json_response(dict(notify_url=value.get('notify_url', ''), backup_folder=value.get('backup_folder', ''),
                                      last_backup=last_backup()), headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/keeping')
    async def write(request):
        guard(request)
        try:
            return web.json_response(save_settings(await request.json()))
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    @server.routes.post('/freevideo/keeping/test')
    async def test(request):
        guard(request)
        sent = await asyncio.to_thread(notify, 'Eclipse', 'Notices from Eclipse will arrive here.', wait=True)
        return web.json_response(dict(sent=bool(sent)), status=200 if sent else 409)

    @server.routes.post('/freevideo/keeping/backup')
    async def back_up(request):
        guard(request)
        try:
            return web.json_response(await asyncio.to_thread(daily.run_now))
        except ValueError as error:
            return web.json_response(dict(error=str(error)), status=409)
        except OSError as error:
            return web.json_response(dict(error='Could not back up: %s' % error), status=409)

    @server.routes.post('/freevideo/keeping/restore')
    async def restore_route(request):
        guard(request)
        try:
            return web.json_response(await asyncio.to_thread(daily.restore_now))
        except ValueError as error:
            return web.json_response(dict(error=str(error)), status=409)
        except OSError as error:
            return web.json_response(dict(error='Could not restore: %s' % error), status=409)
