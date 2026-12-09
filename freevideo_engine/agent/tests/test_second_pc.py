"""Second-PC helper: exercise actual catalogs and restore without a Windows GPU."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from freevideo_engine import keeping
from freevideo_engine.report_card import checkers, face_model
from scripts import second_pc as pc


class SecondPC(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.install = self.root / 'Eclipse install'
        self.install.mkdir()
        self.backup = self.root / 'PC one backup'
        self.backup.mkdir()
        self.comfy = self.install / 'ComfyUI'
        self.comfy.mkdir()
        self.data = self.root / 'preferences'
        self.models = self.install / 'models' / 'vdn'
        self.machine = dict(ready=True, root=str(self.install), python=sys.executable, model_root=str(self.models))
        (self.install / 'machine.json').write_text(json.dumps(self.machine), encoding='utf-8')
        self.enterContext(patch.dict(os.environ, dict(
            FREEVIDEO_HOME=str(self.install), FREEVIDEO_MODEL_ROOT=str(self.models),
            FREEVIDEO_COMFY_ROOT=str(self.comfy), ECLIPSE_HOME=str(self.data),
            FREEVIDEO_DOCUMENTS_HOME=str(self.root / 'documents'))))

    def put_backup(self, name, value):
        path = self.backup / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')
        return path

    def call(self, *args):
        output = StringIO()
        with redirect_stdout(output):
            code = pc.main(list(args))
        return code, output.getvalue()

    def test_check_only_does_not_create_or_change_files(self):
        self.put_backup('last-backup.json', '{}')
        self.put_backup('brands/example/brand.json', '{}')
        def snapshot():
            return {p.relative_to(self.root): None if p.is_dir() else (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.root.rglob('*')}

        before = snapshot()
        smi = subprocess.CompletedProcess([], 0, 'GPU-abc, RTX 4070, 12288, 12000, 590.01, 8.9\n', '')
        with patch.object(pc.platform, 'system', return_value='Windows'), \
                patch.object(pc.platform, 'release', return_value='11'), \
                patch.object(pc.system, 'nvidia_smi', return_value='nvidia-smi'), \
                patch.object(pc.system, 'system_memory', return_value=dict(total_bytes=32 * pc.GiB,
                                                                           available_bytes=24 * pc.GiB)), \
                patch.object(pc.subprocess, 'run', return_value=smi) as run, \
                patch.object(checkers, 'start_setup') as faces, patch.object(pc, 'run_setup') as setup:
            _, output = self.call('--check-only', '--yes', '--backup', str(self.backup))
        self.assertEqual(before, snapshot())
        self.assertIn('RTX 4070', output)
        self.assertIn('driver 590.01', output)
        self.assertIn('Read-only path inspection', output)
        self.assertIn('No log file was written', output)
        self.assertIn('Backup found', output)
        run.assert_called_once()
        faces.assert_not_called()
        setup.assert_not_called()

    def test_missing_marker_is_refused_before_reading_comfy_or_saving_settings(self):
        report = pc.Report(self.install, False)
        with patch.object(pc, 'running_comfy') as running:
            pc.restore_backup(self.backup, dict(root=self.comfy), self.machine, report)
        self.assertIn('No last-backup.json', '\n'.join(report.lines))
        self.assertFalse(keeping.settings_file().exists())
        running.assert_not_called()

    def test_restore_uses_comfy_registry_and_keeps_newer_files(self):
        for name in ('last-backup.json', 'cast-cards/c1.json', 'films/f1.json', 'cast-media/picture.png',
                     'brands/brand.json', 'loras/first.safetensors', 'loras-2/extra.safetensors'):
            self.put_backup(name, 'backup')
        out, inp = self.comfy / 'custom output', self.comfy / 'custom input'
        loras = [self.comfy / 'models' / 'loras', self.root / 'external LoRAs']
        (self.comfy / 'folder_paths.py').touch()
        brand = inp / 'eclipse-brands' / 'brand.json'
        brand.parent.mkdir(parents=True)
        brand.write_text('newer', encoding='utf-8')
        os.utime(self.backup / 'brands/brand.json', (100, 100))
        report = pc.Report(self.install, False)
        roots = subprocess.CompletedProcess([], 0,
            'ECLIPSE_ROOTS=' + json.dumps([str(out), str(inp), list(map(str, loras))]), '')
        stopped = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(pc.subprocess, 'run', side_effect=[stopped, roots]) as runner:
            pc.restore_backup(self.backup, dict(root=self.comfy, python=sys.executable), self.machine, report)
        self.assertIn('extra_model_paths.yaml', runner.call_args.args[0][-2])
        self.assertEqual(runner.call_args.kwargs['cwd'], self.comfy)
        self.assertEqual(brand.read_text(), 'newer')
        for file in (out / 'FreeVideo/.agent/jobs/cast/c1.json', out / 'FreeVideo/.agent/jobs/productions/f1.json',
                     inp / 'freevideo/agent/picture.png', loras[0] / 'first.safetensors', loras[1] / 'extra.safetensors'):
            self.assertEqual(file.read_text(), 'backup')
        self.assertIn('Copied 5 files (30 bytes), kept 1 existing files', '\n'.join(report.lines))
        self.assertEqual(keeping.settings()['backup_folder'], str(self.backup))

    def test_running_comfy_blocks_restore(self):
        self.put_backup('last-backup.json', '{}')
        report = pc.Report(self.install, False)
        with patch.object(pc.subprocess, 'run', return_value=subprocess.CompletedProcess([], 3, '', '')), \
                patch.object(keeping, 'restore') as restore:
            pc.restore_backup(self.backup, dict(root=self.comfy), self.machine, report)
        restore.assert_not_called()
        self.assertFalse(keeping.settings_file().exists())
        self.assertIn('still running', '\n'.join(report.lines))

    def test_catalog_reports_matches_and_wrong_size_or_missing_files(self):
        gpu = pc.Hardware('RTX', (8, 9), 12 * pc.GiB, 12 * pc.GiB, 32 * pc.GiB, 32 * pc.GiB)
        rows = list(pc.model_files(self.install, self.machine, gpu))
        _, present, expected = next(row for row in rows if row[0] == 'Video model' and row[2] < 100_000)
        present.parent.mkdir(parents=True)
        present.write_bytes(b'x' * expected)
        _, missing, _ = next(row for row in rows if row[0] == 'H3 Image')
        missing.parent.mkdir(parents=True, exist_ok=True)
        missing.write_bytes(b'wrong size')
        report = pc.Report(self.install, False)
        pc.models_check(self.install, self.machine, gpu, report)
        log = '\n'.join(report.lines)
        self.assertIn(f'Present ({expected:,} bytes): {present}', log)
        self.assertRegex(log, r'Missing or wrong size .*' + re.escape(str(missing)))
        self.assertIn('Prompt reader', log)
        self.assertIn('Music', log)

    def test_face_setup_is_only_called_when_not_ready_and_never_uses_buffalo(self):
        report = pc.Report(self.install, False)
        with patch.dict(os.environ, dict(FREEVIDEO_FACE_MODEL='buffalo_l')), \
                patch.object(checkers, 'status', return_value={'faces': {'ok': True}}), \
                patch.object(checkers, 'start_setup') as setup:
            pc.face_check(report, True)
            setup.assert_not_called()
        def request(name, **kwargs):
            self.assertEqual(name, 'faces')
            self.assertEqual(face_model(), 'auraface')
            self.assertTrue(kwargs['wait'])
        with patch.dict(os.environ, dict(FREEVIDEO_FACE_MODEL='buffalo_l')), \
                patch.object(checkers, 'status', side_effect=[{'faces': {'ok': False}}, {'faces': {'ok': True}}]), \
                patch.object(checkers, 'start_setup', side_effect=request) as setup:
            pc.face_check(report, True)
            setup.assert_called_once()
            self.assertEqual(face_model(), 'buffalo_l')
        self.assertIn('AuraFace is ready', '\n'.join(report.lines))


    def test_yes_without_license_acceptance_does_not_start_fresh_setup(self):
        (self.install / 'machine.json').unlink()
        with patch.object(pc.platform, 'system', return_value='Windows'), \
                patch.object(pc, 'pc_check', return_value=pc.Hardware('', (0, 0), 0, 0, 0, 0)), \
                patch.object(pc, 'models_check'), patch.object(pc, 'face_check'), \
                patch.object(pc, 'run_setup') as setup, patch('builtins.input') as prompt:
            result, output = self.call('--yes')
        self.assertEqual(result, 1)
        self.assertIn('Run setup.cmd and approve its plan', output)
        self.assertTrue((self.install / 'logs/second-pc.log').is_file())
        setup.assert_not_called()
        prompt.assert_not_called()

    def test_reviewed_setup_delegates_to_the_existing_installer_then_continues(self):
        receipt = self.install / 'machine.json'
        receipt.unlink()

        def setup(root, report, accept_license):
            self.assertEqual(root, self.install)
            self.assertFalse(accept_license)
            receipt.write_text(json.dumps(self.machine), encoding='utf-8')
            return 0

        with patch.object(pc.platform, 'system', return_value='Windows'), \
                patch.object(pc, 'pc_check', return_value=pc.Hardware('', (0, 0), 0, 0, 0, 0)), \
                patch.object(pc, 'models_check'), patch.object(pc, 'face_check'), \
                patch.object(pc, 'prepare_frontend', side_effect=lambda _root, _machine, descriptor, _report: descriptor), \
                patch.object(pc, 'doctor_check') as doctor, patch.object(pc.sys.stdin, 'isatty', return_value=True), \
                patch.object(pc, 'run_setup', side_effect=setup) as installer:
            _, output = self.call('--backup', str(self.backup))
        self.assertIn('Opening existing Eclipse setup', output)
        self.assertIn('Eclipse engine installed', output)
        self.assertIn('No last-backup.json', output)
        installer.assert_called_once()
        self.assertEqual(doctor.call_args.args[1], self.machine)


class UpscalerCheck(unittest.TestCase):
    def run_check(self, comfy):
        said = []
        report = type('R', (), {'say': lambda self, *row: said.append(row)})()
        pc.upscaler_check(dict(root=comfy), report)
        return said[0]

    def test_missing_kandinsky_is_a_warning_with_what_to_copy(self):
        with tempfile.TemporaryDirectory() as comfy:
            level, step, message, action = self.run_check(Path(comfy))
            self.assertEqual((level, step), ('WARNING', '4K upscaler'))
            self.assertIn('ComfyUI-KandinskySR', message)
            self.assertIn('kandinsky6_vsr', message)
            self.assertIn('first PC', action)

    def test_nodes_and_files_found_is_ok(self):
        from freevideo_engine.kandinsky_upscale import FILES
        with tempfile.TemporaryDirectory() as comfy:
            comfy = Path(comfy)
            (comfy / 'custom_nodes' / 'ComfyUI-KandinskySR').mkdir(parents=True)
            for folder, prefix in FILES.values():
                place = comfy / 'models' / folder / 'kandinsky-sr'
                place.mkdir(parents=True, exist_ok=True)
                (place / (prefix + '_bf16.safetensors')).write_bytes(b'x')
            self.assertEqual(self.run_check(comfy)[0], 'OK')
