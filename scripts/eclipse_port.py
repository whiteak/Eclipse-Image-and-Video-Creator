"""Find the port Eclipse answers on, or the port it should start on.

Another ComfyUI (Stability Matrix, for example) may already hold 8188. A server only counts as Eclipse when its
/object_info lists FreeVideoGenerate; any other answer means "taken by something else", so Eclipse moves on.

    python scripts/eclipse_port.py            prints  running <port>  or  free <port>  (exit 0), or  none  (exit 1)
    python scripts/eclipse_port.py --url      prints the running Eclipse's URL (exit 1 when none answers)
    python scripts/eclipse_port.py --launch <start-freevideo-fork.cmd>
                                              opens Eclipse in the browser, starting it on a free port first if needed
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

FIRST, COUNT = 8188, 12
START_WAIT_SECONDS = 600  # a cold start imports Torch and every node; the fork's own window shows a crash
NODE = 'FreeVideoGenerate'


def is_eclipse(port, timeout=2.):
    """True only when the server on this port has Eclipse's nodes loaded."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open('http://127.0.0.1:%d/object_info/%s' % (port, NODE), timeout=timeout) as reply:
            return NODE in json.loads(reply.read(1 << 20) or b'{}')
    except (OSError, ValueError):
        return False


def in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(.5)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def find(first=FIRST, count=COUNT):
    """('running', port) for the first port with Eclipse on it, else ('free', port) for the first unused port."""
    free = None
    for port in range(first, first + count):
        if not in_use(port):
            free = port if free is None else free
        elif is_eclipse(port):
            return 'running', port
    return ('free', free) if free is not None else ('none', None)


def eclipse_url(default='http://127.0.0.1:8188'):
    state, port = find()
    return 'http://127.0.0.1:%d' % port if state == 'running' else default


def launch(start_script, wait=START_WAIT_SECONDS):
    """Open the running Eclipse, or start the fork on the first free port and open it once its nodes answer."""
    state, port = find()
    if state == 'free':
        # Minimised, in its own window, as before; the fork's start script passes extra arguments on to ComfyUI.
        subprocess.Popen('start "Eclipse server (port %d)" /min "%s" --port %d' % (port, start_script, port),
                         shell=True, cwd=os.path.dirname(os.path.abspath(start_script)))
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not is_eclipse(port):
            time.sleep(2)
        if not is_eclipse(port):
            return 1
    elif state != 'running':
        return 1
    # ?freevideo=launch is the mark that brings the Eclipse workspace over the ComfyUI page (web/launch_visit.js).
    webbrowser.open('http://127.0.0.1:%d/?freevideo=launch' % port)
    return 0


def main(argv):
    if argv[:1] == ['--launch'] and len(argv) == 2:
        return launch(argv[1])
    state, port = find()
    if '--url' in argv:
        if state != 'running':
            print('none')
            return 1
        print('http://127.0.0.1:%d' % port)
        return 0
    print(state if port is None else '%s %d' % (state, port))
    return 0 if port is not None else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
