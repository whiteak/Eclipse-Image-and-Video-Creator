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
    print(json.dumps(dict(ok=False, why='a package is missing (%s)' % error))); sys.exit(0)
folder = os.path.join(os.path.expanduser('~'), '.insightface', 'models', 'buffalo_l')
found = os.path.isdir(folder) and any(name.endswith('.onnx') for name in os.listdir(folder))
print(json.dumps(dict(ok=bool(found), why='' if found else 'the face model (buffalo_l) is not on this computer yet')))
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
    faces='Set FREEVIDEO_FACE_PYTHON to a Python that has insightface, onnxruntime and opencv-python, then restart Eclipse.',
    speech='Set FREEVIDEO_SPEECH_PYTHON to a Python that has faster-whisper, then restart Eclipse.')

_kept, _lock = {}, threading.Lock()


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
    for name, python, test in (('faces', face_python(), FACE_TEST), ('speech', speech_python(), SPEECH_TEST)):
        with _lock:
            kept = _kept.get(name)
            if refresh or kept is None or kept[0] != python or now() - kept[1] > KEEP_SECONDS:
                kept = (python, now(), probe(python, test))
                _kept[name] = kept
        ok, why = kept[2]
        found[name] = dict(ok=ok, python=python, why=why, help='' if ok else HELP[name])
    return found


def ready():
    """(faces, speech) as two booleans, for the film's warnings; a failed test of the tests counts as not ready."""
    try:
        found = status()
        return found['faces']['ok'], found['speech']['ok']
    except Exception:  # noqa: BLE001 - never stops a plan
        return False, False
