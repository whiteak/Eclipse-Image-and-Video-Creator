"""Prepare the pinned CPU-only ComfyUI and supervise a disposable test server."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CACHE = HERE / '.cache'
LOG = HERE / 'comfyui.log'
PIN = json.loads((REPO / 'freevideo_engine/dependencies.json').read_text(encoding='utf-8'))['encoder']
FRONTEND = next(line for line in (REPO / 'constraints/windows-portable.txt').read_text(encoding='utf-8').splitlines()
                if line.startswith('comfyui-frontend-package=='))
# QuickJS runs the existing server-side timeline rules. Use a non-yanked
# PyAV build for the test media (the app's 18.1.0 pin was yanked).
NODE_PACKAGES = ('quickjs==1.19.4', 'av==19.0.2')
PORT = 8188


def prepare():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('Run the Eclipse browser tests with Python 3.12.')
    CACHE.mkdir(exist_ok=True)
    comfy = CACHE / ('ComfyUI-' + PIN['comfy_commit'][:12])
    if not (comfy / 'main.py').is_file():
        comfy.mkdir(exist_ok=True)
        subprocess.run(['git', 'init', '-q', str(comfy)], check=True)
        subprocess.run(['git', 'fetch', '--depth=1', PIN['comfy_url'], PIN['comfy_commit']], cwd=comfy, check=True)
        subprocess.run(['git', 'checkout', '--detach', 'FETCH_HEAD'], cwd=comfy, check=True)
    env = CACHE / 'venv'
    python = env / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    stamp = env / 'requirements.json'
    requirements = [PIN['comfy_commit'], FRONTEND, *NODE_PACKAGES, sys.version]
    try:
        installed = json.loads(stamp.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        installed = None
    if not python.is_file():
        subprocess.run([sys.executable, '-m', 'venv', str(env)], check=True)
    if installed != requirements:
        pip = [str(python), '-m', 'pip', '--disable-pip-version-check', '--cache-dir', str(CACHE / 'pip'), 'install']
        subprocess.run([*pip, '--index-url', 'https://download.pytorch.org/whl/cpu',
                        'torch', 'torchvision', 'torchaudio'], check=True)
        subprocess.run([*pip, '-r', str(comfy / 'requirements.txt'), FRONTEND, *NODE_PACKAGES], check=True)
        stamp.write_text(json.dumps(requirements), encoding='utf-8')
    node = comfy / 'custom_nodes' / 'FreeVideo'
    if not node.is_symlink():
        node.symlink_to(REPO, target_is_directory=True)
    if node.resolve() != REPO:
        raise SystemExit(f'Unexpected custom node checkout: {node}')
    return comfy, python


def serve(comfy, python, root):
    from struct import pack
    from zlib import compress, crc32

    # A plain magenta PNG held as the final picture of each test film.
    def png_chunk(kind, body):
        return pack('>I', len(body)) + kind + body + pack('>I', crc32(kind + body))

    card = root / 'input/eclipse-brands/e2e'
    card.mkdir(parents=True)
    width, height = 320, 180
    data = (b'\x00' + bytes((240, 20, 200)) * width) * height
    (card / 'card.png').write_bytes(b'\x89PNG\r\n\x1a\n'
                                   + png_chunk(b'IHDR', pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
                                   + png_chunk(b'IDAT', compress(data)) + png_chunk(b'IEND', b''))
    (card / 'brand.json').write_text(json.dumps(dict(card='card.png', saturation=1, sharpen=0, grain=0,
                                                    outro=dict(after=1, fade=.5, hold=1))), encoding='utf-8')
    for label in ('output', 'user', 'temp', 'engine', 'keeping'):
        (root / label).mkdir()
    env = dict(os.environ, ECLIPSE_FAKE_TAKES='1', FREEVIDEO_AGENT='1', FREEVIDEO_HOME=str(root / 'engine'),
               FREEVIDEO_MODEL_ROOT=str(root / 'engine' / 'models'), FREEVIDEO_KEEP_MODELS='off',
               ECLIPSE_HOME=str(root / 'keeping'), PYTHONUNBUFFERED='1', HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', FREEVIDEO_COMFY_ROOT=str(comfy))
    cmd = [str(python), '-B', 'main.py', '--cpu', '--listen', '127.0.0.1', '--port', str(PORT),
           '--disable-auto-launch', '--disable-all-custom-nodes', '--whitelist-custom-nodes', 'FreeVideo',
           '--input-directory', str(root / 'input'), '--output-directory', str(root / 'output'),
           '--user-directory', str(root / 'user'), '--temp-directory', str(root / 'temp')]
    with LOG.open('a', encoding='utf-8') as log, subprocess.Popen(cmd, cwd=comfy, env=env, stdout=log,
                                                                   stderr=subprocess.STDOUT) as process:
        def stop(*_):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
        try:
            deadline = time.monotonic() + 120
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with urlopen(f'http://127.0.0.1:{PORT}/?freevideo=launch', timeout=2) as reply:
                        if reply.status == 200:
                            print(f'Eclipse is listening on port {PORT}. Log: {LOG}')
                            break
                except (OSError, URLError):
                    time.sleep(.25)
            else:
                raise SystemExit(f'Eclipse did not start. Read {LOG}.')
            raise SystemExit(process.wait())
        except KeyboardInterrupt:
            pass
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    LOG.write_text('', encoding='utf-8')
    comfy, python = prepare()
    if not args.prepare_only:
        with TemporaryDirectory(prefix='eclipse-e2e-') as folder:
            serve(comfy, python, Path(folder))


if __name__ == '__main__':
    main()
