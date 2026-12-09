"""Check a second Windows PC and restore an Eclipse backup."""
import argparse
from contextlib import contextmanager
import csv
import json
import logging
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE))

from freevideo_engine import keeping, paths, system
from freevideo_engine.hardware import GiB, Hardware
from freevideo_engine.image_gen.image_pack import PackError


def read_json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def size(count):
    return f'{count / GiB:.1f} GiB' if count >= GiB else f'{count / 2**20:.1f} MiB'


@contextmanager
def environment(**values):
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update({k: str(v) for k, v in values.items()})
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


class Report:
    def __init__(self, root, check_only):
        self.path = root / 'logs' / 'second-pc.log'
        self.check_only = check_only
        self.lines, self.todo = [], []

    def detail(self, message):
        self.lines.append(str(message))

    def say(self, level, step, message, action=None):
        line = f'{level} - {step}: {message}'
        if action:
            self.todo.append(action)
        self.detail(line)
        print(line, flush=True)

    def finish(self):
        message = ' Next: ' + ' '.join(dict.fromkeys(self.todo)) if self.todo else ' No further action.'
        if self.check_only:
            self.say('OK', 'Summary', 'Read-only check. No log file was written.' + message)
        else:
            self.say('OK', 'Summary', f'Log: {self.path}.' + message)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open('a', encoding='utf-8') as log:
                    from datetime import datetime
                    log.write(f'\n{datetime.now().isoformat(timespec="seconds")}\n' + '\n'.join(self.lines) + '\n')
            except OSError as error:
                self.say('WARNING', 'Log', f'Could not write the log: {error}')
        return 1 if self.todo else 0


def pc_check(root, machine, report):
    host = platform.system()
    memory = system.system_memory()
    ram, available = memory['total_bytes'], memory['available_bytes']
    drive = next(p for p in (root, *root.parents) if p.is_dir())
    free = shutil.disk_usage(drive).free
    gpu = Hardware('Not detected', (0, 0), 0, 0, ram, available, system=host)
    issues = []
    try:
        answer = subprocess.run([system.nvidia_smi(), '--query-gpu=uuid,name,memory.total,memory.free,driver_version,compute_cap',
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=15, check=True)
        rows = list(csv.reader(answer.stdout.splitlines(), skipinitialspace=True))
        rows = [row for row in rows if len(row) == 6 and row[2].isdigit()]
        best = max(rows, key=lambda row: (row[5].split('.')[0].isdigit() and int(row[5].split('.')[0]) >= 8,
                                          int(row[2])))
        uuid, name, total, unused, driver, capability = next(
            (row for row in rows if row[0] == machine.get('gpu_uuid')), best)
        gpu = Hardware(name, tuple(map(int, capability.split('.'))), int(total) * 2**20,
                       int(unused) * 2**20, ram, available, system=host, gpu_uuid=uuid, driver_version=driver)
    except (OSError, RuntimeError, ValueError, IndexError, subprocess.SubprocessError) as error:
        report.detail(error)
        issues.append('Check that an NVIDIA GPU and its driver are installed.')
    if host != 'Windows' or platform.release() not in ('10', '11'):
        issues.append('Eclipse on PC requires 64-bit Windows 10 or 11.')
    if host == 'Windows' and not os.environ.get('PROCESSOR_ARCHITEW6432') and sys.maxsize <= 2**32:
        issues.append('Use a 64-bit Python on 64-bit Windows.')
    if gpu.vram_total and (gpu.vram_total < 8 * GiB or gpu.capability < (8, 0)):
        issues.append('The documented GPU minimum is 8 GB and compute capability 8.0.')
    if re.match(r'\d+', gpu.driver_version) and int(re.match(r'\d+', gpu.driver_version).group()) < 580:
        issues.append('Update the NVIDIA driver to 580 or newer.')
    if ram < 16 * GiB:
        issues.append('The documented RAM minimum is 16 GB.')
    if free < 100 * 10**9:
        issues.append('The full video, picture and voice model collection needs well over 100 GB in total.')
    report.say('WARNING' if issues else 'OK', 'PC check',
               f'{host} {platform.release()}, {gpu.gpu_name} ({size(gpu.vram_total)} VRAM), '
               f'driver {gpu.driver_version or "unknown"}, {size(ram)} RAM, {size(free)} free on {drive.anchor}. '
               + ' '.join(issues))
    return gpu


def installation(root):
    record = read_json(root / 'machine.json')
    python = record.get('python')
    return record if record.get('ready') and python and Path(python).is_file() else {}


def run_setup(root, report, accept_license=False):
    command = ['powershell.exe', '-NoLogo', '-NoProfile', '-ExecutionPolicy', 'Bypass',
               '-File', str(SOURCE / 'setup.ps1'), '--root', str(root), '--plain', '--no-color']
    if accept_license:
        command += ['--yes', '--accept-model-license']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding='utf-8', errors='replace',
                          cwd=SOURCE, env=dict(os.environ, PYTHONUNBUFFERED='1')) as child:
        for line in child.stdout:
            print(line, end='', flush=True)
            report.detail(line.rstrip())
        return child.wait()


