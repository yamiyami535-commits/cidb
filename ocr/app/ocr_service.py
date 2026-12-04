\
from typing import Any

import numpy as np
from paddleocr import PaddleOCR
from .ocr_layout import OCRLine, read_lines
from .diagnostics import measure
from .config import settings


class OCRService:
    def __init__(self) -> None:
        # PaddleOCR 3.x pipeline.
        # Models are downloaded automatically during the first run.
        self.engine = PaddleOCR(
            lang="en",
            use_doc_orientation_classify=True,
            use_doc_unwarping=True,
            use_textline_orientation=True,
            # Use the tested full-precision CPU kernels. Disabling oneDNN for
            # every model made detection/recognition dominate request latency.
            # No retries, model substitutions or skipped stages on errors.
            enable_mkldnn=settings.ocr_enable_mkldnn,
            cpu_threads=settings.ocr_cpu_threads,
        )

    @staticmethod
    def _as_dict(result: Any) -> dict:
        """
        Convert PaddleOCR result objects into a dictionary.
        This accommodates minor output differences across PaddleOCR 3.x releases.
        """
        if isinstance(result, dict):
            return result

        json_value = getattr(result, "json", None)
        if callable(json_value):
            json_value = json_value()

        if isinstance(json_value, dict):
            return json_value

        if isinstance(json_value, str):
            import json
            return json.loads(json_value)

        res_value = getattr(result, "res", None)
        if isinstance(res_value, dict):
            return res_value

        return {}

    def recognize(self, image: np.ndarray, *, document_layout=False) -> list[OCRLine]:
        with measure("paddleocr_inference"):
            results = list(self.engine.predict(image))
        lines: list[OCRLine] = []

        for result in results:
            with measure("ocr_layout"):
                data = self._as_dict(result)
                payload = data.get("res", data)
                recognized = read_lines(payload)
                if document_layout:
                    from .mykad_page import group_page
                    # One input image is one OCR frame. Never merge card groups
                    # from separate coordinate systems into a one-page result.
                    if len(results) != 1:
                        from .mykad_page import PageLines
                        return PageLines(reason='Multiple OCR frames cannot establish a single-page layout.')
                    return group_page(payload, recognized)
                lines.extend(recognized)

        return lines


ocr_service = OCRService()
