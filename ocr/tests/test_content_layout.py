from time import monotonic
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from app.cross_out_detection import OpenCVCrossOutDetector
from app.ocr_layout import OCRLine, spaced_name, read_lines
from app.identity_extraction import extract_name_value, extract_nric_value, extract_passport_value
from app.diagnostics import Diagnostics, current, measure
from content_fixtures import document


class DocumentContentTests(unittest.TestCase):
    def detect(self, image):
        return OpenCVCrossOutDetector().detect(image, monotonic()+10)

    def test_marks_must_cross_document_content(self):
        result = self.detect(document())
        self.assertEqual(result.state.value, 'present')
        for item in result.detections:
            if item['state'] == 'present':
                self.assertTrue(item['metrics']['document_content']['confirmed'])

    def test_margin_lines_and_lines_on_blank_card_do_not_qualify(self):
        margin = document(False)
        cv2.line(margin, (10, 180), (180, 10), (0, 0, 0), 3)
        cv2.line(margin, (15, 190), (190, 15), (0, 0, 0), 3)
        for image in (margin, document(content=False), np.full((600,800,3),255,np.uint8)):
            self.assertNotEqual(self.detect(image).state.value, 'present')

    def test_plain_diagonals_without_document_boundary_are_uncertain(self):
        image = np.full((600,800,3),255,np.uint8)
        cv2.line(image, (20,400), (400,20), (0,0,0),3)
        result = self.detect(image)
        self.assertEqual(result.state.value, 'uncertain')
        self.assertFalse(any(item['display'] for item in result.detections))

    def test_thick_stroke_cannot_supply_its_own_content_evidence(self):
        image = document(False, False)
        cv2.line(image, (60,350), (350,60), (0,0,0), 10)
        result = self.detect(image)
        self.assertNotEqual(result.state.value, 'present')
        self.assertFalse(any(item['metrics']['document_content']['confirmed'] for item in result.detections))


def name_crop(spaces=True):
    # Draw letters separately: exactly known glyph boundaries, not name guessing.
    text = 'SOHYOKETENG'
    image = np.full((40, 340, 3), 255, np.uint8)
    x = 4
    for index, letter in enumerate(text):
        cv2.putText(image, letter, (x,30), cv2.FONT_HERSHEY_SIMPLEX, .8, (0,0,0), 1, cv2.LINE_8)
        x += cv2.getTextSize(letter, cv2.FONT_HERSHEY_SIMPLEX, .8, 1)[0][0]+1
        if spaces and index in (2,6):
            x += 14
    return image[:,:x+2]


class NameLayoutTests(unittest.TestCase):
    def test_visible_gaps_restore_spaces_without_dictionary(self):
        self.assertEqual(spaced_name('SOHYOKETENG', name_crop()), 'SOH YOKE TENG')
        self.assertIsNone(spaced_name('SOHYOKETENG', name_crop(False)))

    def test_layout_metadata_only_changes_name_and_raw_numbers_are_preserved(self):
        image = name_crop()
        h,w = image.shape[:2]
        payload = {'rec_texts':['SOHYOKETENG'], 'rec_scores':[.99],
                   'rec_polys':[[[0,0],[w-1,0],[w-1,h-1],[0,h-1]]],
                   'textline_orientation_angles':[0],
                   'doc_preprocessor_res':{'output_img':image}}
        result = read_lines(payload)
        self.assertEqual(result[0].text, 'SOHYOKETENG')
        self.assertEqual(result[0].name_text, 'SOH YOKE TENG')
        lines = [OCRLine('900101-10-1234', .99)] + result
        self.assertEqual(extract_name_value(lines), 'SOH YOKE TENG')
        self.assertEqual(extract_nric_value(lines), '900101-10-1234')
        self.assertEqual(extract_passport_value([OCRLine('PASSPORT NO: A12345678', .99)]), 'A12345678')
        payload['doc_preprocessor_res'] = {}
        self.assertIsNone(read_lines(payload)[0].name_text)

    def test_bad_geometry_or_glyph_alignment_does_not_invent_a_name(self):
        self.assertIsNone(spaced_name('DIFFERENT', name_crop()))
        raw = [OCRLine('900101-10-1234', .99), OCRLine('SOHYOKETENG', .99)]
        self.assertEqual(extract_name_value(raw), 'SOHYOKETENG')
        raw[1].name_text = 'SOME OTHER NAME'
        self.assertEqual(extract_name_value(raw), 'SOHYOKETENG')

    def test_missing_polygons_or_low_confidence_preserves_raw_recognition(self):
        self.assertEqual(read_lines({'rec_texts':None}), [])
        line = read_lines({'rec_texts':['SOHYOKETENG'], 'rec_scores':[.8], 'rec_polys':None})[0]
        self.assertEqual(line.text, 'SOHYOKETENG')
        self.assertIsNone(line.name_text)

    def test_orientation_uses_matching_detection_polygon_not_filtered_line_index(self):
        image = cv2.rotate(name_crop(), cv2.ROTATE_180)
        h,w = image.shape[:2]
        polygon = [[0,0],[w-1,0],[w-1,h-1],[0,h-1]]
        payload = {'rec_texts':['SOHYOKETENG'], 'rec_scores':[.99], 'rec_polys':[polygon],
                   'dt_polys':[[[0,0],[1,0],[1,1],[0,1]], polygon],
                   'textline_orientation_angles':[0,1], 'doc_preprocessor_res':{'output_img':image}}
        self.assertEqual(read_lines(payload)[0].name_text, 'SOH YOKE TENG')
        payload['textline_orientation_angles'] = None
        self.assertIsNone(read_lines(payload)[0].name_text)


class TimingTests(unittest.TestCase):
    def test_detection_and_preview_timers_are_request_scoped_and_preview_is_cached(self):
        observer = Diagnostics()
        token = current.set(observer)
        try:
            image = document()
            with patch('app.diagnostics.encode_image_as_data_url', return_value='preview') as encode:
                observer.image(image)
                observer.image(image)
                encode.assert_called_once()
            OpenCVCrossOutDetector().detect(image, monotonic()+10)
            self.assertIn('cross_out_candidates', observer.timings)
            self.assertIn('document_content', observer.timings)
            self.assertIn('evidence_previews', observer.timings)
        finally:
            current.reset(token)
        self.assertIsNone(current.get())