def frontend(root):
    """The browser's ComfyUI, not machine.json's separate H3 text encoder."""
    from freevideo_engine.comfy_service import installed
    from freevideo_engine.launcher_settings import Store

    saved = Store(root).read()
    candidates = [saved.get('installation'), installed(root)]
    selected = next((row for row in candidates if row and Path(row['engine']).resolve() == root), {})
    if os.environ.get('FREEVIDEO_COMFY_ROOT'):
        comfy = paths.comfy_root().resolve()
        return dict(selected if selected and Path(selected['root']).resolve() == comfy else {}, root=comfy)
    if selected:
        return dict(selected, root=Path(selected['root']).resolve())
    for candidate in (SOURCE.parent.parent if SOURCE.parent.name.lower() == 'custom_nodes' else root / 'ComfyUI',
                      root / 'ComfyUI', paths.comfy_root()):
        if (candidate / 'folder_paths.py').is_file():
            return dict(root=candidate.resolve())
    return dict(root=root / 'ComfyUI')


def prepare_frontend(root, machine, descriptor, report):
    from freevideo_engine import comfy_service
    from freevideo_engine.comfy_source import RECEIPT

    comfy = descriptor['root']
    if comfy == root / 'ComfyUI' and not comfy_service.installed(root) and (
            not comfy.exists() or (comfy / RECEIPT).is_file()):
        report.say('OK', 'ComfyUI', 'Preparing the browser workspace with the existing Eclipse installer.')
        comfy_service.install(root, SOURCE, machine, comfy_service.DEFAULT_PORT, out=report.detail)
        return frontend(root)
    return descriptor


RUNNING_SCRIPT = """
import psutil
from pathlib import Path
import os, sys
main = Path(sys.argv[1]).resolve()
for proc in psutil.process_iter(['cmdline', 'cwd']):
    try:
        arguments = proc.info['cmdline'] or ()
        if proc.pid == os.getpid() or not arguments:
            continue
        script = next((arg for arg in arguments[1:] if not arg.startswith('-') or arg in ('-c', '-m')), '')
        if Path(script).name.lower() == 'main.py' and (
                Path(proc.info['cwd'] or main.parent) / script).resolve() == main:
            sys.exit(3)
    except (OSError, ValueError, psutil.Error):
        continue
"""


def running_comfy(descriptor, machine):
    result = subprocess.run([machine['python'], '-I', '-B', '-c', RUNNING_SCRIPT,
                             str(descriptor['root'] / 'main.py')],
                            capture_output=True, text=True, timeout=20)
    if result.returncode not in (0, 3):
        raise RuntimeError('Could not tell whether Eclipse is running. Close it and check the installed Python.')
    return result.returncode == 3


ROOTS_SCRIPT = '''
import json, sys
sys.path.insert(0, sys.argv.pop(1))
import folder_paths
from pathlib import Path
from utils.extra_config import load_extra_path_config
extra = Path('extra_model_paths.yaml')
if extra.is_file():
    load_extra_path_config(str(extra.resolve()))
# ComfyUI adds output/loras as a save/load location at startup.
folder_paths.add_model_folder_path('loras', str(Path(folder_paths.get_output_directory()) / 'loras'))
print('ECLIPSE_ROOTS=' + json.dumps([folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                    folder_paths.get_folder_paths('loras')]))
'''


