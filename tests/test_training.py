"""Synthetic regression fixtures only; these tests do not measure production quality."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import lightgbm as lgb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from smart_trainer import train


def synthetic_schema(entries):
    return 'var defaultFeatureOrder = map[int]string{\n' + entries + '\n}\n'


class TrainingTests(unittest.TestCase):
    def setUp(self):
        scratch = os.environ.get('TMPDIR')
        if os.name == 'nt' and (not scratch or not Path(scratch).is_absolute()):
            scratch = str(Path(os.environ['LOCALAPPDATA']) / 'hermes/cache/scratch')
            Path(scratch).mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def parse(self, content):
        path = self.root / 'transform.go'
        path.write_text(content, encoding='utf-8')
        return train.GoTransformParser(str(path)).get_feature_order()

    def test_schema_ignores_other_maps_comments_and_preserves_index_order(self):
        source = ('var unrelated = map[int]string{0: "wrong", 98: "extra"}\n'
                  '// defaultFeatureOrder = map[int]string{0: "comment"}\n'
                  + synthetic_schema('1: `second`, /* 9: "comment", */\n0: "first",'))
        self.assertEqual(self.parse(source), ['first', 'second'])

    def test_schema_rejects_wrong_map_gaps_duplicates_and_malformed_entries(self):
        invalid = [
            'var other = map[int]string{0: "wrong"}',
            synthetic_schema(''),
            synthetic_schema('1: "first",'),
            synthetic_schema('0: "first", 2: "third",'),
            synthetic_schema('0: "first", 0: "second",'),
            synthetic_schema('0: "same", 1: "same",'),
            synthetic_schema('0: "first", invalid,'),
            synthetic_schema('-1: "first",'),
        ]
        for source in invalid:
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.parse(source)

    def test_invalid_local_schema_never_falls_back_to_remote(self):
        path = self.root / 'transform.go'
        path.write_text('not a feature map', encoding='utf-8')
        with patch.object(train, 'GO_LOCAL_PATH', path), patch.object(train.requests, 'get') as get:
            with self.assertRaises(ValueError):
                train.get_feature_order()
            get.assert_not_called()
            self.assertEqual(path.read_text(encoding='utf-8'), 'not a feature map')

    def test_download_is_parsed_before_cache_write(self):
        path = self.root / 'transform.go'
        response = Mock(text='not a feature map')
        with patch.object(train, 'GO_LOCAL_PATH', path), patch.object(train.requests, 'get', return_value=response):
            with self.assertRaises(RuntimeError):
                train.get_feature_order()
            self.assertFalse(path.exists())
            response.text = synthetic_schema('0: "first",')
            self.assertEqual(train.get_feature_order(), ['first'])
            self.assertEqual(path.read_text(encoding='utf-8'), response.text)
            response.raise_for_status.assert_called()

    def test_missing_label_or_feature_is_explicitly_rejected(self):
        for frame, column in [(pd.DataFrame({'feature': [1, 2, 3]}), 'weight'),
                              (pd.DataFrame({'weight': [1, 2, 3]}), 'feature')]:
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, column):
                train.preprocess_data(frame, ['feature'])

    def test_cleaning_rejects_nonfinite_and_nonnumeric_without_reordering_or_mutation(self):
        frame = pd.DataFrame({
            'feature': ['3', 'bad', np.nan, np.inf, -np.inf, '2', '1', '8', '9', '7'],
            'weight': ['1', '2', '3', '4', '5', '6', '7', np.inf, 0, 'bad'],
        }, index=[9, 8, 7, 6, 5, 4, 3, 2, 1, 0])
        original = frame.copy(deep=True)
        X, y = train.preprocess_data(frame, ['feature'])
        self.assertEqual(X.index.tolist(), [9, 4, 3])
        self.assertEqual(X['feature'].tolist(), [3, 2, 1])
        self.assertEqual(y.tolist(), [1, 6, 7])
        self.assertTrue(np.isfinite(X).all().all())
        pd.testing.assert_frame_equal(frame, original)

    def test_too_few_valid_samples_is_explicitly_rejected(self):
        for size in range(3):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, '有效样本不足'):
                train.preprocess_data(pd.DataFrame({'feature': [1] * size, 'weight': [1] * size}), ['feature'])

    def test_nullable_numeric_missing_values_are_not_treated_as_finite(self):
        frame = pd.DataFrame({'feature': pd.Series([1, pd.NA, 2, 3], dtype='Float64'),
                              'weight': [1, 2, 3, 4]})
        X, y = train.preprocess_data(frame, ['feature'])
        self.assertEqual(X.index.tolist(), [0, 2, 3])
        self.assertEqual(y.tolist(), [1, 3, 4])

    def test_scaler_schema_integrity_rejects_missing_features(self):
        with self.assertRaisesRegex(ValueError, 'scaler'):
            train.verify_feature_integrity(['unrelated'])

    def test_real_lightgbm_training_atomic_save_reload_and_predictions(self):
        # All values/schema below are synthetic; short training is only for regression speed.
        features = train.STD_SCALER_FEATURES + train.ROBUST_SCALER_FEATURES + ['synthetic_raw']
        rng = np.random.default_rng(42)
        frame = pd.DataFrame(rng.uniform(0, 10, (400, len(features))), columns=features)
        frame['weight'] = frame['connect_time'] * 2 + frame['synthetic_raw'] + 1
        X, y = train.preprocess_data(frame, features)
        X_train, X_test, y_train, y_test = train.train_test_split(X, y, test_size=0.2, shuffle=False)
        std_cols, rob_cols = train.get_scaler_columns(X_train)
        std = train.StandardScaler().fit(X_train[std_cols])
        robust = train.RobustScaler().fit(X_train[rob_cols])
        scaled_train = train.apply_scaler_transform(X_train, std, robust, std_cols, rob_cols)
        scaled_test = train.apply_scaler_transform(X_test, std, robust, std_cols, rob_cols)
        with patch.dict(train.LGBM_PARAMS, {'n_estimators': 4, 'n_jobs': 1}):
            model = train.train_model(scaled_train, y_train, scaled_test, y_test)
        target = self.root / 'Model.bin'
        target.write_bytes(b'old model')
        train.save_model_and_config(model, std, robust, features, std_cols, rob_cols, target)
        self.assertNotIn(b'\r\n', target.read_bytes().split(b'[transforms]', 1)[1])
        content = target.read_text(encoding='utf-8')
        self.assertEqual(content.count('end of trees'), 1)
        self.assertEqual(content.count('[transforms]'), 1)
        self.assertIn('std_features=' + ','.join(map(str, range(len(std_cols)))), content)
        self.assertIn('robust_center=' + ','.join(map(str, robust.center_)), content)
        self.assertIn(f'untransformed_features={len(features) - 1}:synthetic_raw', content)
        loaded = lgb.Booster(model_file=str(target))
        self.assertEqual(loaded.feature_name(), features)
        self.assertGreater(loaded.num_trees(), 1)
        predictions, expected = loaded.predict(scaled_test), model.predict(scaled_test)
        assert isinstance(predictions, np.ndarray) and isinstance(expected, np.ndarray)
        np.testing.assert_allclose(predictions, expected, rtol=1e-12)
        self.assertTrue(np.isfinite(predictions).all())
        self.assertGreater(np.ptp(predictions), 0)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['Model.bin'])

    def test_failed_model_write_append_or_replace_preserves_old_file_and_cleans_temp(self):
        features = train.STD_SCALER_FEATURES + train.ROBUST_SCALER_FEATURES
        target = self.root / 'Model.bin'
        model = Mock(best_iteration=1)

        def save(path, **kwargs):
            with open(path, 'w', encoding='utf-8') as file:
                file.write('synthetic model\nend of trees\n')

        for failure in ['save', 'append', 'replace']:
            with self.subTest(failure=failure):
                target.write_bytes(b'old model')
                model.save_model.side_effect = OSError('synthetic write failure') if failure == 'save' else save
                with contextlib.ExitStack() as stack:
                    if failure == 'append':
                        stack.enter_context(patch.object(Path, 'open', side_effect=OSError('synthetic append failure')))
                    if failure == 'replace':
                        stack.enter_context(patch.object(train.os, 'replace', side_effect=OSError('synthetic replace failure')))
                    with self.assertRaises(OSError):
                        train.save_model_and_config(model, None, None, features, [], [], target)
                self.assertEqual(target.read_bytes(), b'old model')
                self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['Model.bin'])

    def test_telegram_http_api_and_decode_failures_are_nonfatal_and_hide_token(self):
        for failure in ['http', 'api', 'json', 'network', 'success']:
            with self.subTest(failure=failure):
                response = Mock()
                response.json.return_value = {'ok': failure != 'api'}
                if failure == 'http':
                    response.raise_for_status.side_effect = train.requests.HTTPError('https://api.telegram.org/botSECRET/sendMessage')
                if failure == 'json':
                    response.json.side_effect = ValueError('SECRET')
                output = io.StringIO()
                with patch.object(train, 'TG_BOT_TOKEN', 'SECRET'), patch.object(train, 'TG_CHAT_ID', 'chat'), \
                     patch.object(train.requests, 'post', return_value=response) as post, contextlib.redirect_stdout(output):
                    if failure == 'network':
                        post.side_effect = train.requests.ConnectionError('SECRET')
                    self.assertEqual(train.send_telegram_msg('<b>test</b>'), failure == 'success')
                self.assertNotIn('SECRET', output.getvalue())
                self.assertNotIn('https://', output.getvalue())

    def test_telegram_logs_escape_html_and_do_not_claim_failed_send_succeeded(self):
        logfile = self.root / 'training.log'
        logfile.write_text('<node>&bad</node>', encoding='utf-8')
        output = io.StringIO()
        with patch.object(train, 'TG_BOT_TOKEN', 'SECRET'), patch.object(train, 'TG_CHAT_ID', 'chat'), \
             patch.object(train, 'LOG_FILENAME', logfile), patch.object(train, 'send_telegram_msg', return_value=False) as send, \
             contextlib.redirect_stdout(output):
            train.send_telegram_logs('<b>header</b>')
        self.assertEqual(send.call_args_list[1].args[0], '<pre>&lt;node&gt;&amp;bad&lt;/node&gt;</pre>')
        self.assertIn('未全部成功', output.getvalue())
        self.assertNotIn('已确认', output.getvalue())


if __name__ == '__main__':
    unittest.main()
