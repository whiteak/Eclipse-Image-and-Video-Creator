"""dots.tts, the stronger dubbing voice (11 Dec 2026), set up in a Python of its own.

dots.tts-soar (dots-studio, Apache-2.0 code and weights: cleared for videos that are sold) copies a voice from a short
recording and its transcript. In 2026's Seed-TTS English test it matched the voice closer than CosyVoice3 (similarity
77 against 72) at a lower word error rate. It is a 2B model (about 5.2 GB of files, bf16 on the graphics card).

Its packages are pinned apart from Eclipse's (it was built and tested on transformers 4.57 and torch 2.8), so like the
Sound Studio it runs in its own Python under ~/.eclipse/voice-dots, made with one call to `Setup`. Left out on purpose:
gradio (its demo page), WeTextProcessing (needs pynini, which has no Windows build) and lingua (a language guesser of
a few hundred MB); the dubbing worker never asks either for anything, so `shim/` gives the two imports a stand-in.

Run `python -m freevideo_engine.dubbing.dots setup` to set it up from a command line (the PC test does).
"""
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

MODEL_REPO = 'dots-studio/dots.tts-soar'
MODEL_REVISION = '2f9b3e18d70d670d4c701da2dc55ded5755815ce'   # 11 Aug 2026, the files checked on 11 Dec 2026
MODEL_FILE = 'model.safetensors'
CODE_COMMIT = '4cf7d6b13f42066f97784e7d7cf2a9ed5f956997'      # dots.tts 0.3.1, 30 Oct 2026
PACKAGE = 'dots.tts @ git+https://github.com/studio-dots-ai/dots.tts.git@%s' % CODE_COMMIT
TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
# The authors' constraints/recommended.txt where it pins a version; the rest are what the inference code imports,
# plus what the Eclipse dubbing worker itself needs (av for the tempo change, psutil for its memory checks).
REQUIREMENTS = (
    'torch==2.8.0', 'torchaudio==2.8.0', 'transformers==4.57.0', 'librosa==0.11.0', 'soundfile==0.13.1',
    'numpy==2.2.6', 'pydantic==2.12.5', 'PyYAML==6.0.3', 'safetensors==0.8.0rc0', 'huggingface-hub', 'loguru',
    'langcodes', 'einops', 'torchdiffeq', 'tqdm', 'av', 'psutil',
)
SETUP_BYTES = 16 * 2**30      # about 5.2 GB of model and a PyTorch of its own
SETUP_TIMEOUT = 3 * 3600
FETCH = ("import sys; from huggingface_hub import snapshot_download; "
         "snapshot_download(%r, revision=%r, local_dir=sys.argv[1])" % (MODEL_REPO, MODEL_REVISION))
STEPS = 24                    # the model card says 10 to 32, more is better; a dubbed line is short


def home():
    return Path(os.environ.get('ECLIPSE_HOME') or Path.home() / '.eclipse') / 'voice-dots'


def own_python():
    return home() / 'python' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def model_folder():
    return home() / 'models' / 'dots.tts-soar'


def shim_folder():
    return Path(__file__).with_name('shim')


def ready():
    return own_python().is_file() and (model_folder() / MODEL_FILE).is_file() and (home() / 'packages.ok').is_file()


def _last_line(text):
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    return lines[-1][:300] if lines else 'no message'


class Setup:
    """A Python of its own, the pinned packages, the model files. Progress is read from state()."""

    def __init__(self, run=subprocess.run, free=lambda folder: shutil.disk_usage(folder).free):
        self.run, self.free, self.lock, self.value = run, free, threading.Lock(), dict(phase='idle', error='')

    def state(self):
        with self.lock:
            return dict(self.value, ready=ready())

    def _step(self, phase, command):
        with self.lock:
            self.value = dict(phase=phase, error='')
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        try:
            result = self.run(command, capture_output=True, text=True, timeout=SETUP_TIMEOUT, creationflags=flags)
        except subprocess.TimeoutExpired:
            return 'it took more than %d hours' % (SETUP_TIMEOUT // 3600)
        except OSError as error:
            return str(error)
        return '' if result.returncode == 0 else _last_line(result.stderr or result.stdout)

    def work(self):
        python = own_python()
        if not ready():
            home().mkdir(parents=True, exist_ok=True)
            free = self.free(home())
            if free < SETUP_BYTES:
                return 'the drive has %.0f GB free and set-up needs about %d GB' % (free / 2**30, SETUP_BYTES // 2**30)
        if not python.is_file():
            wrong = self._step('environment', [sys.executable, '-m', 'venv', str(python.parent.parent)])
            if wrong:
                return 'this Python could not make an environment of its own (%s)' % wrong
        marker = home() / 'packages.ok'
        if not marker.is_file():
            pip = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check']
            wrong = self._step('packages', pip + ['--extra-index-url', TORCH_INDEX, *REQUIREMENTS])
            if not wrong:
                # Its own dependency list would pull in gradio, WeTextProcessing and lingua: see the module notes.
                wrong = self._step('packages', pip + ['--no-deps', PACKAGE])
            if wrong:
                return 'the packages could not be installed (%s)' % wrong
            marker.write_text(CODE_COMMIT + '\n', encoding='utf-8')
        if not (model_folder() / MODEL_FILE).is_file():
            model_folder().mkdir(parents=True, exist_ok=True)
            wrong = self._step('model', [str(python), '-c', FETCH, str(model_folder())])
            if wrong:
                return 'the model could not be fetched (%s)' % wrong
        return ''

    def start(self, wait=False):
        with self.lock:
            if self.value['phase'] in ('environment', 'packages', 'model'):
                return False
            self.value = dict(phase='environment', error='')

        def work():
            try:
                wrong = self.work()
            except Exception as error:  # noqa: BLE001 - reported, never raised into the server
                wrong = str(error) or type(error).__name__
            with self.lock:
                self.value = dict(phase='failed' if wrong else 'done', error=wrong)
        thread = threading.Thread(target=work, name='eclipse-dots-setup', daemon=True)
        thread.start()
        if wait:
            thread.join()
        return True


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] != ['setup']:
        print('usage: python -m freevideo_engine.dubbing.dots setup')
        return 2
    setup = Setup()
    setup.start(wait=True)
    state = setup.state()
    print('dots.tts ready' if state['ready'] else 'dots.tts set-up failed: %s' % state['error'])
    return 0 if state['ready'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