def restore_roots(descriptor, machine):
    from freevideo_engine.comfy_launcher_runtime import managed_python

    comfy = descriptor['root']
    if not (comfy / 'folder_paths.py').is_file():
        raise ValueError('Set up ComfyUI for Eclipse first, then run this command again.')
    python = descriptor.get('python') or managed_python(Path(machine['root']), comfy) or machine['python']
    result = subprocess.run([python, '-I', '-B', '-c', ROOTS_SCRIPT, str(comfy)], cwd=comfy,
                            capture_output=True, text=True, encoding='utf-8', timeout=30)
    line = next((s for s in result.stdout.splitlines() if s.startswith('ECLIPSE_ROOTS=')), None)
    if result.returncode or not line:
        raise ValueError('Could not read the ComfyUI folders. Check extra_model_paths.yaml. '
                         + (result.stderr.strip().splitlines() or [''])[-1])
    output, input_, loras = json.loads(line.split('=', 1)[1])
    return Path(output), Path(input_), [Path(folder) for folder in loras]


def doctor_check(root, machine, report, probe=False):
    from freevideo_engine.doctor import missing_required_paths
    model_dir = paths.installed_model_root() if machine or os.environ.get('FREEVIDEO_MODEL_ROOT') else root / 'models' / 'vdn'
    kernel_failed = False
    with environment(FREEVIDEO_MODEL_ROOT=model_dir,
                     FREEVIDEO_VDN_ROOT=machine.get('vdn_root') or paths.vdn_root(),
                     FREEVIDEO_COMFY_ROOT=machine.get('comfy_root') or paths.comfy_root()):
        if report.check_only or not machine:
            # Doctor's Windows temp initialization can make or clean folders.
            locations = dict(vdn=paths.vdn_root(), base=paths.base_path(),
                             checkpoint=paths.checkpoint_path(), comfy=paths.comfy_root())
            result = dict(paths={k: dict(path=str(v), exists=v.is_dir()) for k, v in locations.items()})
            checked = 'Read-only path inspection'
        else:
            env = dict(os.environ, PYTHONPATH=str(SOURCE), PYTHONUTF8='1')
            if machine.get('gpu_uuid'):
                env.setdefault('CUDA_VISIBLE_DEVICES', machine['gpu_uuid'])
            # Use the installed interpreter even if a system Python started this helper.
            command = [machine['python'], '-B', '-m', 'freevideo_engine', 'doctor']
            if probe:
                command.append('--probe')
            run = subprocess.run(command, cwd=SOURCE, env=env, capture_output=True, encoding='utf-8',
                                 errors='replace', text=True, timeout=3600 if probe else 120)
            report.detail(run.stderr)
            try:
                result = json.loads(run.stdout)
            except ValueError:
                report.detail(run.stdout)
                raise ValueError('Doctor could not finish. See the log and run freevideo.cmd doctor.') from None
            kernel_failed = probe and run.returncode != 0
            checked = 'Kernel probes passed' if probe and not run.returncode else 'Kernel probes did not pass' if probe else 'Packages and paths checked'
    report.detail(json.dumps(result, indent=2))
    missing = missing_required_paths(result, video_models=machine.get('video_model') is not False)
    if missing:
        report.todo.append('Use Eclipse setup or Settings > Models to resolve the missing paths.')
        checked += '. Missing paths: ' + ', '.join(result['paths'][name]['path'] for name in missing)
    report.say('WARNING' if missing or kernel_failed else 'OK', 'Doctor', checked + '.',
               'Review the failed GPU probes in the log.' if kernel_failed else None)


