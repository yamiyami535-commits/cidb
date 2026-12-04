"""Synthetic regressions; private MyKad pixels are exercised separately locally."""
from time import monotonic
import unittest

import cv2
import numpy as np

from app.cross_out_detection import OpenCVCrossOutDetector
from app.document_content import document_regions
from app.ocr_layout import spaced_name
from test_content_layout import name_crop


def pale_card(content=True, marks=True):
    image = np.full((401, 574, 3), 255, np.uint8)
    cv2.rectangle(image, (65, 80), (520, 365), (245, 225, 205), -1)
    image = cv2.GaussianBlur(image, (15, 15), 3)
    if content:
        cv2.putText(image, 'DOCUMENT CONTENT', (90, 145), cv2.FONT_HERSHEY_SIMPLEX, .6, (20, 20, 20), 2)
    if marks:
        cv2.line(image, (10, 230), (240, 0), (0, 0, 0), 2)
        cv2.line(image, (35, 255), (265, 25), (0, 0, 0), 2)
    return image


class SurfaceLayoutTests(unittest.TestCase):
    def detect(self, image):
        return OpenCVCrossOutDetector().detect(image, monotonic()+10)

    def test_pale_boundary_and_annotation_branches_with_independent_content(self):
        for image in (pale_card(), np.rot90(pale_card()).copy()):
            result = self.detect(image)
            self.assertEqual(result.state.value, 'present')
            self.assertTrue(any('paper-separated surface(s)' in r for r in result.reasons))
            for item in result.detections:
                if item['state'] == 'present':
                    self.assertTrue(item['metrics']['document_content']['confirmed'])

    def test_surface_alone_and_annotation_ink_do_not_supply_content(self):
        for image in (pale_card(False), pale_card(False, False), pale_card(True, False)):
            self.assertNotEqual(self.detect(image).state.value, 'present')

    def test_printed_frames_chevrons_and_parallel_hatching_not_accepted(self):
        image = pale_card(True, False)
        cv2.rectangle(image, (80, 90), (500, 350), (20, 20, 20), 2)
        cv2.polylines(image, [np.array([[200, 290], [300, 170], [400, 290]])], True, (0, 0, 0), 2)
        for x in range(90, 211, 30):
            cv2.line(image, (x, 330), (x+80, 240), (0, 0, 0), 2)
        result = self.detect(image)
        self.assertNotEqual(result.state.value, 'present')
        self.assertFalse(any(item['display'] for item in result.detections))

    def test_margin_marks_and_wording_only_do_not_qualify(self):
        image = pale_card(True, False)
        cv2.line(image, (5, 140), (100, 5), (0, 0, 0), 2)
        cv2.line(image, (20, 140), (115, 5), (0, 0, 0), 2)
        self.assertNotEqual(self.detect(image).state.value, 'present')
        image = pale_card(False, False)
        cv2.putText(image, 'FOR CIDB USE ONLY', (100, 180), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 0, 0), 2)
        self.assertNotEqual(self.detect(image).state.value, 'present')

    def test_unknown_surface_geometry_does_not_use_whole_page(self):
        image = np.full((401, 574, 3), 255, np.uint8)
        cv2.circle(image, (290, 200), 140, (245, 225, 205), -1)
        regions, _ = document_regions(image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), lambda: None)
        self.assertEqual(regions, [])

    def test_blurred_name_word_gaps_require_consistent_character_alignment(self):
        for sigma in (.8, 1., 1.3):
            crop = cv2.GaussianBlur(name_crop(), (5, 5), sigma)
            self.assertEqual(spaced_name('SOHYOKETENG', crop), 'SOH YOKE TENG')
            self.assertIsNone(spaced_name('DIFFERENT', crop))
        self.assertIsNone(spaced_name('SOHYOKETENG', name_crop(False)))
        self.assertIsNone(spaced_name('900101101234', name_crop()))
        self.assertIsNone(spaced_name('SOHYOKETENG', np.full((30, 200, 3), 255, np.uint8)))


if __name__ == '__main__':
    unittest.main()
