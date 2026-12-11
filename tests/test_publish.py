"""发布故障回归：以磁盘资产替身模拟 gh API，不发布到 GitHub。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

import test_scripts as scripts


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.fixture = scripts.ScriptTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.work = self.fixture.work
        self.cwd = self.work / 'checkout'
        self.cwd.mkdir()
        self.remote = self.work / 'assets'
        self.remote.mkdir()
        (self.remote / 'Model.bin').write_bytes(b'old model')
        (self.cwd / 'Model.bin').write_bytes(b'new model')
        self.digest = hashlib.sha256(b'new model').hexdigest()
        (self.cwd / 'Model.bin.sha256').write_text(self.digest + '  Model.bin\n', newline='\n')
        fake = self.work / 'gh_fixture.py'
        fake.write_text('''import json, os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
root = Path(os.environ['TEST_ASSETS'])
with (root / 'calls').open('a') as f:
    f.write(json.dumps(args) + '\\n')
mode = os.environ.get('PUBLISH_FAIL', '')
if args[:2] == ['release', 'view']:
    sys.exit(0 if (root / 'Model.bin').exists() else 1)
if args[:2] in (['release', 'upload'], ['release', 'create']):
    for raw in args[3:]:
        if raw.startswith('--'):
            break
        path = Path(raw)
        target = root / path.name
        # --clobber 的真实危险语义：先删除旧资产，然后上传可能失败。
        if target.exists():
            target.unlink()
        backup = path.name.startswith('Model.previous')
        restore = path.parent.name == 'old'
        if ((mode == 'backup' and backup)
            or (mode in ('upload', 'restore') and not backup and not restore and path.name == 'Model.bin')
            or (mode == 'restore' and restore)):
            sys.exit(1)
        shutil.copyfile(path, target)
    sys.exit(0)
if args[:2] == ['release', 'download']:
    directory = Path(args[args.index('--dir') + 1])
    directory.mkdir(parents=True, exist_ok=True)
    for i, value in enumerate(args):
        if value == '--pattern':
            name = args[i + 1]
            src = root / name
            if not src.exists():
                sys.exit(1)
            dst = directory / name
            shutil.copyfile(src, dst)
            if ((mode == 'backup-check' and directory.name == 'backup-check')
                or (mode == 'new-check' and directory.name == 'new-check')):
                dst.write_bytes(b'corrupt fixture')
    sys.exit(0)
if args[0] == 'api' or args[:2] == ['release', 'edit']:
    sys.exit(0)
sys.exit(2)
''', encoding='utf-8')
        self.fixture.script('gh', 'exec "$TEST_PYTHON" -B "$TEST_GH" "$@"\n')
        self.env = self.fixture.env | {'TEST_PYTHON': Path(sys.executable).as_posix(),
                                       'TEST_GH': fake.as_posix(), 'TEST_ASSETS': self.remote.as_posix(),
                                       'GITHUB_REPOSITORY': 'fixture/mihomo-rules', 'GITHUB_SHA': 'a' * 40,
                                       'GITHUB_RUN_ID': '123', 'RUNNER_TEMP': self.work.as_posix()}

    def run_publish(self, mode=''):
        assert scripts.BASH is not None
        result = subprocess.run([scripts.BASH, (scripts.ROOT / 'smart_trainer/publish_model.sh').as_posix()],
                                cwd=self.cwd, env=self.env | {'PUBLISH_FAIL': mode},
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        self.assertFalse(list(self.work.glob('model-publish.*')))
        return result

    def calls(self):
        return [json.loads(line) for line in (self.remote / 'calls').read_text().splitlines()]

    def test_publish_success_preserves_and_reads_back_previous_assets(self):
        result = self.run_publish()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'new model')
        self.assertEqual((self.remote / 'Model.previous.bin').read_bytes(), b'old model')
        self.assertEqual((self.remote / 'Model.bin.sha256').read_text().strip(), self.digest + '  Model.bin')
        actions = [call[1] for call in self.calls() if call[0] == 'release']
        self.assertEqual(actions, ['view', 'download', 'upload', 'download', 'upload', 'download', 'edit'])
        self.assertIn('读回验证完成', result.stdout)

    def test_first_release_is_created_and_read_back(self):
        (self.remote / 'Model.bin').unlink()
        result = self.run_publish()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'new model')
        self.assertFalse((self.remote / 'Model.previous.bin').exists())
        self.assertIn('create', [call[1] for call in self.calls()])

    def test_backup_upload_or_readback_failure_never_touches_current_asset(self):
        for mode in ('backup', 'backup-check'):
            with self.subTest(mode=mode):
                result = self.run_publish(mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'old model')

    def test_partial_upload_failure_restores_old_assets(self):
        result = self.run_publish('upload')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'old model')
        self.assertEqual((self.remote / 'Model.previous.bin').read_bytes(), b'old model')
        old = hashlib.sha256(b'old model').hexdigest() + '  Model.bin'
        self.assertEqual((self.remote / 'Model.bin.sha256').read_text().strip(), old)
        self.assertNotIn('发布并读回验证完成', result.stdout)

    def test_restore_failure_still_retains_remote_previous_backup(self):
        result = self.run_publish('restore')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.remote / 'Model.previous.bin').read_bytes(), b'old model')
        self.assertTrue((self.remote / 'Model.previous.bin.sha256').exists())
        self.assertIn('自动恢复失败', result.stderr)

    def test_new_asset_readback_failure_rolls_back(self):
        result = self.run_publish('new-check')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'old model')
        self.assertEqual((self.remote / 'Model.previous.bin').read_bytes(), b'old model')

    def test_invalid_local_checksum_never_calls_github(self):
        (self.cwd / 'Model.bin.sha256').write_text('0' * 64 + '  Model.bin\n', newline='\n')
        self.assertNotEqual(self.run_publish().returncode, 0)
        self.assertFalse((self.remote / 'calls').exists())
        self.assertEqual((self.remote / 'Model.bin').read_bytes(), b'old model')


if __name__ == '__main__':
    unittest.main()
