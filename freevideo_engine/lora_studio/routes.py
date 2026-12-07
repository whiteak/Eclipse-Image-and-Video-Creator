"""HTTP routes of LoRA Studio under /freevideo/lora-studio, and the page itself.

The page is served from this package (not from the node's web folder) so ComfyUI does not load it as an extension.
Every write needs the page token from /api/info in the X-FreeVideo-Lora header, like the image and prompt routes.
"""
import asyncio
import io
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from . import autocheck, captions, export, images, plans, store as store_module, training

PAGE = Path(__file__).resolve().parent / 'page'
STATIC = {'app.js': 'text/javascript', 'app.css': 'text/css', 'index.html': 'text/html'}
UPLOAD_LIMIT = 40 * 1024 * 1024
BODY_LIMIT = 1024 * 1024
PAGE_FOLDER = 'freevideo-image-ref'   # The image routes accept references from here and tidy them after the job.
log = logging.getLogger(__name__)


class Context:
    def __init__(self, folders, server=None):
        self.folders = folders
        self.server = server
        self.store = store_module.Store(folders.get_input_directory())
        self.runner = training.Runner()
        port = lambda: 'http://127.0.0.1:%d' % getattr(server, 'port', 8188)
        self.autocheck = autocheck.AutoCheck(self, port)

    def versions_taken(self, name, rows, link):
        """Every version number a name already has: sets ("Scarlett v6c" counts as 6), the card's linked LoRA and the
        LoRA and training folders, which hold versions trained outside the studio (a v7 must not land in v5's folder)."""
        sets = re.compile(r'^%s(?: v(\d+)[a-z]*)?$' % re.escape(name), re.I)
        files = re.compile(r'^%s[ _-]?v(\d+)' % re.escape(re.sub(r'\s+', '_', name)), re.I)
        found = [int(m.group(1) or 1) for m in (sets.match(' '.join(str(row.get('name', '')).split())) for row in rows) if m]
        names = [str(link.get('lora') or '').replace('\\', '/').rsplit('/', 1)[-1]]
        for root in (lambda: Path(self.loras_root()) / 'lora-studio', self.output_root):
            try:
                names += [entry.name for entry in root().iterdir()]
            except (OSError, ValueError):
                continue
        found += [int(m.group(1)) for m in map(files.match, names) if m]
        return found

    # Folders ----------------------------------------------------------------------------------------------
    def loras_root(self):
        roots = self.folders.get_folder_paths('loras')
        if not roots:
            raise ValueError('no_lora_folder')
        return roots[0]

    def output_root(self):
        return Path(self.folders.get_output_directory()) / 'lora-studio'

    def lora_listed_name(self, file_name):
        """The name ComfyUI's LoRA list uses for a file in lora-studio/ (separators differ between systems)."""
        try:
            for name in self.folders.get_filename_list('loras'):
                if name.replace('\\', '/') == 'lora-studio/' + file_name:
                    return name
        except Exception:
            pass
        return 'lora-studio/' + file_name

    # Trainer discovery ------------------------------------------------------------------------------------
    def trainer(self):
        settings = self.store.settings()
        folder = settings.get('ai_toolkit_dir') or self.guess_ai_toolkit()
        python = settings.get('ai_toolkit_python') or ''
        if folder and not python:
            for candidate in (Path(folder) / 'venv' / 'Scripts' / 'python.exe', Path(folder) / 'venv' / 'bin' / 'python',
                              Path(folder) / '.venv' / 'Scripts' / 'python.exe', Path(folder) / '.venv' / 'bin' / 'python'):
                if candidate.is_file():
                    python = str(candidate)
                    break
        ok = bool(folder) and (Path(folder) / 'run.py').is_file() and bool(python) and Path(python).is_file()
        h3 = bool(folder) and (Path(folder) / 'extensions_built_in' / 'diffusion_models' / 'minimax_h3').is_dir()
        return dict(folder=folder or '', python=python, ready=ok, h3=h3, models_dir=settings.get('models_dir', ''),
                    musubi_dir=settings.get('musubi_dir', ''))

    @staticmethod
    def guess_ai_toolkit():
        for candidate in (Path('C:/Projects/ai-toolkit'), Path.home() / 'ai-toolkit', Path('C:/ai-toolkit')):
            if (candidate / 'run.py').is_file():
                return str(candidate)
        return ''

    # GPU --------------------------------------------------------------------------------------------------
    @staticmethod
    def vram_gb():
        """The card's size, for how much of H3 the trainer keeps in system memory."""
        try:
            import torch
            return torch.cuda.get_device_properties(0).total_memory / 1024 ** 3 if torch.cuda.is_available() else None
        except Exception:
            return None

    def gpu_busy(self):
        try:
            running, pending = self.server.prompt_queue.get_current_queue()
            return bool(running or pending)
        except Exception:
            return False

    def add_face_crops(self, body):
        """Close-ups cut from the set's own pictures, so the face is large in some training pictures."""
        dataset = self.store.get(body.get('dataset'))
        if dataset['kind'] != 'character':
            raise ValueError('invalid_kind')
        done = {note[5:] for row in dataset['items'] for note in row.get('notes') or () if note.startswith('from:')}
        added, skipped = 0, 0
        for row in list(dataset['items']):
            if (row.get('source') == 'reg' or row.get('excluded') or row['id'] in done
                    or 'face_crop' in (row.get('notes') or ())):
                continue
            path = self.store.item_path(dataset['id'], row)
            faces = find_faces(path.read_bytes())
            if not faces:
                skipped += 1
                continue
            best = max(faces, key=lambda f: (f['box'][2] - f['box'][0]) * (f['box'][3] - f['box'][1]))
            image = images.open_image(path.read_bytes())
            for label, crop in images.face_crops(image, best['box']):
                buffer = io.BytesIO()
                crop.save(buffer, format='PNG')
                if not find_faces(buffer.getvalue()):
                    skipped += 1  # the source's face was a false find: a crop with no face teaches nothing
                    continue
                result = self.store.add_image(dataset['id'], images.fit(crop), source=row.get('source') or 'import',
                                              notes=('face_crop', label, 'from:' + row['id']), dedupe=True)
                if not result.get('duplicate_of'):
                    added += 1
        return dict(added=added, no_face=skipped, dataset=self.store.get(dataset['id']))

    SHINY = 0.03   # deshine.shine_share above this: the picture's skin is lowered

    def lower_shine(self, body):
        """Tone down oily AI skin shine in a character set's pictures (CPU), so the LoRA doesn't learn it. Each
        changed picture's original is kept beside the set (originals/<item>.png); undo=True puts them back."""
        from . import deshine
        dataset = self.store.get(body.get('dataset'))
        if dataset['kind'] != 'character':
            raise ValueError('invalid_kind')
        keep = self.store.root / dataset['id'] / 'originals'
        changed, matte, restored, shares = 0, 0, 0, []
        for row in list(dataset['items']):
            if row.get('source') == 'reg' or row.get('excluded'):
                continue
            path, original = self.store.item_path(dataset['id'], row), keep / ('%s.png' % row['id'])
            if body.get('undo'):
                if original.is_file() and 'shine_lowered' in (row.get('notes') or ()):
                    image = images.open_image(original.read_bytes())
                    self.store.replace_image(dataset['id'], row['id'], image, 'shine_restored', drop=('shine_lowered',))
                    original.unlink()
                    restored += 1
                continue
            if 'shine_lowered' in (row.get('notes') or ()):
                continue
            image = images.open_image(path.read_bytes())
            before = deshine.shine_share(image)
            if before <= self.SHINY:
                matte += 1
                continue
            lowered = deshine.matte(image)
            keep.mkdir(parents=True, exist_ok=True)
            if not original.exists():
                original.write_bytes(path.read_bytes())
            self.store.replace_image(dataset['id'], row['id'], lowered, 'shine_lowered', drop=('shine_restored',))
            shares.append([round(before, 3), round(deshine.shine_share(lowered), 3)])
            changed += 1
        return dict(changed=changed, already_matte=matte, restored=restored, shares=shares,
                    dataset=self.store.get(dataset['id']))

    def free_for_pictures(self, body=None):
        """Make room for the picture model: the video model, ComfyUI's idle models and the prompt model let go (a picture
        failed with no_memory on Jason's PC while the video model was still resident). Nothing running is touched."""
        if self.runner.status().get('phase') == 'running':
            raise ValueError('training_running')
        if self.gpu_busy():
            raise ValueError('gpu_busy')
        return dict(released=self.release_gpu(skip=('image',)))

    def release_gpu(self, skip=()):
        """Hand the card to the trainer: ComfyUI's idle models, the image worker, the prompt model, the video model."""
        released = []
        def comfy():
            from ..comfy_residency import release_native
            release_native(self.server, timeout=20)

        def image():
            from ..image_gen.service import release_idle_worker
            release_idle_worker(self.server)

        def prompt():
            from ..prompt_vlm.service import stop_prestart_for_generation
            stop_prestart_for_generation(self.server)

        def video():
            from ..resident_process import OWNER
            OWNER.release_idle('lora_training')

        steps = (('comfy', comfy), ('image', image), ('prompt', prompt), ('video', video))
        for name, step in steps:
            if name in skip:
                continue
            try:
                step()
                released.append(name)
            except Exception as error:
                log.info('[Eclipse] LoRA Studio could not release %s before training: %s', name, error)
        return released

    # Actions ----------------------------------------------------------------------------------------------
    def info(self):
        try:
            self.reconcile()
        except Exception as error:  # noqa: BLE001 - the page opens either way
            log.info('[Eclipse] LoRA Studio could not check runs left from before a restart: %s', error)
        return dict(kinds=list(plans.KINDS), shapes=list(plans.SHAPES), trial_shapes=list(plans.TRIAL_SHAPES),
                    plans={key: plans.page_plan(key) for key in plans.PLANS},
                    defaults=store_module.DEFAULT_SETTINGS, kind_defaults=store_module.KIND_SETTINGS,
                    trainer=self.trainer(), training=self.runner.status(),
                    layouts=list(export.LAYOUTS), drift_limit=captions.DRIFT_LIMIT, page_folder=PAGE_FOLDER)

    # Runs left over from before a restart ---------------------------------------------------------------
    STILL_WRITING = 15 * 60   # a run whose log changed this recently may still be training outside Eclipse

    def reconcile(self, now=None):
        """Settle runs that were training when Eclipse stopped. The trainer runs as its own process and can finish
        after Eclipse has gone, but then nobody installed or linked its LoRA and the set said "running" for ever.
        A run whose final file is there is finished now (installed, linked, noticed); one still writing its log is
        left alone; any other is marked stopped, its step saves kept for Use & test."""
        import time
        if self.runner.busy():
            return []
        current = (self.runner.run or {}).get('id')
        now = time.time() if now is None else now
        self.outside = None
        settled = []
        for row in self.store.list():
            try:
                dataset = self.store.get(row['id'])
            except ValueError:
                continue
            for run in dataset.get('runs') or ():
                if run.get('phase') != 'running' or run.get('id') == current or not run.get('id'):
                    continue
                output = run.get('output')
                rows = training.checkpoints(output) if output and Path(output).is_dir() else []
                log_file = self.store.root / dataset['id'] / 'runs' / str(run['id']) / 'log.txt'
                try:
                    quiet = now - log_file.stat().st_mtime
                except OSError:
                    quiet = None
                if any(r['final'] for r in rows):
                    self.finished(dict(dataset=dataset['id'], id=run['id'], phase='complete', output=output,
                                       steps=run.get('steps')))
                    settled.append((dataset['id'], run['id'], 'complete'))
                elif quiet is not None and quiet < self.STILL_WRITING:
                    self.outside = (dataset['id'], run['id'])   # a trainer from before the restart is still going
                    continue
                else:
                    self.store.record(dataset['id'], 'runs', dict(run, phase='stopped', ended_at=store_module.now(),
                                      error='stopped_by_restart', saves=sum(1 for r in rows if r['step'])))
                    settled.append((dataset['id'], run['id'], 'stopped'))
        return settled

    # Start from a cast card ---------------------------------------------------------------------------------
    # A scene card is a place: its set is an object set shaped as a building (streets, corners, by day and night).
    CARD_KINDS = {'character': 'character', 'prop': 'object', 'setting': 'object'}

    def read_card(self, cast_id):
        """A cast card as the cast library keeps it (read only), or ValueError('unknown_card')."""
        if not isinstance(cast_id, str) or not cast_id.isalnum() or len(cast_id) > 32:
            raise ValueError('unknown_card')
        path = Path(self.folders.get_output_directory()) / 'FreeVideo' / '.agent' / 'jobs' / 'cast' / ('%s.json' % cast_id)
        try:
            card = json.loads(path.read_text(encoding='utf-8')).get('card') or {}
        except (OSError, ValueError, AttributeError):
            raise ValueError('unknown_card') from None
        if card.get('id') != cast_id:
            raise ValueError('unknown_card')
        return card

    @staticmethod
    def class_word_of(text):
        words = set(re.findall(r'[a-z]+', (text or '').lower()))
        if words & {'woman', 'girl', 'lady', 'female', 'she', 'her'}:
            return 'woman'
        if words & {'man', 'boy', 'gentleman', 'male', 'he', 'his'}:
            return 'man'
        return 'person'

    def from_card(self, body):
        """A new training set made from a cast card: its name, description and pictures, already tied to the card so
        the trained LoRA links itself and @Name brings it. A card that already has a set opens that one, unless a
        new version is asked for (a new outfit or a better set); the old LoRA stays linked until the new one is in."""
        card = self.read_card(body.get('cast_id'))
        kind = self.CARD_KINDS.get(card.get('kind'))
        if kind is None:
            raise ValueError('invalid_kind')
        link = self.store.links().get(card['id'])
        link = link if isinstance(link, dict) else {}
        rows = self.store.list()
        if not body.get('new_version'):
            known = [row for row in rows if row['id'] == link.get('dataset')]
            claimed = [row for row in rows if (row.get('lora') or {}).get('cast_id') == card['id']]
            for row in known + claimed:
                return dict(dataset=self.store.get(row['id']), existing=True)
        name = ' '.join((card.get('name') or 'Untitled').split())[:60]
        versions = self.versions_taken(name, rows, link)
        description = body.get('description') if isinstance(body.get('description'), str) else card.get('description') or ''
        value = self.store.create(dict(kind=kind, **({'shape': 'building'} if card.get('kind') == 'setting' else {}), name='%s v%d' % (name, max(versions) + 1) if versions else name,
                                       description=description.strip()[:1000],
                                       # A new version keeps the card's trigger word, so prompts written for it still work.
                                       trigger=link.get('trigger') if body.get('new_version') else None,
                                       class_word=self.class_word_of('%s %s' % (name, description)) if kind == 'character' else None))
        root = Path(self.folders.get_input_directory()).resolve()
        added, missing, front = 0, 0, None
        for picture in card.get('images') or ():
            name_ = ((picture or {}).get('media') or {}).get('file')
            path = (root / name_).resolve() if isinstance(name_, str) else None
            if path is None or not path.is_relative_to(root) or not path.is_file():
                missing += 1
                continue
            data = path.read_bytes()
            try:
                faces = find_faces(data) if kind == 'character' else None
                image, notes = images.prepare(data, kind, faces, True)
            except Exception as error:  # noqa: BLE001 - one unreadable picture does not stop the set
                log.info('[Eclipse] LoRA Studio skipped a card picture: %s', error)
                missing += 1
                continue
            result = self.store.add_image(value['id'], image, source='import', notes=tuple(notes) + ('from_card',))
            if result.get('item'):
                added += 1
                if picture.get('label') == 'front' and front is None:
                    front = result['item']['id']
        if front:
            self.store.update(value['id'], dict(reference=front))
        self.store.set_lora(value['id'], dict(cast_id=card['id'], strength=1.0, recipe=self.carried_recipe(card['id'])))
        return dict(dataset=self.store.get(value['id']), existing=False, added=added, missing=missing)

    # Bring in a training folder made outside a set --------------------------------------------------------
    PICTURE_TYPES = ('.png', '.jpg', '.jpeg', '.webp')

    def outside_folders(self, body=None):
        """Training folders (pictures with .txt captions) under <output>/lora-studio that no set holds: exports and
        folders trained by hand. Scarlett v5-v6c were trained from such folders and no set knew of them (7 Dec 2026)."""
        root = self.output_root()
        rows = []
        held = {export.safe_name(row.get('name') or '') + '-' for row in self.store.list()}
        if root.is_dir():
            for folder in sorted(p for p in root.iterdir() if p.is_dir()):
                images_dir = folder / 'images' if (folder / 'images').is_dir() else folder
                pictures = [p for p in images_dir.iterdir() if p.suffix.lower() in self.PICTURE_TYPES]
                if not pictures:
                    continue
                captioned = sum(1 for p in pictures if p.with_suffix('.txt').is_file())
                final = [r for r in training.checkpoints(folder / 'output') if r['final']] if (folder / 'output').is_dir() else []
                rows.append(dict(name=folder.name, pictures=len(pictures), captioned=captioned,
                                 held=any(folder.name.startswith(prefix) for prefix in held),
                                 trained=bool(final), modified=max(p.stat().st_mtime for p in pictures)))
        rows.sort(key=lambda row: row['modified'], reverse=True)
        return dict(folders=rows)

    def import_folder(self, body):
        """A set made from a training folder under <output>/lora-studio: its pictures and captions (the trigger and
        class word taken off the front, as a set keeps them), the trigger word the captions share, and the card to
        link when one is given."""
        name = body.get('folder')
        root = self.output_root().resolve()
        if not isinstance(name, str) or not name or '/' in name or '\\' in name or name in ('.', '..'):
            raise ValueError('invalid_request')
        folder = (root / name).resolve()
        if folder.parent != root or not folder.is_dir():
            raise ValueError('invalid_request')
        images_dir = folder / 'images' if (folder / 'images').is_dir() else folder
        pictures = sorted(p for p in images_dir.iterdir() if p.suffix.lower() in self.PICTURE_TYPES)
        if not pictures:
            raise ValueError('empty_dataset')
        texts = {p: (p.with_suffix('.txt').read_text(encoding='utf-8', errors='replace').strip() if p.with_suffix('.txt').is_file() else '')
                 for p in pictures}
        leads = [t.split(',')[0].strip() for t in texts.values() if t]
        lead = max(set(leads), key=leads.count) if leads else ''
        words = lead.split()
        trigger = words[0] if words and leads.count(lead) * 2 >= len(leads) else None
        class_word = ' '.join(words[1:]) if trigger and len(words) > 1 else None
        card = self.read_card(body['cast_id']) if body.get('cast_id') else None
        kind = self.CARD_KINDS.get(card.get('kind'), 'character') if card else body.get('kind', 'character')
        label = re.sub(r'-(ai-toolkit|musubi|kohya)$', '', name).replace('_', ' ').strip() or name
        value = self.store.create(dict(kind=kind, name=label[:60], trigger=trigger, class_word=class_word,
                                       description=(card or {}).get('description') or '',
                                       **({'shape': 'building'} if card and card.get('kind') == 'setting' else {})))
        added = 0
        for path in pictures:
            image, notes = images.prepare(path.read_bytes(), 'style', None, False)   # as it was trained: no new crop
            result = self.store.add_image(value['id'], image, source='import', notes=tuple(notes) + ('from_folder',), dedupe=False)
            item = result.get('item')
            if not item:
                continue
            added += 1
            caption = texts[path]
            if lead and caption.startswith(lead):
                caption = caption[len(lead):].lstrip(' ,')
            if caption:
                self.store.update_item(value['id'], item['id'], dict(caption=caption, edited=True))
        settings = {}
        config = folder / 'config.yaml'
        if config.is_file():   # what it was trained with, so a retrain starts from the same recipe
            text = config.read_text(encoding='utf-8', errors='replace')
            for key, pattern in (('rank', r'\blinear:\s*(\d+)'), ('alpha', r'\blinear_alpha:\s*(\d+)'),
                                 ('steps', r'\bsteps:\s*(\d+)'), ('resolution', r'resolution:\s*\[(\d+)')):
                found = re.search(pattern, text)
                if found:
                    settings[key] = int(found.group(1))
        if settings:
            self.store.update(value['id'], dict(settings=settings))
        if (folder / 'output').is_dir() and training.checkpoints(folder / 'output'):
            # Its trained files count as the set's run, so Use & test can compare and use them.
            self.store.record(value['id'], 'runs', dict(id='imported', phase='complete', ended_at=store_module.now(),
                                                        output=str(folder / 'output'), steps=settings.get('steps')))
        if card:
            self.store.set_lora(value['id'], dict(cast_id=card['id'], strength=1.0, recipe=self.carried_recipe(card['id'])))
        return dict(dataset=self.store.get(value['id']), added=added)

    # Trainer setup from the page ----------------------------------------------------------------------------
    def setup_log(self):
        return self.store.root / 'trainer-setup.log'

    def trainer_install(self, body):
        """Install or update ai-toolkit with scripts/install-lora-trainer.ps1, as its own process; the page follows
        the log. Windows only (the script is PowerShell)."""
        if sys.platform != 'win32':
            raise ValueError('setup_windows_only')
        if getattr(self, 'setup', None) is not None and self.setup.poll() is None:
            return self.trainer_install_status()
        if self.runner.busy():
            raise ValueError('training_running')
        script = Path(__file__).resolve().parents[2] / 'scripts' / 'install-lora-trainer.ps1'
        if not script.is_file():
            raise ValueError('setup_missing')
        target = self.trainer()['folder'] or 'C:\\Projects\\ai-toolkit'
        self.store.root.mkdir(parents=True, exist_ok=True)
        log_file = open(self.setup_log(), 'wb', buffering=0)
        try:
            self.setup = subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script), '-Target', target],
                                          stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        finally:
            log_file.close()
        self.setup_target = target
        return self.trainer_install_status()

    def trainer_install_status(self, body=None):
        process = getattr(self, 'setup', None)
        try:
            tail = self.setup_log().read_text(encoding='utf-8', errors='replace').splitlines()[-12:]
        except OSError:
            tail = []
        phase = 'idle' if process is None else 'running' if process.poll() is None else 'done' if process.returncode == 0 else 'failed'
        if phase == 'done' and not self.store.settings().get('ai_toolkit_dir') and getattr(self, 'setup_target', ''):
            self.store.save_settings(dict(ai_toolkit_dir=self.setup_target))
        return dict(phase=phase, tail='\n'.join(tail), trainer=self.trainer())

    def hf_login(self, body):
        """Log the trainer's Python in to Hugging Face with a Read token (the H3 files may need the licence accepted).
        The token goes to Hugging Face's own login and is not kept by Eclipse."""
        token = body.get('token')
        if not isinstance(token, str) or not re.fullmatch(r'hf_[A-Za-z0-9]{20,80}', token.strip()):
            raise ValueError('invalid_token')
        python = self.trainer()['python']
        if not python:
            raise ValueError('trainer_missing')
        done = subprocess.run([python, '-c', 'import sys; from huggingface_hub import login; login(token=sys.stdin.read().strip())'],
                              input=token.strip(), capture_output=True, text=True, timeout=120,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if done.returncode != 0:
            raise ValueError('hf_login_failed')
        return dict(ok=True)

    def carried_recipe(self, cast_id):
        """The card's current recipe (outfit words, size, first-frame stills) for a set that will take over the card,
        so a new version or a brought-in folder keeps what @Name already brings."""
        link = self.store.links().get(cast_id)
        if not isinstance(link, dict):
            return {}
        recipe = {}
        if link.get('prompt_suffix'):
            recipe['prompt_suffix'] = link['prompt_suffix']
        if isinstance(link.get('size'), list):
            recipe['size'] = list(link['size'])
        if isinstance(link.get('first_frames'), dict):
            recipe['first_frames'] = dict(link['first_frames'])
        return recipe

    def card_lora(self, body):
        """What the Cast page shows for a card: its LoRA, outfit words and set, and a run in progress."""
        cast_id = body.get('cast_id')
        link = self.store.links().get(cast_id) if isinstance(cast_id, str) else None
        sets = [row for row in self.store.list() if (row.get('lora') or {}).get('cast_id') == cast_id]
        status = self.runner.status()
        dataset_ids = {row['id'] for row in sets} | ({link.get('dataset')} if isinstance(link, dict) else set())
        training_now = status if status.get('phase') == 'running' and status.get('dataset') in dataset_ids else None
        # The pictures of the card's set (the linked one first), so the card can take one as its own picture.
        pictures = []
        order = ([link.get('dataset')] if isinstance(link, dict) else []) + [row['id'] for row in sets]
        for identity in dict.fromkeys(i for i in order if i):
            try:
                value = self.store.get(identity)
            except ValueError:
                continue
            pictures = [row['input'] for row in value['items'] if row.get('source') != 'reg' and not row.get('excluded')
                        and 'face_crop' not in (row.get('notes') or ())][:60]
            if pictures:
                break
        return dict(link=link if isinstance(link, dict) else None, pictures=pictures,
                    sets=[dict(id=row['id'], name=row['name'], count=row['count'], lora=(row.get('lora') or {}).get('name'))
                          for row in sets],
                    training=dict(step=training_now.get('step'), total=training_now.get('total'),
                                  eta_seconds=training_now.get('eta_seconds'), dataset=training_now.get('dataset'))
                    if training_now else None)

    def stage(self, body):
        """Copy a dataset picture to where the image routes take references from; they remove it after the job."""
        dataset = self.store.get(body.get('dataset'))
        item = next((row for row in dataset['items'] if row['id'] == body.get('item')), None)
        if item is None:
            raise ValueError('invalid_item')
        folder = Path(self.folders.get_input_directory()) / PAGE_FOLDER
        folder.mkdir(exist_ok=True)
        name = '%s.png' % uuid.uuid4()
        shutil.copyfile(self.store.item_path(dataset['id'], item), folder / name)
        return dict(file='%s/%s' % (PAGE_FOLDER, name))

    def _input_file(self, name, folders=('freevideo-image', PAGE_FOLDER)):
        root = Path(self.folders.get_input_directory()).resolve()
        if not isinstance(name, str) or '\\' in name or '..' in name.split('/') or ':' in name:
            raise ValueError('invalid_media')
        folder, _, leaf = name.rpartition('/')
        if folder not in folders or not leaf:
            raise ValueError('invalid_media')
        path = (root / name).resolve()
        if path.parent != (root / folder).resolve() or not path.is_file():
            raise ValueError('invalid_media')
        return path

    def adopt(self, body):
        """Take a picture the image model made (freevideo-image/<name>) into the dataset, in a slot."""
        path = self._input_file(body.get('file'))
        image = images.fit(images.open_image(str(path)))
        source = body.get('source', 'generated')
        return self.store.add_image(body.get('dataset'), image, source=source, slot=body.get('slot') or None,
                                    prompt=str(body.get('prompt') or '')[:4000], seed=body.get('seed'),
                                    model=str(body.get('model') or '')[:80], dedupe=False)

    def cutout(self, body):
        dataset = self.store.get(body.get('dataset'))
        item = next((row for row in dataset['items'] if row['id'] == body.get('item')), None)
        if item is None:
            raise ValueError('invalid_item')
        mask = images.open_image(str(self._input_file(body.get('mask'), folders=('freevideo-image',))))
        picture = images.open_image(str(self.store.item_path(dataset['id'], item)))
        return self.store.replace_image(dataset['id'], item['id'], images.cutout(picture, mask), 'background_removed')

    def slot_prompt(self, body):
        dataset = self.store.get(body.get('dataset'))
        kind = plans.plan_key(dataset)
        if body.get('slot') == 'anchor':
            prompt, aspect = plans.anchor_prompt(kind, dataset.get('description') or dataset['name'])
            return dict(prompt=prompt, width=plans.size(aspect)[0], height=plans.size(aspect)[1], references=False)
        slot = plans.find(kind, body.get('slot'))
        vary = bool((dataset.get('settings') or {}).get('vary_clothes'))
        prompt = plans.slot_prompt(kind, slot, dataset.get('description', ''), keep_clothes=not vary)
        return dict(prompt=prompt, width=plans.size(slot['aspect'])[0], height=plans.size(slot['aspect'])[1], references=True)

    def reg_prompts(self, body):
        dataset = self.store.get(body.get('dataset'))
        count = body.get('count', 8)
        if type(count) is not int or not 1 <= count <= 100:
            raise ValueError('invalid_request')
        return dict(prompts=plans.regularisation_prompts(plans.plan_key(dataset), dataset.get('class_word'), count))

    def questions(self, body):
        dataset = self.store.get(body.get('dataset'))
        vary = bool((dataset.get('settings') or {}).get('vary_clothes'))
        return dict(caption_system=captions.SYSTEM,
                    caption=captions.caption_question(dataset['kind'], dataset.get('mode'), dataset.get('class_word'), vary),
                    drift_system=captions.DRIFT_SYSTEM, drift=captions.drift_question(dataset['kind'], vary))

    def finish_caption(self, body):
        """Store a caption from the prompt model, cleaned, unless the user has already written their own."""
        dataset = self.store.get(body.get('dataset'))
        item = next((row for row in dataset['items'] if row['id'] == body.get('item')), None)
        if item is None:
            raise ValueError('invalid_item')
        if item.get('caption_edited') and not body.get('overwrite'):
            return dataset
        notes = item.get('notes') or ()
        crop = next((label for label in captions.CROP_FRAMING if 'face_crop' in notes and label in notes), None)
        text = captions.fix_framing(captions.clean(body.get('text')), crop)
        return self.store.update_item(dataset['id'], item['id'], dict(caption=text, edited=False))

    def finish_drift(self, body):
        return self.store.update_item(body.get('dataset'), body.get('item'), dict(drift=captions.parse_drift(body.get('answer') or {})))

    def export_folder(self, body):
        dataset = self.store.get(body.get('dataset'))
        layout = body.get('layout')
        destination = self.output_root() / ('%s-%s' % (export.safe_name(dataset['name']), layout))
        return export.write_folder(self.store, dataset['id'], layout, destination)

    def train_plan(self, body):
        dataset = self.store.get(body.get('dataset'))
        settings = dataset.get('settings') or {}
        trainer = self.trainer()
        value, kept, reg = self.store.training_items(dataset['id'])
        own_only = store_module.own_pictures_only(value)
        generated_left_out = sum(1 for r in dataset['items'] if own_only and r.get('source') == 'generated' and not r.get('excluded'))
        warnings = []
        if len(kept) < 10:
            warnings.append('Only %d pictures: 15 to 40 varied pictures train a far better LoRA.' % len(kept))
        if sum(1 for row in kept if not row.get('caption')) > 0:
            warnings.append('%d pictures have no caption yet; they train with the trigger word alone.' % sum(1 for row in kept if not row.get('caption')))
        drifted = [row for row in kept if (row.get('drift') or {}).get('score') is not None and row['drift']['score'] < captions.DRIFT_LIMIT]
        if drifted:
            warnings.append('%d pictures failed the likeness check; exclude or regenerate them first.' % len(drifted))
        if dataset['kind'] == 'character':
            warnings += captions.habits(kept)
        if dataset['kind'] == 'character':
            warnings += self.set_size_and_skin(dataset['id'], kept)
        if any(row.get('quality', {}).get('blurry') for row in kept):
            warnings.append('Some pictures look blurry; blur in the set becomes blur in the LoRA.')
        last = (dataset.get('runs') or [None])[-1] or {}
        if last.get('error') == 'stopped_by_restart':
            warnings.append('The last run stopped when Eclipse closed%s.' % (
                ': its %d step saves can still be tried on Use & test' % last['saves'] if last.get('saves') else ''))
        if settings.get('use_regularisation') and not reg:
            warnings.append('Regularisation is on but there are no regularisation pictures; it will be skipped.')
        try:
            free = shutil.disk_usage(trainer['models_dir'] or trainer['folder'] or self.folders.get_output_directory()).free
            if free < 50 * 1024 ** 3:
                warnings.append('Only %.0f GB free; the H3 model files for training take about 40 GB on the first run.' % (free / 1024 ** 3))
        except OSError:
            pass
        steps = int(settings.get('steps', 1500))
        # The published 12 GB run took ~6.5 h for 1000 steps at 512 px; a 16 GB card swaps less.
        # Measured on Jason's RTX 5080 (16 GB, offload 0.8): 1.30-1.41 s a step at 512 px, 1.59 at 768, about 10
        # minutes of loading and caching before the first step. A step barely grows with the picture.
        hours = (600 + steps * 1.35 * (1 + .1 * ((int(settings.get('resolution', 512)) / 512) ** 2 - 1))) / 3600
        destination = self.output_root() / ('%s-ai-toolkit' % export.safe_name(dataset['name']))
        config = training.ai_toolkit_config(
            dataset, str(destination / 'images'), str(destination / 'reg') if settings.get('use_regularisation') and reg else '',
            settings, output_dir=str(destination / 'output'), models_dir=trainer['models_dir'], vram_gb=self.vram_gb())
        vram = self.vram_gb()
        offload = training.offload_share(vram, settings.get('offload'), settings.get('resolution', 512))
        return dict(trainer=trainer, warnings=warnings, pictures=len(kept), own_only=own_only,
                    own=store_module.own_count(value), generated_left_out=generated_left_out, offload=offload, vram_gb=round(vram or 0, 1), reg=len(reg), estimate_hours=round(hours, 2),
                    config=config, gpu_busy=self.gpu_busy(), training=self.runner.status())

    _shine_seen = {}

    def set_size_and_skin(self, identity, kept):
        """Work smarter: a set's own pictures are judged, not counted. Shiny AI skin in the pictures is learned and shows
        in every video (Scarlett, 8 Dec 2026: a LoRA from shiny pictures filmed 0.24-0.27 shine, one from matte
        close-ups 0.12); past about 45 pictures more adds time, not likeness."""
        from . import deshine
        found, shiny = [], 0
        own = [row for row in kept if 'face_crop' not in (row.get('notes') or ())]
        for row in own:
            key = (identity, row['id'], row.get('hash'))
            if key not in self._shine_seen:
                try:
                    image = images.open_image(self.store.item_path(identity, row).read_bytes())
                    image.thumbnail((640, 640))
                    self._shine_seen[key] = deshine.shine_share(image)
                except Exception:
                    self._shine_seen[key] = None
            shiny += (self._shine_seen[key] or 0) > self.SHINY * 2
        if shiny >= 3 and shiny > .2 * len(own):
            found.append('%d of %d pictures have shiny, oily-looking skin: the LoRA will film that shine. Replace them '
                         'with natural-skin pictures (a skin pass or other photos), or leave them out.' % (shiny, len(own)))
        if len(own) > 45:
            found.append('%d pictures: 20 to 40 varied, checked pictures usually train as well and faster. Leave out '
                         'near-repeats and the weakest ones.' % len(own))
        return found

    def train_start(self, body):
        dataset = self.store.get(body.get('dataset'))
        trainer = self.trainer()
        if not trainer['ready']:
            raise ValueError('trainer_missing')
        if self.gpu_busy():
            raise ValueError('gpu_busy')
        self.reconcile()
        if getattr(self, 'outside', None):
            raise ValueError('training_busy')   # two trainers on one card run it out of memory
        settings = dataset.get('settings') or {}
        destination = self.output_root() / ('%s-ai-toolkit' % export.safe_name(dataset['name']))
        exported = export.write_folder(self.store, dataset['id'], 'ai-toolkit', destination)
        run_id = store_module.new_id('d').replace('d', 'r', 1)
        run_dir = self.store.root / dataset['id'] / 'runs' / run_id
        run_dir.mkdir(parents=True)
        # Each run writes to its own folder: ai-toolkit resumes from any checkpoint it finds under its name, so a
        # second run of the same set (other settings, more pictures) would otherwise carry on from the first one.
        output = destination / 'output' / run_id
        output.mkdir(parents=True, exist_ok=True)
        config = run_dir / 'config.yaml'
        use_reg = (destination / 'reg').is_dir()
        config.write_text(training.ai_toolkit_config(
            dataset, str(destination / 'images'), str(destination / 'reg') if use_reg else '', settings,
            output_dir=str(output), models_dir=trainer['models_dir'], vram_gb=self.vram_gb()), encoding='utf-8')
        env = dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8')
        for key in list(env):
            # The trainer has its own Python: ComfyUI's paths must not leak into it.
            if key in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV'):
                env.pop(key)
        if trainer['models_dir']:
            env['MODELS_PATH'] = trainer['models_dir']
        released = self.release_gpu()
        run = dict(id=run_id, dataset=dataset['id'], log=str(run_dir / 'log.txt'), config=str(config), output=str(output),
                   steps=int(settings.get('steps', 1500)), trainer='ai-toolkit', exported=exported['files'],
                   name=training.run_name(dataset), released=released)
        self.store.record(dataset['id'], 'runs', dict(id=run_id, started_at=store_module.now(), phase='running',
                                                     steps=run['steps'], settings=settings, output=str(output)))
        return self.runner.start(run, [trainer['python'], 'run.py', str(config)], trainer['folder'], env, self.finished)

    def finished(self, result):
        """When a run ends: record it, and install the final LoRA so the creation panel and @Name can use it."""
        dataset_id = result.get('dataset')
        entry = dict(id=result.get('id'), phase=result.get('phase'), ended_at=store_module.now(),
                     error=result.get('error'), steps=result.get('steps'), output=result.get('output'))
        try:
            earlier = self.store.get(dataset_id).get('runs') or []
            entry.update({k: v for k, v in next((r for r in earlier if r.get('id') == entry['id']), {}).items()
                          if k in ('started_at', 'settings')})
        except ValueError:
            earlier = []
        if result.get('phase') == 'complete':
            rows = training.checkpoints(result['output'])
            final = next((row for row in reversed(rows) if row['final']), rows[-1] if rows else None)
            if final is None:
                result.update(phase='failed', error='no_output', message='The trainer ended without writing a LoRA file.')
                entry.update(phase='failed', error='no_output')
            else:
                # A later run of the same set gets its own file (_v2, _v3...), so the earlier LoRA stays to compare.
                version = 1 + sum(1 for r in earlier if r.get('lora') and r.get('id') != entry['id'])
                result['previous'] = self.card_link_before(dataset_id)
                lora = self.install(dataset_id, final['path'], None, version)
                entry['version'] = version
                result['lora'] = lora
                entry['lora'] = lora['name']
        try:
            self.store.record(dataset_id, 'runs', entry)
        except ValueError:
            pass
        auto = self.auto_check_wanted(dataset_id, result)
        self.tell(dataset_id, result, checking=auto)
        if auto:
            self.autocheck.start(dataset_id, previous=result.get('previous'))
        return result

    def card_link_before(self, dataset_id):
        """The card's LoRA link from another set (an earlier version), kept so the auto-check can film it beside the new
        one and leave it on the card when the new one is no better."""
        try:
            cast_id = (self.store.get(dataset_id).get('lora') or {}).get('cast_id')
        except ValueError:
            return None
        entry = self.store.links().get(cast_id) if cast_id else None
        if not isinstance(entry, dict) or not entry.get('lora') or entry.get('dataset') == dataset_id:
            return None
        return dict(entry, cast_id=cast_id)

    def keep_previous(self, dataset_id, previous):
        """Put the earlier version back on the card: its link and its set's claim. The new set remembers the card
        (held_card) so Use & test can still put the new LoRA on it by hand."""
        cast_id = previous['cast_id']
        self.store.link(cast_id, {k: v for k, v in previous.items() if k != 'cast_id'})
        try:
            old = self.store.get(previous.get('dataset'))
            self.store.set_lora(old['id'], dict(old.get('lora') or {}, cast_id=cast_id))
        except ValueError:
            pass
        new = self.store.get(dataset_id)
        self.store.set_lora(dataset_id, dict(new.get('lora') or {}, cast_id=None, held_card=cast_id))

    def auto_check_wanted(self, dataset_id, result):
        """A finished character run with checkpoints to compare picks its best one by itself (setting auto_pick)."""
        if result.get('phase') != 'complete' or not result.get('lora'):
            return False
        try:
            dataset = self.store.get(dataset_id)
        except ValueError:
            return False
        return dataset['kind'] == 'character' and (dataset.get('settings') or {}).get('auto_pick', True) is not False

    def auto_check(self, body):
        dataset = self.store.get(body.get('dataset'))
        if dataset['kind'] != 'character':
            raise ValueError('invalid_kind')
        if self.runner.busy():
            raise ValueError('training_running')
        return self.autocheck.start(dataset['id'])

    def tell_auto(self, dataset_id, chosen, cells, kept=None):
        try:
            name = self.store.get(dataset_id).get('name') or 'LoRA'
            from .. import keeping
            if kept:
                keeping.notify('LoRA ready', '%s: not better than the card\'s earlier LoRA (likeness %.2f against %.2f), so the card keeps %s.' % (
                    name, kept[2], kept[1], kept[0]))
            elif chosen:
                keeping.notify('LoRA ready', '%s: compared %d checkpoints and now uses %s (likeness %.2f).' % (
                    name, len(cells), 'the final file' if chosen.get('step') is None else 'step %d' % chosen['step'], chosen['score']))
            else:
                keeping.notify('LoRA ready', '%s: compared %d checkpoints, but no face could be scored. Pick one by eye on Use & test.' % (name, len(cells)))
        except Exception as error:  # noqa: BLE001
            log.info('[Eclipse] LoRA Studio notice not sent: %s', error)

    def tell(self, dataset_id, result, checking=False):
        """A phone notice when a run ends (Settings > Storage > Keep work safe), as films send one."""
        if result.get('phase') not in ('complete', 'failed'):
            return
        try:
            name = self.store.get(dataset_id).get('name') or 'LoRA'
        except ValueError:
            name = 'LoRA'
        try:
            from .. import keeping
            if result['phase'] == 'complete' and result.get('lora') and checking:
                pass   # the notice comes when the checkpoints are compared
            elif result['phase'] == 'complete' and result.get('lora'):
                keeping.notify('LoRA ready', '%s has finished training. Open LoRA Studio > Use & test to compare checkpoints.' % name)
            elif result['phase'] == 'failed':
                keeping.notify('LoRA training stopped', '%s: %s' % (name, result.get('message') or 'the trainer stopped with an error.'))
        except Exception as error:  # noqa: BLE001 - a notice never stops the hand-over
            log.info('[Eclipse] LoRA Studio notice not sent: %s', error)

    @staticmethod
    def trigger_words(dataset):
        return dataset['trigger'] if dataset['kind'] == 'style' else ('%s %s' % (dataset['trigger'], dataset.get('class_word') or '')).strip()

    def save_trigger(self, dataset, name):
        try:
            from ..lora_triggers import set_trigger
            set_trigger(name, self.trigger_words(dataset), folders=self.folders)
        except Exception as error:
            log.info('[Eclipse] LoRA Studio could not save the trigger words: %s', error)

    def install(self, dataset_id, source, step, version=1):
        dataset = self.store.get(dataset_id)
        file_name = '%s%s%s.safetensors' % (training.run_name(dataset), '_v%d' % version if version > 1 else '',
                                            '' if step is None else '_step%d' % step)
        listed, path = training.install_lora(source, self.loras_root(), file_name)
        name = self.lora_listed_name(file_name)
        try:
            from ..lora_triggers import set_trigger
            lead = dataset['trigger'] if dataset['kind'] == 'style' else ('%s %s' % (dataset['trigger'], dataset.get('class_word') or '')).strip()
            set_trigger(name, lead, folders=self.folders)
        except Exception as error:
            log.info('[Eclipse] LoRA Studio could not save the trigger words: %s', error)
        lora = dict(name=name, file=path, step=step, installed_at=store_module.now(),
                    strength=(dataset.get('lora') or {}).get('strength', 1.0),
                    cast_id=(dataset.get('lora') or {}).get('cast_id') or (dataset.get('lora') or {}).get('held_card'),
                    # The card's recipe stays: a promoted checkpoint or a retrain used to drop its stills and outfit words.
                    **({'recipe': dataset['lora']['recipe']} if (dataset.get('lora') or {}).get('recipe') else {}))
        self.store.set_lora(dataset_id, lora)
        if lora.get('cast_id'):
            self.store.link(lora['cast_id'], self.link_entry(dataset, lora))
            self.release_card(lora['cast_id'], keep=dataset_id)
        return lora

    def release_card(self, cast_id, keep):
        """A card follows one set: when a newer set's LoRA is linked, older sets of the card stop claiming it."""
        for row in self.store.list():
            if row['id'] != keep and (row.get('lora') or {}).get('cast_id') == cast_id:
                self.store.set_lora(row['id'], dict(row['lora'], cast_id=None))

    def promote(self, body):
        """Use an earlier checkpoint of the last run (when the final one overfits)."""
        dataset = self.store.get(body.get('dataset'))
        rows, version = self.checkpoint_rows(dataset)
        row = next((c for c in rows if c['name'] == body.get('checkpoint')), None)
        if row is None:
            raise ValueError('unknown_checkpoint')
        return dict(lora=self.install(dataset['id'], row['path'], row['step'], version), dataset=self.store.get(dataset['id']))

    def last_output(self, dataset):
        """The folder of the set's latest run that wrote checkpoints, and that run's LoRA version (see checkpoint_rows for
        step saves kept elsewhere)."""
        runs = dataset.get('runs') or []
        for index in range(len(runs) - 1, -1, -1):
            folder = runs[index].get('output')
            if folder and Path(folder).is_dir() and training.checkpoints(folder):
                return folder, max(1, sum(1 for r in runs[:index + 1] if r.get('lora')))
        legacy = self.output_root() / ('%s-ai-toolkit' % export.safe_name(dataset['name'])) / 'output'
        if legacy.is_dir():
            return str(legacy), 1  # runs from before each had its own folder
        return self.kept_steps(dataset), 1

    def checkpoint_rows(self, dataset):
        """The last run's checkpoints and its LoRA version. When the run's folder holds only the final LoRA (step saves
        moved away to free disk), the step saves of a kept '<name>..._ckpt' folder in the LoRA folder's lora-studio join
        it (James's v1 steps sat in lora-studio/james_v1_ckpt and Compare saw only Final, 6 Dec 2026)."""
        output, version = self.last_output(dataset)
        rows = training.checkpoints(output) if output else []
        if not any(row['step'] for row in rows):
            kept = self.kept_steps(dataset)
            if kept:
                names = {row['name'] for row in rows}
                rows = [row for row in training.checkpoints(kept) if row['step'] and row['name'] not in names] + rows
        return rows, version

    def kept_steps(self, dataset):
        """A '*_ckpt' folder under <loras>/lora-studio named after the set, or holding its run's files, that has step
        saves; None when there is none."""
        try:
            root = Path(self.loras_root()) / 'lora-studio'
            folders = sorted(p for p in root.iterdir() if p.is_dir() and p.name.lower().endswith('_ckpt'))
        except (OSError, TypeError, ValueError):
            return None
        name, run = export.safe_name(dataset.get('name') or '').lower(), training.run_name(dataset).lower()
        for folder in folders:
            rows = training.checkpoints(folder)
            if not any(row['step'] for row in rows):
                continue
            stem = folder.name[:-len('_ckpt')].lower()
            if (name and (stem == name or stem.startswith(name + '_') or stem.startswith(name + '-'))) \
                    or any(row['name'].lower().startswith(run) for row in rows):
                return str(folder)
        return None

    def checkpoint_list(self, body):
        dataset = self.store.get(body.get('dataset'))
        rows, _ = self.checkpoint_rows(dataset)
        return dict(checkpoints=[dict(name=c['name'], step=c['step'], final=c['final'], bytes=c['bytes']) for c in rows])

    def link(self, body):
        """Tie the dataset's LoRA to a cast card (or untie it with cast_id null)."""
        dataset = self.store.get(body.get('dataset'))
        lora = dict(dataset.get('lora') or {})
        cast_id = body.get('cast_id')
        if 'strength' in body:
            strength = body['strength']
            if type(strength) not in (int, float) or not 0 <= strength <= 2:
                raise ValueError('invalid_request')
            lora['strength'] = float(strength)
        if lora.get('cast_id') and lora['cast_id'] != cast_id:
            self.store.link(lora['cast_id'], None)
        if cast_id:
            if not lora.get('name'):
                raise ValueError('no_lora')
            self.store.link(cast_id, self.link_entry(dataset, lora))
            self.release_card(cast_id, keep=dataset['id'])
        lora['cast_id'] = cast_id or None
        return self.store.set_lora(dataset['id'], lora)

    SHOTS = ('default', 'close', 'waist')
    SIZES = ((832, 1472), (1472, 832), (1024, 1024), (480, 832), (832, 480))

    def link_entry(self, dataset, lora):
        """What links.json keeps for a card: the LoRA, and the card's recipe (first-frame stills by shot, size, words
        added to the prompt) so that @Name brings all of it."""
        entry = dict(dataset=dataset['id'], lora=lora.get('name'), strength=lora.get('strength', 1.0), trigger=dataset['trigger'],
                     trigger_words=self.trigger_words(dataset))
        recipe = lora.get('recipe') or {}
        items = {row['id']: row for row in dataset['items']}
        # A still is a picture of the set, or (carried over from the card's earlier LoRA) a file in the input folder.
        frames = {shot: self.store.input_name(dataset['id'], items[item]) if item in items else item
                  for shot, item in (recipe.get('first_frames') or {}).items()
                  if item in items or (isinstance(item, str) and '/' in item and '..' not in item.split('/'))}
        if frames:
            entry['first_frames'] = frames
        if recipe.get('prompt_suffix'):
            entry['prompt_suffix'] = recipe['prompt_suffix']
        if recipe.get('size'):
            entry['size'] = list(recipe['size'])
        return entry

    def save_recipe(self, body):
        """The card's recipe: which stills start a video as its first frame (by shot), its size, its prompt words."""
        dataset = self.store.get(body.get('dataset'))
        lora = dict(dataset.get('lora') or {})
        recipe = dict(lora.get('recipe') or {})
        if 'prompt_suffix' in body:
            text = body['prompt_suffix']
            if text is not None and (not isinstance(text, str) or len(text) > 600):
                raise ValueError('invalid_request')
            recipe['prompt_suffix'] = ' '.join((text or '').split())
        if 'size' in body:
            size = body['size']
            if size is not None and (not isinstance(size, list) or tuple(size) not in self.SIZES):
                raise ValueError('invalid_request')
            recipe['size'] = size
        if 'first_frames' in body:
            frames = body['first_frames']
            ids = {row['id'] for row in dataset['items'] if row.get('source') != 'reg'}
            if not isinstance(frames, dict) or set(frames) - set(self.SHOTS) or any(v is not None and v not in ids for v in frames.values()):
                raise ValueError('invalid_request')
            recipe['first_frames'] = {k: v for k, v in frames.items() if v}
        lora['recipe'] = recipe
        if lora.get('cast_id') and lora.get('name'):
            self.store.link(lora['cast_id'], self.link_entry(dataset, lora))
        return self.store.set_lora(dataset['id'], lora)

    def set_lora_file(self, body):
        """Point the dataset at a LoRA trained elsewhere (a file already in ComfyUI's LoRA list)."""
        dataset = self.store.get(body.get('dataset'))
        name = body.get('name')
        if not isinstance(name, str) or name not in self.folders.get_filename_list('loras'):
            raise ValueError('lora_not_found')
        lora = dict(dataset.get('lora') or {}, name=name, file=None, step=None, installed_at=store_module.now())
        # A step checkpoint or a file trained elsewhere carries no trigger words of its own (seen with Scarlett's).
        self.save_trigger(dataset, name)
        lora.setdefault('strength', 1.0)
        if lora.get('cast_id'):
            self.store.link(lora['cast_id'], self.link_entry(dataset, lora))
        return self.store.set_lora(dataset['id'], lora)

    def staged_checkpoint(self, dataset, checkpoint):
        """A checkpoint of the last run copied into ComfyUI's LoRA folder for a test, without becoming the set's LoRA;
        returns its listed name."""
        rows, version = self.checkpoint_rows(dataset)
        row = next((c for c in rows if c['name'] == checkpoint), None)
        if row is None:
            raise ValueError('unknown_checkpoint')
        file_name = '%s%s%s.safetensors' % (training.run_name(dataset), '_v%d' % version if version > 1 else '',
                                            '' if row['step'] is None else '_step%d' % row['step'])
        target = Path(self.loras_root()) / 'lora-studio' / file_name
        if not target.is_file() or target.stat().st_size != row['bytes']:
            training.install_lora(row['path'], self.loras_root(), file_name)
        name = self.lora_listed_name(file_name)
        self.save_trigger(dataset, name)
        return name

    def reference_pictures(self, dataset):
        """The pictures a test video's face is scored against: the linked cast card's own, else the set's close-ups and
        front views, else its first pictures."""
        cast_id = (dataset.get('lora') or {}).get('cast_id')
        if isinstance(cast_id, str) and cast_id.isalnum():
            try:
                from ..report_card import cast_cards
                cards = cast_cards(self.folders.get_output_directory(), self.folders.get_input_directory(),
                                   Path(self.folders.get_output_directory()) / '.none', wanted=[cast_id])
                if cards and cards[0]['pictures']:
                    return cards[0]['pictures']
            except Exception as error:  # noqa: BLE001 - the set's own pictures still give a score
                log.info('[Eclipse] LoRA Studio could not read the cast card pictures: %s', error)
        rows = [i for i in dataset.get('items') or () if not i.get('excluded') and i.get('source') != 'reg']
        faces = [i for i in rows if 'face' in (i.get('notes') or ()) or str(i.get('slot') or '').startswith(('face', 'front'))]
        return [str(self.store.item_path(dataset['id'], item)) for item in (faces or rows)[:6]]

    def test_score(self, body):
        """How much the person in a test video looks like the set's person: {score, worst, seconds} or {unscored}."""
        dataset = self.store.get(body.get('dataset'))
        video = body.get('video')
        if dataset['kind'] != 'character' or not isinstance(video, dict) or not isinstance(video.get('filename'), str):
            return dict(unscored='not_a_character')
        root = Path(self.folders.get_output_directory()).resolve()
        path = (root / str(video.get('subfolder') or '') / video['filename']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('invalid_request')
        pictures = self.reference_pictures(dataset)
        if not pictures:
            return dict(unscored='no_pictures')
        from ..report_card import Unavailable, run_faces
        try:
            result = run_faces(path, [dict(name='subject', pictures=pictures)])
        except (Unavailable, OSError, ValueError, subprocess.TimeoutExpired) as error:
            return dict(unscored=str(error)[:200])
        return training.likeness(result.get('samples')) or dict(unscored='no_face')

    def test_graph(self, body):
        """A ComfyUI prompt (API format) for one short test video with the dataset's LoRA at one strength. With
        `checkpoint` (a name from the checkpoint list) that checkpoint is tested instead, and stays unchosen."""
        dataset = self.store.get(body.get('dataset'))
        lora = dataset.get('lora') or {}
        if body.get('checkpoint'):
            lora = dict(lora, name=self.staged_checkpoint(dataset, body['checkpoint']))
        elif isinstance(body.get('lora'), str) and 0 < len(body['lora']) <= 300:
            lora = dict(lora, name=body['lora'])   # another LoRA (the card's earlier version) filmed the same way
        if not lora.get('name'):
            raise ValueError('no_lora')
        strength = body.get('strength', 1.0)
        seed = body.get('seed', 1234)
        seconds = body.get('seconds', 3.0)
        prompt = body.get('prompt') or (dataset.get('settings') or {}).get('test_prompt') or training.default_test_prompt(dataset)
        if (type(strength) not in (int, float) or not 0 <= strength <= 2 or type(seed) is not int or not 0 <= seed < 2 ** 53
                or type(seconds) not in (int, float) or not 1.625 <= seconds <= 10 or not isinstance(prompt, str) or len(prompt) > 4000):
            raise ValueError('invalid_request')
        portrait = dataset['kind'] == 'character' and body.get('portrait', False)
        width, height = (480, 832) if portrait else (832, 480)
        adapters = [dict(name=lora['name'], strength=float(strength), enabled=True)] if strength else []
        graph = {'1': dict(class_type='FreeVideoGenerate', inputs=dict(text=prompt, width=width, height=height,
                                                                      seconds=float(seconds), seed=seed))}
        if adapters:
            graph['2'] = dict(class_type='FreeVideoLoRAStack', inputs=dict(adapters=json.dumps(adapters)))
            graph['1']['inputs']['loras'] = ['2', 0]
        return dict(prompt=graph, text=prompt, strength=strength, seed=seed, width=width, height=height)

    def test_record(self, body):
        dataset = self.store.get(body.get('dataset'))
        test = body.get('test')
        if not isinstance(test, dict) or len(json.dumps(test)) > 20000:
            raise ValueError('invalid_request')
        test = dict(test, id=test.get('id') or store_module.new_id('d').replace('d', 't', 1), at=store_module.now())
        return self.store.record(dataset['id'], 'tests', test, limit=10)


def register():
    from aiohttp import web
    from server import PromptServer
    import folder_paths
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_lora_studio', None) is not None:
        return
    context = Context(folder_paths, server)
    server._freevideo_lora_studio = context

    def training_row():
        status = context.runner.status()
        if status.get('phase') != 'running':
            return None
        total = status.get('total') or 0
        return dict(id='lora-training', kind='training', text='LoRA training · ' + str(status.get('dataset') or ''),
                    started=status.get('started'), fraction=(status.get('step') or 0) / total if total else None,
                    eta_seconds=status.get('eta_seconds'))
    from ..activity import provide
    provide(training_row)
    token = secrets.token_urlsafe(24)
    no_store = {'Cache-Control': 'no-store'}

    def page_file(name):
        return web.Response(body=(PAGE / name).read_bytes(), content_type=STATIC[name], headers=no_store)

    @server.routes.get('/freevideo/lora-studio')
    async def page_redirect(request):
        raise web.HTTPFound('/freevideo/lora-studio/')

    @server.routes.get('/freevideo/lora-studio/')
    async def page(request):
        return page_file('index.html')

    @server.routes.get('/freevideo/lora-studio/static/{name}')
    async def static(request):
        name = request.match_info['name']
        if name not in STATIC or name == 'index.html':
            raise web.HTTPNotFound()
        return page_file(name)

    @server.routes.get('/freevideo/lora-studio/api/info')
    async def info(request):
        try:
            return web.json_response(dict(await asyncio.to_thread(context.info), token=token), headers=no_store)
        except Exception:
            log.exception('[Eclipse] LoRA Studio info failed')
            return web.json_response(dict(error='unavailable'), status=500)

    @server.routes.get('/freevideo/lora-studio/api/links')
    async def links(request):
        # Read by the creation panel to load a card's LoRA when the prompt mentions it; holds no secrets.
        return web.json_response(await asyncio.to_thread(context.store.links), headers=no_store)

    @server.routes.get('/freevideo/lora-studio/api/card')
    async def card(request):
        # Read by the Cast page: the card's LoRA, its sets and a run in progress; holds no secrets.
        try:
            return web.json_response(await asyncio.to_thread(context.card_lora, dict(cast_id=request.query.get('cast_id'))),
                                     headers=no_store)
        except Exception as error:
            return failure(error)

    def checked(request, value=None):
        given = request.headers.get('X-FreeVideo-Lora', '') or (value or '')
        if not secrets.compare_digest(given.encode('utf-8'), token.encode('utf-8')):
            raise PermissionError('reload')

    def failure(error):
        if isinstance(error, PermissionError):
            return web.json_response(dict(error='reload'), status=403)
        code = str(error) if isinstance(error, ValueError) else 'failed'
        if not isinstance(error, ValueError):
            log.exception('[Eclipse] LoRA Studio action failed')
        return web.json_response(dict(error=code), status=400 if isinstance(error, ValueError) else 500)

    @server.routes.get('/freevideo/lora-studio/api/zip')
    async def download(request):
        try:
            checked(request, request.query.get('token'))
            data, name = await asyncio.to_thread(export.zip_bytes, context.store, request.query.get('dataset'),
                                                 request.query.get('layout'))
            return web.Response(body=data, content_type='application/zip',
                                headers={'Content-Disposition': 'attachment; filename="%s"' % name, **no_store})
        except Exception as error:
            return failure(error)

    @server.routes.post('/freevideo/lora-studio/api/upload')
    async def upload(request):
        try:
            checked(request)
            if request.content_length and request.content_length > UPLOAD_LIMIT:
                raise ValueError('too_large')
            data = await read_all(request, UPLOAD_LIMIT)
            dataset_id = request.query.get('dataset')
            source = request.query.get('source', 'import')
            crop = request.query.get('crop', '1') == '1'

            def work():
                dataset = context.store.get(dataset_id)
                faces = None
                if crop and dataset['kind'] == 'character' and source == 'import':
                    faces = find_faces(data)
                image, notes = images.prepare(data, dataset['kind'] if source == 'import' else 'style', faces, crop)
                return context.store.add_image(dataset_id, image, source=source, notes=notes,
                                               dedupe=request.query.get('dedupe', '1') == '1')
            return web.json_response(await asyncio.to_thread(work), headers=no_store)
        except Exception as error:
            return failure(error)

    actions = {
        'list': lambda body: dict(datasets=context.store.list()),
        'from-card': context.from_card,
        'auto-check': context.auto_check,
        'auto-check-status': lambda body: context.autocheck.state(body.get('dataset')),
        'outside-folders': context.outside_folders,
        'import-folder': context.import_folder,
        'trainer-install': context.trainer_install,
        'trainer-install-status': context.trainer_install_status,
        'hf-login': context.hf_login,
        'get': lambda body: context.store.get(body.get('dataset')),
        'create': lambda body: context.store.create(body),
        'update': lambda body: context.store.update(body.get('dataset'), {k: v for k, v in body.items() if k != 'dataset'}),
        'delete': lambda body: context.store.delete(body.get('dataset')),
        'item-update': lambda body: context.store.update_item(body.get('dataset'), body.get('item'),
                                                              {k: v for k, v in body.items() if k not in ('dataset', 'item')}),
        'item-delete': lambda body: context.store.delete_item(body.get('dataset'), body.get('item')),
        'dedupe': lambda body: context.store.dedupe(body.get('dataset')),
        'adopt': context.adopt,
        'stage': context.stage,
        'cutout': context.cutout,
        'slot-prompt': context.slot_prompt,
        'reg-prompts': context.reg_prompts,
        'questions': context.questions,
        'caption': context.finish_caption,
        'drift': context.finish_drift,
        'export': context.export_folder,
        'train-plan': context.train_plan,
        'train-start': context.train_start,
        'train-status': lambda body: context.runner.status(),
        'free-gpu': context.free_for_pictures,
        'face-crops': context.add_face_crops,
        'lower-shine': context.lower_shine,
        'train-cancel': lambda body: context.runner.cancel(),
        'checkpoints': context.checkpoint_list,
        'promote': context.promote,
        'link': context.link,
        'recipe': context.save_recipe,
        'use-lora': context.set_lora_file,
        'settings': lambda body: dict(settings=context.store.save_settings(body), trainer=context.trainer()),
        'test-graph': context.test_graph,
        'test-record': context.test_record,
        'test-score': context.test_score,
        'recommend': lambda body: dict(checkpoint=training.recommend(body.get('rows') if isinstance(body.get('rows'), list) else [])),
    }

    @server.routes.post('/freevideo/lora-studio/api/{action}')
    async def action(request):
        try:
            checked(request)
            handler = actions.get(request.match_info['action'])
            if handler is None:
                return web.json_response(dict(error='unknown_action'), status=404)
            if request.content_length and request.content_length > BODY_LIMIT:
                raise ValueError('invalid_request')
            raw = await read_all(request, BODY_LIMIT)
            body = json.loads(raw or b'{}')
            if not isinstance(body, dict):
                raise ValueError('invalid_request')
            return web.json_response(await asyncio.to_thread(handler, body), headers=no_store)
        except json.JSONDecodeError:
            return web.json_response(dict(error='invalid_request'), status=400)
        except Exception as error:
            return failure(error)


async def read_all(request, limit):
    """The whole request body (a single read returns only what has arrived so far), refused past `limit`."""
    body = bytearray()
    while True:
        chunk = await request.content.read(min(1024 * 1024, limit + 1 - len(body)))
        if not chunk:
            return bytes(body)
        body.extend(chunk)
        if len(body) > limit:
            raise ValueError('too_large')


def find_faces(data):
    """Face boxes of an uploaded photo from the engine's own CPU face finder, or None when it is not available."""
    import tempfile
    try:
        from ..image_gen.face_box import detect
    except Exception:
        return None
    handle, path = tempfile.mkstemp(suffix='.img')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(data)
        return detect(path).get('faces')
    except Exception:
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
