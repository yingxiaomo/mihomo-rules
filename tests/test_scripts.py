"""隔离回归：真实 curl 请求本机 HTTP fixture；rclone 和 Nikki 使用替身，不碰生产。"""
import hashlib
import http.server
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which('bash')
# 仅验证更新脚本的结构检查，非可部署模型；真实 LightGBM 测试见 test_training.py。
MODEL = b"tree\nTree=0\n[transforms]\n[order]\n0=latency\n[/order]\ntransform=true\n[/transforms]\n"


class ScriptTests(unittest.TestCase):
    def setUp(self):
        scratch = os.environ.get('TMPDIR')
        if os.name == 'nt' and (not scratch or not Path(scratch).is_absolute()):
            scratch = str(Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch')
            Path(scratch).mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.bin = self.work / 'bin'
        self.bin.mkdir()
        self.model = self.work / 'Model.bin'
        self.model.write_bytes(b'old model')
        self.csv = self.work / 'smart_weight_data.csv'
        self.csv.write_bytes(b'latency,weight\n10,1\n20,2\n')
        self.config = self.work / 'rclone.conf'
        self.config.write_text('')
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                        MODEL_PATH=self.model.as_posix(), CSV_FILE=self.csv.as_posix(),
                        RESTART_BIN=(self.bin / 'nikki').as_posix(), RCONF=self.config.as_posix(),
                        TMPDIR=self.work.as_posix(), TEST_WORK=self.work.as_posix(),
                        TG_BOT_TOKEN='', TG_CHAT_ID='', PROXY='')
        self.script('nikki', '''echo restart >> "$TEST_WORK/restarts"
case "${RESTART_MODE:-}" in
  fail) exit 1 ;;
  once) [ "$(wc -l < "$TEST_WORK/restarts")" -gt 1 ] || exit 1 ;;
esac
''')
        self.script('rclone', '''echo "$1" >> "$TEST_WORK/rclone-calls"
case "$1" in
  mkdir) [ "${RCLONE_FAIL:-}" != mkdir ] ;;
  copy|copyto)
    [ "${RCLONE_FAIL:-}" != copy ] || exit 1
    cp "$2" "$TEST_WORK/uploaded.csv"
    ;;
  check)
    [ "${RCLONE_FAIL:-}" != check ] || exit 1
    cmp "$2/$(basename "$CSV_FILE")" "$TEST_WORK/uploaded.csv"
    ;;
  delete)
    printf '%s\n' "$@" > "$TEST_WORK/delete-args"
    [ "${RCLONE_FAIL:-}" != delete ]
    ;;
  *) exit 2 ;;
esac
''')
        self.payload = MODEL
        self.checksum = None
        self.status = 200
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(owner.status)
                self.end_headers()
                data = owner.payload
                if self.path.endswith('.sha256'):
                    data = owner.checksum or (hashlib.sha256(owner.payload).hexdigest() + '  Model.bin\n').encode()
                self.wfile.write(data)

            def log_message(self, format, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        real_curl = shutil.which('curl')
        if not real_curl or not BASH:
            self.skipTest('需要 bash 和 curl')
        self.env['REAL_CURL'] = Path(real_curl).as_posix()
        self.env['TEST_URL'] = f'http://127.0.0.1:{self.server.server_port}'
        # 保留真实 curl 参数，仅把最后的 GitHub URL 改成本机 HTTP fixture。
        self.script('curl', '''args=("$@")
last="${args[${#args[@]}-1]}"
case "$last" in https://github.com/*) ;; *) exit 1 ;; esac
unset 'args[${#args[@]}-1]'
exec "$REAL_CURL" "${args[@]}" "$TEST_URL/${last##*/}"
''', shell='bash')

    def script(self, name, body, shell='sh'):
        path = self.bin / name
        path.write_text(f'#!/usr/bin/env {shell}\nset -eu\n' + body, encoding='utf-8', newline='\n')
        path.chmod(0o755)

    def run_script(self, name, *args, **env):
        assert BASH is not None
        return subprocess.run([BASH, (ROOT / 'smart_trainer' / name).as_posix(), *args],
                              env=self.env | env, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=30)

    def assert_failed_unchanged(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.model.read_bytes(), b'old model')
        self.assertFalse((self.work / 'Model.bin.lock').exists())
        self.assertFalse(list(self.work.glob('.model-update.*')))
        self.assertFalse((self.work / 'restarts').exists())

    def test_update_success_and_unchanged(self):
        result = self.run_script('update_model.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.model.read_bytes(), MODEL)
        self.assertEqual((self.work / 'restarts').read_text().count('restart'), 1)
        self.assertEqual(self.run_script('update_model.sh').returncode, 0)
        self.assertEqual((self.work / 'restarts').read_text().count('restart'), 1)
        self.assertFalse((self.work / 'Model.bin.lock').exists())

    def test_update_accepts_real_training_output(self):
        import lightgbm as lgb
        import numpy as np
        from smart_trainer import train

        features = train.STD_SCALER_FEATURES + train.ROBUST_SCALER_FEATURES
        data = np.random.default_rng(42).uniform(0, 10, (200, len(features)))
        model = lgb.train({'objective': 'regression', 'verbosity': -1, 'num_threads': 1},
                          lgb.Dataset(data, label=data[:, 0], feature_name=features), num_boost_round=3)
        target = self.work / 'trained.bin'
        train.save_model_and_config(model, None, None, features, [], [], target)
        self.payload = target.read_bytes()
        result = self.run_script('update_model.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.model.read_bytes(), self.payload)

    def test_update_crlf_preserves_verified_bytes(self):
        self.payload = MODEL.replace(b'\n', b'\r\n')
        self.script('grep', '''if [ -n "${TEST_RAW_GREP:-}" ]; then
    exec "$TEST_RAW_GREP" -U "$@"
fi
exit 2
''')
        raw_grep = shutil.which('grep')
        assert raw_grep is not None
        result = self.run_script('update_model.sh', TEST_RAW_GREP=Path(raw_grep).as_posix())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.model.read_bytes(), self.payload)

    def test_update_http_404_preserves_model(self):
        self.status = 404
        self.assert_failed_unchanged(self.run_script('update_model.sh'))

    def test_update_checksum_mismatch_preserves_model(self):
        self.checksum = b'0' * 64 + b'  Model.bin\n'
        self.assert_failed_unchanged(self.run_script('update_model.sh'))

    def test_update_checksum_cannot_reference_other_file(self):
        self.checksum = b'0' * 64 + b'  ../../some-file\n'
        self.assert_failed_unchanged(self.run_script('update_model.sh'))

    def test_update_html_with_matching_checksum_is_rejected(self):
        self.payload = b'<html>error</html>\n'
        self.assert_failed_unchanged(self.run_script('update_model.sh'))

    def test_update_missing_transforms_is_rejected(self):
        self.payload = b'tree\nTree=0\n'
        self.assert_failed_unchanged(self.run_script('update_model.sh'))

    def test_update_restart_failure_rolls_back(self):
        for mode in ('once', 'fail'):
            with self.subTest(mode=mode):
                result = self.run_script('update_model.sh', RESTART_MODE=mode)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.model.read_bytes(), b'old model')
                self.assertFalse((self.work / 'Model.bin.lock').exists())
                (self.work / 'restarts').unlink()

    def test_update_first_install_restart_failure_removes_new_model(self):
        self.model.unlink()
        result = self.run_script('update_model.sh', RESTART_MODE='once')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.model.exists())

    def test_update_existing_lock_is_not_removed(self):
        lock = self.work / 'Model.bin.lock'
        lock.mkdir()
        self.assertNotEqual(self.run_script('update_model.sh').returncode, 0)
        self.assertTrue(lock.exists())
        self.assertEqual(self.model.read_bytes(), b'old model')

    def test_upload_snapshot_and_scoped_retention(self):
        before = self.csv.read_bytes()
        result = self.run_script('upcsv.sh')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.csv.read_bytes(), before)
        self.assertEqual((self.work / 'uploaded.csv').read_bytes(), before)
        self.assertEqual((self.work / 'rclone-calls').read_text().splitlines(), ['copyto', 'check', 'delete'])
        args = (self.work / 'delete-args').read_text().splitlines()
        self.assertIn('smart_weight_data*.csv', args)
        self.assertIn('15d', args)
        self.assertFalse(list(self.work.glob('smart-upload.*')))

    def test_upload_quoted_header_and_cleanup_failure(self):
        self.csv.write_bytes(b'"latency","weight"\r\n10,1\r\n')
        result = self.run_script('upcsv.sh', RCLONE_FAIL='delete')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.work / 'uploaded.csv').read_bytes(), self.csv.read_bytes())
        self.assertIn('清理失败', result.stderr)

    def test_real_rclone_local_copy_and_readback(self):
        binary = os.environ.get('RCLONE_TEST_BIN') or shutil.which('rclone')
        if not binary:
            self.skipTest('真实 rclone 未安装；可设置 RCLONE_TEST_BIN 指定现有程序')
        remote = self.work / 'remote'
        remote.mkdir()
        keep = remote / 'keep.txt'
        keep.write_text('keep')
        os.utime(keep, (1, 1))
        self.script('rclone-real', '''unset MSYS_NO_PATHCONV MSYS2_ARG_CONV_EXCL
exec "$RCLONE_REAL" "$@"
''')
        env = {'RCLONE_BIN': (self.bin / 'rclone-real').as_posix(),
               'RCLONE_REAL': Path(binary).as_posix(), 'REMOTE_DIR': remote.as_posix()}
        for attempt in range(2):
            with self.subTest(attempt=attempt):
                result = self.run_script('upcsv.sh', **env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                target = remote / self.csv.name
                self.assertEqual(target.read_bytes(), self.csv.read_bytes())
                self.assertEqual(keep.read_text(), 'keep')
                target.write_bytes(b'x' * len(self.csv.read_bytes()))
        self.assertFalse(list(self.work.glob('smart-upload.*')))

    def test_upload_missing_input_never_calls_rclone(self):
        self.csv.unlink()
        self.assertNotEqual(self.run_script('upcsv.sh').returncode, 0)
        self.assertFalse((self.work / 'rclone-calls').exists())

    def test_upload_copy_or_check_failure_never_deletes(self):
        for failure in ('copy', 'check'):
            with self.subTest(failure=failure):
                before = self.csv.read_bytes()
                result = self.run_script('upcsv.sh', RCLONE_FAIL=failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.csv.read_bytes(), before)
                self.assertFalse((self.work / 'delete-args').exists())
                self.assertFalse(list(self.work.glob('smart-upload.*')))

    def test_upload_rejects_missing_weight_empty_and_partial_csv(self):
        for data in (b'latency,reward\n1,2\n', b'latency,weight\n', b'latency,weight\n1,2'):
            with self.subTest(data=data):
                self.csv.write_bytes(data)
                self.assertNotEqual(self.run_script('upcsv.sh').returncode, 0)
                self.assertEqual(self.csv.read_bytes(), data)
                self.assertFalse((self.work / 'rclone-calls').exists())

    def test_generic_upload_stops_on_failed_mkdir_or_copy(self):
        for failure in ('mkdir', 'copy'):
            with self.subTest(failure=failure):
                result = self.run_script('upload.sh', self.csv.as_posix(), RCLONE_FAIL=failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('上传完成', result.stdout)

    def test_generic_upload_rejects_missing_argument_and_path(self):
        self.assertNotEqual(self.run_script('upload.sh').returncode, 0)
        self.assertNotEqual(self.run_script('upload.sh', (self.work / 'missing').as_posix()).returncode, 0)


if __name__ == '__main__':
    unittest.main()
