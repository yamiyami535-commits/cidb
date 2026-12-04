"""Runtime wiring tests with a fake SDK; real-model measurements are separate."""
import importlib.util
from pathlib import Path
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from app.config import settings, Settings


class OCRRuntimeTests(unittest.TestCase):
    def load_service(self, sdk):
        spec = importlib.util.spec_from_file_location('app._runtime_under_test',
            Path(__file__).parents[1]/'app'/'ocr_service.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'paddleocr': sdk}):
            spec.loader.exec_module(module)
        return module

    def test_single_engine_and_single_prediction_per_page_preserve_models(self):
        sdk = ModuleType('paddleocr')
        sdk.PaddleOCR = Mock()
        sdk.PaddleOCR.return_value.predict.return_value = [{'rec_texts':['RAW'], 'rec_scores':[.99]}]
        with patch.object(settings, 'ocr_enable_mkldnn', True), patch.object(settings, 'ocr_cpu_threads', 6):
            module = self.load_service(sdk)
        service = module.ocr_service
        self.assertEqual(service.recognize('front')[0].text, 'RAW')
        self.assertEqual(service.recognize('back')[0].text, 'RAW')
        sdk.PaddleOCR.assert_called_once_with(lang='en', use_doc_orientation_classify=True,
            use_doc_unwarping=True, use_textline_orientation=True, enable_mkldnn=True, cpu_threads=6)
        self.assertEqual(service.engine.predict.call_count, 2)

    def test_runtime_errors_propagate_without_retry_or_invented_results(self):
        sdk = ModuleType('paddleocr')
        sdk.PaddleOCR = Mock()
        sdk.PaddleOCR.return_value.predict.side_effect = RuntimeError('inference failed')
        service = self.load_service(sdk).ocr_service
        with self.assertRaises(RuntimeError):
            service.recognize('front')
        service.engine.predict.assert_called_once()

    def test_invalid_thread_configuration_is_rejected(self):
        for value in (0, 65):
            with self.assertRaises(ValueError):
                Settings(_env_file=None, ocr_cpu_threads=value)

    def test_document_layout_reuses_single_prediction_and_keeps_raw_text(self):
        from test_single_page_mykad import fixture
        from app.mykad_page import extract_page
        sdk = ModuleType('paddleocr')
        sdk.PaddleOCR = Mock()
        payload = fixture(reverse=True)
        sdk.PaddleOCR.return_value.predict.return_value = [payload]
        service = self.load_service(sdk).ocr_service
        lines = service.recognize('combined page', document_layout=True)
        self.assertEqual(extract_page(lines)[0], 'AZWANITA BINTI BAHARUDIN')
        self.assertEqual([line.text for line in lines], payload['rec_texts'])
        service.engine.predict.assert_called_once_with('combined page')


if __name__ == '__main__':
    unittest.main()
