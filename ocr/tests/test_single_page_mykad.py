"""Synthetic layout regressions; real-PDF replay is reported separately."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from fastapi.testclient import TestClient

from endpoint_support import main
from app.document_references import DocumentReferences, ReferenceSpec
from app.mykad_page import PageLines, extract_page, group_page
from app.ocr_layout import OCRLine, read_lines
from app.visual_types import Evidence, VisualResult
from test_pdf_endpoint import QUALITY, PNG, IMAGE, FRONT, BACK


def fixture(reverse=False, horizontal=False, swap=False):
    image = np.full((1000, 800, 3) if not horizontal else (800, 1400, 3), 255, np.uint8)
    positions = [(70, 80), (70, 530)] if not horizontal else [(50, 200), (750, 200)]
    if swap:
        positions.reverse()
    texts, polygons = [], []
    for (x, y), content in zip(positions, (
            ['KAD PENGENALAN', 'MELAYSIADD', '851125-14-5146', 'AZWANITA BINTI', 'BAHARUDIN', 'GDWKAMPUNGBAYANGAN', '80000 KENINGAU', 'SABAH'],
            ['KETUA PENGARAH', 'PENDAFTARAN NEGARA', 'Touch N Go'])):
        cv2.rectangle(image, (x, y), (x+600, y+360), (210, 190, 165), -1)
        for i, text in enumerate(content):
            px, py = x+35, y+30+i*36
            polygon = np.float32([[px,py],[px+260,py],[px+260,py+20],[px,py+20]])
            texts.append(text)
            polygons.append(polygon)
    # External handwritten name/form text must never enter card extraction.
    texts.append('NAME: WRONG OUTSIDE PERSON')
    polygons.append(np.float32([[70,10],[500,10],[500,35],[70,35]]))
    if reverse:
        image = cv2.rotate(image, cv2.ROTATE_180)
        h, w = image.shape[:2]
        polygons = [(np.float32([w-1,h-1])-p)[[2,3,0,1]] for p in polygons]
    # Simulate reversed Paddle enumeration independent of physical arrangement.
    texts.reverse()
    polygons.reverse()
    return {'rec_texts':texts, 'rec_scores':[.99]*len(texts), 'rec_polys':polygons,
            'textline_orientation_angles':[1 if reverse else 0]*len(texts),
            'doc_preprocessor_res':{'output_img':image}}


class SinglePageLayoutTests(TestCase):
    def test_combined_cards_use_geometry_and_orientation_not_enumeration(self):
        for reverse, horizontal, swap in [(False,False,False),(True,False,False),(False,True,False),(True,True,True),(False,False,True)]:
            with self.subTest(reverse=reverse, horizontal=horizontal, swap=swap):
                payload = fixture(reverse, horizontal, swap)
                raw = read_lines(payload)
                grouped = group_page(payload, raw)
                name, number, docs, passed, reason = extract_page(grouped)
                self.assertTrue(passed, reason)
                self.assertEqual(name, 'AZWANITA BINTI BAHARUDIN')
                self.assertEqual(number, '851125-14-5146')
                self.assertEqual(set(docs), {'mykad_front', 'mykad_back'})
                self.assertEqual([line.text for line in grouped], payload['rec_texts'])
                self.assertNotIn('WRONG', name)

    def test_missing_geometry_orientation_or_conflicting_fronts_fail_closed(self):
        payload = fixture()
        for key in ('doc_preprocessor_res', 'textline_orientation_angles', 'rec_polys'):
            broken = {k:v for k,v in payload.items() if k != key}
            self.assertFalse(extract_page(group_page(broken, read_lines(broken)))[3])
        conflicting = PageLines(FRONT, [FRONT, FRONT])
        self.assertFalse(extract_page(conflicting)[3])
        # Front-only support remains; a second unknown region cannot be ignored.
        self.assertTrue(extract_page(PageLines(FRONT, [FRONT]))[3])
        self.assertFalse(extract_page(PageLines(FRONT, [FRONT, [OCRLine('UNKNOWN', .99)]]))[3])

    def test_back_with_number_and_country_is_not_mistaken_for_a_second_front(self):
        back = BACK+[OCRLine('900101-10-1234', .99)]
        self.assertTrue(extract_page(PageLines(FRONT+back, [back, FRONT]))[3])

    def test_filtered_detection_rows_keep_their_correct_orientation(self):
        payload = fixture(True)
        payload['dt_polys'] = [np.zeros((4,2))]+payload['rec_polys']
        payload['textline_orientation_angles'] = [0]+payload['textline_orientation_angles']
        result = extract_page(group_page(payload, read_lines(payload)))
        self.assertTrue(result[3], result[4])
        self.assertEqual(result[0], 'AZWANITA BINTI BAHARUDIN')

    def test_layout_deadline_failure_does_not_fall_back_to_whole_page_name(self):
        payload = fixture()
        with patch('app.mykad_page.document_regions', side_effect=TimeoutError):
            result = extract_page(group_page(payload, read_lines(payload)))
        self.assertFalse(result[3])
        self.assertIsNone(result[0])


class SinglePageEndpointTests(TestCase):
    def request(self, lines, visual):
        with (patch.object(main.settings, 'api_key', ''),
              patch.object(main, 'render_pdf_pages', return_value=[PNG]),
              patch.object(main, 'check_image_quality', return_value=QUALITY),
              patch.object(main, 'run_ocr', return_value=lines) as recognize,
              patch.object(main.visual_service, 'inspect', return_value=visual) as inspect):
            response = TestClient(main.app).post('/api/verify-mykad-pdf',
                files={'document_pdf':('combined.pdf', b'%PDF-test','application/pdf')},
                headers={'X-OCR-Diagnostics':'1'})
        return response.json(), recognize, inspect

    def test_one_ocr_call_whole_page_visuals_and_approval(self):
        lines = PageLines(FRONT+BACK, [BACK, FRONT], 'Two card regions supported.')
        body, recognize, inspect = self.request(lines, VisualResult(Evidence.PRESENT,Evidence.PRESENT,1,True))
        self.assertEqual(body['document_type'], 'mykad')
        self.assertEqual(body['extracted_name'], 'SAMPLE CUSTOMER')
        self.assertEqual(set(body['documents']), {'mykad_front','mykad_back'})
        self.assertEqual(body['status'], 'VERIFIED')
        self.assertTrue(body['verified'])
        recognize.assert_called_once()
        self.assertEqual(recognize.call_args.kwargs, {'document_layout':True})
        inspect.assert_called_once()
        self.assertEqual(len(inspect.call_args.args[0]), 1)
        np.testing.assert_array_equal(inspect.call_args.args[0][0], IMAGE)

    def test_missing_signature_and_unresolved_layout_cannot_approve(self):
        lines = PageLines(FRONT+BACK, [FRONT,BACK])
        body, _, _ = self.request(lines, VisualResult(Evidence.PRESENT,Evidence.ABSENT,1,False))
        self.assertFalse(body['verified'])
        self.assertEqual(body['status'], 'INVALID_DOCUMENT')
        body, _, inspect = self.request(PageLines(FRONT), VisualResult(Evidence.PRESENT,Evidence.PRESENT,1))
        self.assertEqual(body['status'], 'MANUAL_REVIEW')
        self.assertNotIn('extracted_name', body)
        inspect.assert_not_called()


class OptionalEmbeddedReferenceTests(TestCase):
    def test_back_reference_without_embedded_patch_is_valid(self):
        from test_visual_validation import write_reference
        with TemporaryDirectory() as folder:
            spec, _ = write_reference(Path(folder))
            data = spec.model_dump()
            data.pop('embedded_signatures')
            parsed = ReferenceSpec(**data)
            self.assertEqual(parsed.embedded_signatures, [])
            self.assertEqual(len(DocumentReferences(Path(folder), [parsed]).entries), 1)
            # Optional annotations do not weaken checksums or box validation.
            with self.assertRaises(ValueError):
                DocumentReferences(Path(folder), [parsed.model_copy(update={'sha256':'0'*64})])
            with self.assertRaises(ValueError):
                DocumentReferences(Path(folder), [parsed.model_copy(update={'embedded_signatures':[(.8,.2,.1,.5)]})])