def model_files(root, machine, gpu):
    from freevideo_engine import bootstrap, model_status, prepared_model
    from freevideo_engine.image_gen import image_pack
    from freevideo_engine.prompt_vlm import assets as prompt

    model = paths.installed_model_root() if machine or os.environ.get('FREEVIDEO_MODEL_ROOT') else root / 'models' / 'vdn'
    encoder = Path(machine.get('encoder_model_root') or image_pack.shared_root(model))
    fmt = bootstrap.resolve_prepared_format('auto', machine, gpu)
    prepared = prepared_model.select(gpu.capability, model, scale_granularity='int8_convrot' if fmt == 'int8_convrot' else None)
    reuse_cache = Path(machine['cache']) if machine.get('cache') else None
    if reuse_cache and prepared and reuse_cache != Path(prepared['cache']):
        prepared = None
    prior = read_json(Path(machine['setup_run']) / 'plan.json') if machine.get('setup_run') else {}
    for row in bootstrap.installation_model_files(prepared, reuse_cache, prior.get('sampling_caches', not machine)):
        group = model_status.NAMES[model_status.family(row)][0]
        if group == 'Prompt model':
            group = 'Video text encoder'
        yield group, bootstrap.model_target(row, model, encoder, prepared and prepared['directory']), row['bytes']
    packs = {
        'H3 Image': 'h3-image:' + image_pack.default_tier(), 'Qwen Image': 'image',
        'MOSS Image': 'moss-image', 'Music': 'music', 'Sound separation': 'stems', 'Segmentation': 'segment',
    }
    for label, group in packs.items():
        for row in image_pack.rows(group=group):
            yield label, image_pack.target(row, model), row['bytes']
    for row in prompt.catalog()['files']:
        yield 'Prompt reader', prompt.directory(root) / row['file'], row['bytes']


def models_check(root, machine, gpu, report):
    groups = {}
    for group, path, expected in dict.fromkeys(model_files(root, machine, gpu)):
        try:
            present = path.is_file() and path.stat().st_size == expected
        except OSError:
            present = False
        totals = groups.setdefault(group, [0, 0])
        totals[not present] += expected
        report.detail(f'{"Present" if present else "Missing or wrong size"} ({expected:,} bytes): {path}')
    summary = '; '.join(f'{group} {size(present)} present, {size(missing)} missing'
                        for group, (present, missing) in groups.items())
    missing = any(row[1] for row in groups.values())
    location = 'Eclipse verifies downloads and places each file at the catalog path shown in the log.'
    if report.check_only:
        for line in report.lines[:]:
            if line.startswith(('Present (', 'Missing or wrong size (')):
                print(line, flush=True)
        location = 'Eclipse verifies downloads and uses the paths shown above.'
    report.say('WARNING' if missing else 'OK', 'Models',
               f'{summary}. Sizes only, not integrity checks. {location}',
               'Review licenses and install the models you need in Eclipse Settings > Models.' if missing else None)


def face_check(report, installed):
    from freevideo_engine.report_card import checkers, face_model, face_root

    action = 'Set up AuraFace in Eclipse Settings > Page check > Film checks.'
    selected = face_model()
    with environment(FREEVIDEO_FACE_MODEL='auraface'):
        if report.check_only or not installed:
            # Do not start checker interpreters in a no-write run.
            model = Path(face_root('auraface')) / 'models' / 'auraface'
            present = checkers.own_python('faces').is_file() and any(model.glob('*.onnx'))
            report.say('OK' if present else 'WARNING', 'Face checker',
                       'AuraFace files found. Runtime not tested.' if present else 'AuraFace files not found. Setup was not run.',
                       action if not present else None)
        else:
            state = checkers.status()['faces']
            if not state['ok']:
                def logged_run(command, **kwargs):
                    result = subprocess.run(command, **kwargs)
                    report.detail(result.stdout)
                    report.detail(result.stderr)
                    return result
                checkers.start_setup('faces', wait=True, run=logged_run)
                state = checkers.status(refresh=True)['faces']
            reason = checkers.setup_state('faces').get('error') or state.get('why', '')
            report.say('OK' if state['ok'] else 'NEEDS ACTION', 'Face checker',
                       'AuraFace is ready (Apache 2.0).' if state['ok'] else 'AuraFace is not ready. ' + reason,
                       None if state['ok'] else action)
    if selected != 'auraface':
        report.say('NEEDS ACTION', 'Face checker selection',
                   'Eclipse was configured to use another face model. This helper only checks and installs AuraFace.',
                   'Set FREEVIDEO_FACE_MODEL to auraface for Eclipse before starting it.')


