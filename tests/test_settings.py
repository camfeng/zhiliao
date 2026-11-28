import json
import tempfile
import unittest
from pathlib import Path

from settings import load_config
from library import Library
from capture import CaptureEngine, CaptureBlocked


class PublicSettingsTests(unittest.TestCase):
    def test_paths_are_root_relative_and_blank_paths_are_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'sources.json').write_text(json.dumps({'ai_archive': 'examples/demo.jsonl', 'ai_vault': 'vault', 'monitor_root': 'monitor'}), encoding='utf-8')
            (root / 'sources.local.json').write_text(json.dumps({'ai_vault': ''}), encoding='utf-8')
            config = load_config(root)
            self.assertEqual(config['ai_archive'], str(root / 'examples/demo.jsonl'))
            self.assertEqual(config['ai_vault'], str(root / '.disabled/ai_vault'))
            self.assertEqual(config['monitor_skill'], '')

    def test_unconfigured_capture_stops_before_any_browser_or_model_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            library = Library(root, {'ai_archive': str(root/'absent'), 'ai_vault': str(root/'vault'), 'monitor_root': str(root/'monitor')})
            try:
                engine = CaptureEngine(library)
                self.assertFalse(engine.status('ai')['available'])
                with self.assertRaisesRegex(CaptureBlocked, '未配置'):
                    engine.run('ai', {'url': 'https://www.douyin.com/video/111'}, root/'capture')
                self.assertEqual(list((library.data/'inbox/ai').glob('*.json')), [])
            finally:
                library.db.close()
