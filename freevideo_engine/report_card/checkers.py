"""Whether the film checks can really run on this computer (fork addition).

The face check and the speech check each run in a Python of their own (faces.py, hear.py). Finding that Python is not
enough: one whose packages or model files are missing fails on every take, and a film then keeps takes nobody scored.
status() starts each one once with a small test (its packages import and its model is on disk, nothing is downloaded)
and says in plain words what is missing. The answer is kept for a few minutes; Settings and the film's Check read it.
"""
import json
import os
import subprocess
import threading
import time

KEEP_SECONDS = 600
TIMEOUT = 90

FACE_TEST = '''
import json, os, sys
try:
    import cv2, insightface, onnxruntime
except Exception as error:
    print(json.dumps(dict(ok=False, why='a package is missing (%%s)' %% error))); sys.exit(0)
folder = %(folder)r or os.path.join(os.path.expanduser('~'), '.insightface', 'models', 'buffalo_l')
found = os.path.isdir(folder) and any(name.endswith('.onnx') for name in os.listdir(folder))
print(json.dumps(dict(ok=bool(found), why='' if found else 'the face model (%(model)s) is not on this computer yet')))
'''

SPEECH_TEST = '''
import json, sys
try:
    import faster_whisper
    from faster_whisper.utils import download_model
except Exception as error:
    print(json.dumps(dict(ok=False, why='a package is missing (%s)' % error))); sys.exit(0)
try:
    download_model('small.en', local_files_only=True)
    print(json.dumps(dict(ok=True, why='')))
except Exception:
    print(json.dumps(dict(ok=False, why='the speech model (small.en) is not on this computer yet')))
'''

HELP = dict(
    faces='Press Set up, or set FREEVIDEO_FACE_PYTHON to a Python that has insightface, onnxruntime and opencv-python, then restart Eclipse.',
    speech='Press Set up, or set FREEVIDEO_SPEECH_PYTHON to a Python that has faster-whisper, then restart Eclipse.')

_kept, _lock = {}, threading.Lock()

# Set up (one click in Settings): each checker gets a Python environment of its own under the user's home folder, with a
# fixed list of packages and its model. Nothing in a request chooses a folder, a package or a program.
PACKAGES = dict(faces=('insightface', 'onnxruntime', 'opencv-python-headless', 'numpy', 'huggingface_hub'),
                speech=('faster-whisper', 'numpy'))
AURAFACE = 'fal/AuraFace-v1'    # Apache 2.0: the face model for commercial use (report_card.face_model)
MODEL = dict(
    faces="from insightface.app import FaceAnalysis; FaceAnalysis(name='buffalo_l', providers=['CPUExecutionProvider'])",
    auraface="import sys; from huggingface_hub import snapshot_download; snapshot_download(%r, local_dir=sys.argv[1])" % AURAFACE,
    speech="from faster_whisper.utils import download_model; download_model('small.en')")
SETUP_TIMEOUT = 1800
_setups = {}


def home():
    from pathlib import Path
    return Path.home() / '.eclipse' / 'checkers'


def own_python(name):
    """Where the Python of a checker set up by Eclipse sits (it may not exist yet)."""
    folder = home() / name
    return folder / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def setup_state(name):
    with _lock:
        return dict(_setups.get(name) or dict(phase='idle', error=''))


def face_test():
    """FACE_TEST for the face model in use (its packages import and its files are on disk)."""
    from . import face_model, face_root
    model = face_model()
    folder = '' if model == 'buffalo_l' else os.path.join(face_root(model), 'models', model)
    return FACE_TEST % dict(folder=folder, model=model)


def _last_line(text):
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    return lines[-1][:300] if lines else 'no message'


def _setup(name, run=subprocess.run):
    """Makes the environment, installs the packages and fetches the model; returns '' or what went wrong."""
    import sys
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    python = own_python(name)

    def step(phase, command):
        with _lock:
            _setups[name] = dict(phase=phase, error='')
        try:
            result = run(command, capture_output=True, text=True, timeout=SETUP_TIMEOUT, creationflags=flags)
        except subprocess.TimeoutExpired:
            return 'it took more than %d minutes' % (SETUP_TIMEOUT // 60)
        except OSError as error:
            return str(error)
        return '' if result.returncode == 0 else _last_line(result.stderr or result.stdout)
    if not python.is_file():
        python.parent.parent.parent.mkdir(parents=True, exist_ok=True)
        wrong = step('environment', [sys.executable, '-m', 'venv', str(python.parent.parent)])
        if wrong:
            return 'this Python could not make an environment of its own (%s)' % wrong
    wrong = step('packages', [str(python), '-m', 'pip', 'install', '--disable-pip-version-check', *PACKAGES[name]])
    if wrong:
        return 'a package could not be installed (%s)' % wrong
    command = [str(python), '-c', MODEL[name]]
    if name == 'faces':
        from . import face_model, face_root
        if face_model() == 'auraface':
            command = [str(python), '-c', MODEL['auraface'], os.path.join(face_root('auraface'), 'models', 'auraface')]
    wrong = step('model', command)
    if wrong:
        return 'the model could not be fetched (%s)' % wrong
    return ''


def start_setup(name, run=subprocess.run, wait=False):
    """Starts setting a checker up in the background (once at a time); its progress is in status()."""
    if name not in PACKAGES:
        raise ValueError('Unknown checker')
    with _lock:
        if (_setups.get(name) or {}).get('phase') in ('environment', 'packages', 'model'):
            return False
        _setups[name] = dict(phase='environment', error='')

    def work():
        try:
            wrong = _setup(name, run)
        except Exception as error:  # noqa: BLE001 - shown on the row, never raised into the server
            wrong = str(error) or type(error).__name__
        with _lock:
            _setups[name] = dict(phase='failed' if wrong else 'done', error=wrong)
            _kept.pop(name, None)       # the next status() tests it again
    thread = threading.Thread(target=work, name='eclipse-checker-setup-' + name, daemon=True)
    thread.start()
    if wait:
        thread.join()
    return True


def probe(python, test, timeout=TIMEOUT):
    """(ok, why) from running `test` in `python`; why is empty when it works."""
    if not python:
        return False, 'no Python for it was found'
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    try:
        result = subprocess.run([python, '-I', '-c', test], capture_output=True, text=True, timeout=timeout, creationflags=flags)
        answer = json.loads(result.stdout.strip().splitlines()[-1])
        return bool(answer['ok']), str(answer.get('why') or '')
    except subprocess.TimeoutExpired:
        return False, 'it did not answer in %d seconds' % timeout
    except (OSError, ValueError, IndexError, KeyError, TypeError):
        return False, 'its Python could not be started'


def status(refresh=False, now=time.monotonic):
    """{'faces': {ok, python, why, help}, 'speech': {...}}; each test runs at most once every KEEP_SECONDS."""
    from . import face_python
    from .speech import speech_python
    found = {}
    for name, python, test in (('faces', face_python(), face_test()), ('speech', speech_python(), SPEECH_TEST)):
        with _lock:
            kept = _kept.get(name)
            if refresh or kept is None or kept[0] != python or now() - kept[1] > KEEP_SECONDS:
                kept = (python, now(), probe(python, test))
                _kept[name] = kept
        ok, why = kept[2]
        found[name] = dict(ok=ok, python=python, why=why, help='' if ok else HELP[name], setup=setup_state(name))
    return found


def ready():
    """(faces, speech) as two booleans, for the film's warnings; a failed test of the tests counts as not ready."""
    try:
        found = status()
        return found['faces']['ok'], found['speech']['ok']
    except Exception:  # noqa: BLE001 - never stops a plan
        return False, False