def upscaler_check(descriptor, report):
    """Kandinsky Video SR 2.0 (the default 4K and master upscaler) needs its custom nodes and model files in ComfyUI.
    Without them Eclipse quietly falls back to RelayVSR, then Real-ESRGAN, so a second PC would make softer masters
    and nobody would know. Only looks for the files; ComfyUI checks they load."""
    from freevideo_engine.kandinsky_upscale import FILES
    comfy = Path(descriptor['root'])
    nodes = comfy / 'custom_nodes'
    has_nodes = nodes.is_dir() and any('kandinskysr' in p.name.lower().replace('-', '') for p in nodes.iterdir() if p.is_dir())
    missing = [f'models/{folder}/kandinsky-sr/{prefix}*' for folder, prefix in FILES.values()
               if not any((comfy / 'models' / folder / 'kandinsky-sr').glob(prefix + '*.safetensors'))]
    if has_nodes and not missing:
        report.say('OK', '4K upscaler', 'Kandinsky Video SR 2.0 nodes and model files found.')
        return
    gaps = (['the ComfyUI-KandinskySR custom nodes'] if not has_nodes else []) + missing
    report.say('WARNING', '4K upscaler',
               'Kandinsky Video SR 2.0 is not complete (missing: ' + ', '.join(gaps) + '). 4K and master copies will use '
               'the RelayVSR or Real-ESRGAN fallback, which look softer.',
               f'Copy ComfyUI\\custom_nodes\\ComfyUI-KandinskySR and the models\\*\\kandinsky-sr folders from the first PC into {comfy}, '
               'then restart Eclipse (ComfyUI 0.44 or newer is needed).')


