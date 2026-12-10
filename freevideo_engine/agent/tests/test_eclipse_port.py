"""Finding Eclipse when another ComfyUI holds 8188: python -m unittest freevideo_engine.agent.tests.test_eclipse_port"""
import importlib.util
import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('eclipse_port', ROOT / 'scripts' / 'eclipse_port.py')
eclipse_port = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eclipse_port)


def serve(port, eclipse):
    """A ComfyUI on this port: Eclipse lists FreeVideoGenerate, another ComfyUI answers {} like ComfyUI does."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            known = eclipse and self.path.endswith('/FreeVideoGenerate')
            body = json.dumps({'FreeVideoGenerate': {}} if known else {}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def free_block(size=3):
    """A start port with `size` unused ports after it."""
    for _ in range(50):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            first = probe.getsockname()[1]
        if first + size < 65535 and not any(eclipse_port.in_use(first + n) for n in range(size)):
            return first
    raise unittest.SkipTest('no free ports')


class FindTest(unittest.TestCase):
    def test_other_comfy_on_first_port_is_skipped(self):
        first = free_block()
        other = serve(first, eclipse=False)
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        self.assertEqual(eclipse_port.find(first, 3), ('free', first + 1))
        mine = serve(first + 1, eclipse=True)
        self.addCleanup(mine.server_close)
        self.addCleanup(mine.shutdown)
        self.assertEqual(eclipse_port.find(first, 3), ('running', first + 1))

    def test_nothing_running_takes_first_port(self):
        first = free_block()
        self.assertEqual(eclipse_port.find(first, 3), ('free', first))


class LaunchTest(unittest.TestCase):
    def test_starts_fork_on_free_port_then_opens_it(self):
        with mock.patch.object(eclipse_port, 'find', return_value=('free', 8189)), \
                mock.patch.object(eclipse_port, 'is_eclipse', side_effect=[False, True, True]), \
                mock.patch.object(eclipse_port.time, 'sleep'), \
                mock.patch.object(eclipse_port.subprocess, 'Popen') as popen, \
                mock.patch.object(eclipse_port.webbrowser, 'open') as browser:
            self.assertEqual(eclipse_port.launch(r'C:\fork\start-freevideo-fork.cmd'), 0)
        self.assertIn('--port 8189', popen.call_args[0][0])
        browser.assert_called_once_with('http://127.0.0.1:8189/?freevideo=launch')

    def test_running_eclipse_opens_without_starting(self):
        with mock.patch.object(eclipse_port, 'find', return_value=('running', 8188)), \
                mock.patch.object(eclipse_port.subprocess, 'Popen') as popen, \
                mock.patch.object(eclipse_port.webbrowser, 'open') as browser:
            self.assertEqual(eclipse_port.launch('start.cmd'), 0)
        popen.assert_not_called()
        browser.assert_called_once_with('http://127.0.0.1:8188/?freevideo=launch')


if __name__ == '__main__':
    unittest.main()