def restore_backup(folder, descriptor, machine, report):
    if folder is None:
        report.say('OK', 'Restore', 'No backup selected.')
        return
    folder = folder.expanduser().resolve()
    if not (folder / 'last-backup.json').is_file():
        report.say('NEEDS ACTION', 'Restore', f'No last-backup.json in {folder}. Nothing was restored.',
                   'Choose the backup folder containing last-backup.json.')
        return
    if report.check_only or not machine:
        report.say('OK' if report.check_only else 'NEEDS ACTION', 'Restore',
                   f'Backup found at {folder}. Nothing was restored.',
                   'Run the command without --check-only after Eclipse is installed.')
        return
    if running_comfy(descriptor, machine):
        report.say('NEEDS ACTION', 'Restore', 'Eclipse or ComfyUI is still running. Nothing was restored.',
                   'Close Eclipse and ComfyUI, then run the same command again.')
        return
    output, input_, loras = restore_roots(descriptor, machine)
    expected = {name for name, _ in keeping.sources(output, input_, loras)}
    unmatched = [p.name for p in folder.iterdir()
                 if p.is_dir() and re.fullmatch(r'loras(?:-\d+)?', p.name) and p.name not in expected]
    if unmatched:
        report.say('WARNING', 'Restore', 'No destination for ' + ', '.join(sorted(unmatched)) + '. Those LoRAs were not copied.',
                   'Add the corresponding LoRA folders to ComfyUI extra_model_paths.yaml and rerun restore.')
    report.detail(f'Restore destinations: output={output}, input={input_}, LoRAs={loras}')
    keeping.save_settings({'backup_folder': str(folder)})
    skipped = []

    class RestoreLog(logging.Handler):
        def emit(self, record):
            skipped.append(record.getMessage())
            report.detail(skipped[-1])

    logger, handler = logging.getLogger(keeping.__name__), RestoreLog()
    logger.addHandler(handler)
    try:
        result = keeping.restore(output, input_, folder, loras=loras)
    finally:
        logger.removeHandler(handler)
    report.say('WARNING' if skipped else 'OK', 'Restore',
               f"Copied {result['copied']} files ({result['bytes']:,} bytes), kept {result['kept']} existing files."
               + (f' Could not copy {len(skipped)} files. See the log.' if skipped else ''),
               'Check the restore warnings in the log and run the command again.' if skipped else None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup', type=Path, help='Folder containing last-backup.json')
    parser.add_argument('--check-only', action='store_true', help='Inspect only. Do not write files, including a log.')
    parser.add_argument('--yes', action='store_true', help='Do not prompt for input.')
    parser.add_argument('--accept-model-license', action='store_true', help='With --yes, pass explicit license acceptance to normal setup.')
    parser.add_argument('--probe', action='store_true', help='Run doctor GPU kernel probes and save their results.')
    args = parser.parse_args(argv)
    if args.probe and args.check_only:
        parser.error('--probe writes a results file and cannot be used with --check-only')
    if args.accept_model_license and not args.yes:
        parser.error('--accept-model-license requires --yes')
    root = paths.data_root().resolve()
    report = Report(root, args.check_only)
    machine = installation(root)

    def step(name, work, action):
        try:
            return work()
        except (OSError, ValueError, RuntimeError, ImportError, KeyError, TypeError, PackError, subprocess.SubprocessError) as error:
            report.detail(f'{type(error).__name__}: {error}')
            report.say('NEEDS ACTION', name, str(error) or action, action)
            return None

    gpu = step('PC check', lambda: pc_check(root, machine, report), 'Check the PC requirements in the README.')
    if not machine and not args.check_only and platform.system() == 'Windows' and (
            args.accept_model_license or not args.yes and sys.stdin.isatty()):
        report.say('WARNING', 'Installation',
                   'Opening existing Eclipse setup. Review its plan and model license before approving downloads.')
        code = step('Installation', lambda: run_setup(root, report, args.accept_model_license), 'Run setup.cmd again.')
        report.detail(f'Existing setup returned {code}.')
        machine = installation(root) if code == 0 else {}
    if machine.get('setup_run'):
        report.detail(f"Existing setup log directory: {machine['setup_run']}")
    report.say('OK' if machine else 'NEEDS ACTION', 'Installation',
               f'Eclipse engine installed at {root}.' if machine else 'Eclipse engine setup is not complete.',
               None if machine else 'Run setup.cmd and approve its plan, then rerun this command.')
    descriptor = step('ComfyUI', lambda: frontend(root), 'Check the ComfyUI location in the Eclipse launcher.')
    if machine and descriptor and not args.check_only and platform.system() == 'Windows':
        descriptor = step('ComfyUI', lambda: prepare_frontend(root, machine, descriptor, report),
                          'Install or repair ComfyUI with the Eclipse launcher.')
    if machine and descriptor and not (descriptor['root'] / 'folder_paths.py').is_file():
        report.say('NEEDS ACTION', 'ComfyUI', f"No browser workspace found at {descriptor['root']}.",
                   'Select or install ComfyUI in the Eclipse launcher.')
    step('Doctor', lambda: doctor_check(root, machine, report, args.probe and bool(machine)),
         'Run freevideo.cmd doctor after setup.')
    if gpu is None:
        gpu = Hardware('', (0, 0), 0, 0, 0, 0)
    step('Models', lambda: models_check(root, machine, gpu, report), 'Review model availability in Eclipse Settings > Models.')
    step('Face checker', lambda: face_check(report, bool(machine)), 'Set up AuraFace in Eclipse Settings > Film checks.')
    if descriptor:
        step('4K upscaler', lambda: upscaler_check(descriptor, report), 'Install Kandinsky Video SR 2.0 in ComfyUI.')
    backup = args.backup
    if not args.yes and not args.check_only and backup is None and sys.stdin.isatty():
        choice = input('Backup folder (press Enter to skip): ').strip().strip('"')
        backup = Path(choice) if choice else None
    if descriptor or backup is None or not machine or args.check_only:
        step('Restore', lambda: restore_backup(backup, descriptor, machine, report),
             'Check the backup and ComfyUI folders, then rerun restore.')
    return report.finish()


if __name__ == '__main__':
    raise SystemExit(main())
