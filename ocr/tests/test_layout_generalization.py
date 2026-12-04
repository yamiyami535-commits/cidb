"""Synthetic regressions for layout failures; actual PDF replays are separate."""
import unittest
from unittest.mock import Mock
from time import monotonic
import cv2
import numpy as np

from app.document_localization import paper_background, surface_polygon
from app.document_content import document_regions
from app.document_retry import retry_mykad_back
from app.cross_out_detection import OpenCVCrossOutDetector, joined_stroke, stroke_appearance
from app.ocr_layout import OCRLine, spaced_name, read_lines
from app.verifier import evaluate_mykad_back
from test_content_layout import name_crop


def edge_card():
    page=np.full((900,650,3),255,np.uint8)
    cv2.rectangle(page,(0,240),(649,660),(230,210,185),-1)
    cv2.putText(page,'IDENTITY DOCUMENT',(30,340),cv2.FONT_HERSHEY_SIMPLEX,1,(20,20,20),2)
    return page


class BoundaryTests(unittest.TestCase):
    def test_opposing_paper_patches_with_edge_touching_card(self):
        page=edge_card()
        for image in (page,np.rot90(page).copy()):
            _,_,known,details=paper_background(image)
            self.assertTrue(known)
            self.assertEqual(details['method'],'opposing_paper_patches')
            regions,_=document_regions(image,cv2.cvtColor(image,cv2.COLOR_BGR2GRAY),lambda:None)
            self.assertEqual(len(regions),1)
            self.assertEqual(regions[0][20,20],0)

    def test_one_white_edge_or_conflicting_patches_do_not_establish_paper(self):
        page=np.full((600,800,3),(80,120,150),np.uint8)
        page[:30]=255
        self.assertFalse(paper_background(page)[2])

    def test_concave_sparse_graphic_does_not_become_document_rectangle(self):
        mask=np.zeros((500,700),np.uint8)
        cv2.polylines(mask,[np.array([[80,80],[600,400],[600,80],[80,400]])],False,255,20)
        contour=max(cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0],key=cv2.contourArea)
        self.assertIsNone(surface_polygon(contour,mask))

    def test_edge_touching_card_crossout_requires_independent_content(self):
        for content in (False,True):
            page=edge_card()
            if not content:
                cv2.rectangle(page,(0,240),(649,660),(230,210,185),-1)
            cv2.line(page,(10,460),(280,190),(0,0,0),5)
            result=OpenCVCrossOutDetector().detect(page,monotonic()+10)
            if not content:
                self.assertNotEqual(result.state.value,'present')
            for item in result.detections:
                if item['state']=='present':
                    self.assertTrue(item['metrics']['document_content']['confirmed'])

    def test_fragment_union_still_needs_original_pixel_support(self):
        first=np.array([50,450,300,200]);second=np.array([312,188,450,50])
        union=joined_stroke(first,second,5)
        self.assertIsNotNone(union)
        blank=np.full((500,500),255,np.uint8)
        self.assertEqual(stroke_appearance(blank,union)[1],0)
        cv2.line(blank,(50,450),(450,50),0,3)
        self.assertGreater(stroke_appearance(blank,union)[1],.95)
        self.assertIsNone(joined_stroke(first,second+[40,40,40,40],5))


class RecognitionTests(unittest.TestCase):
    def test_missing_or_added_spaces_do_not_change_required_score(self):
        for text in ('KETUAPENGARAH','KETUA PENGARAH','KE TUA PENG ARAH'):
            result=evaluate_mykad_back([OCRLine(text,.99)])
            self.assertEqual(result.score,3)
            self.assertFalse(result.passed)
        result=evaluate_mykad_back([OCRLine('KETUAPENGARAH',.99),OCRLine('PENDAFTARANNEGARA',.99)])
        self.assertEqual(result.score,7)
        self.assertTrue(result.passed)
        for text in ('NOTKETUAPENGARAH','KETUAPENGARAHX','KETUA PENGARAX','FOR CIDB USE ONLY'):
            self.assertEqual(evaluate_mykad_back([OCRLine(text,.99)]).score,0)

    def test_partially_spaced_name_preserves_letters_and_existing_boundaries(self):
        self.assertEqual(spaced_name('SOH YOKETENG',name_crop()),'SOH YOKE TENG')
        self.assertIsNone(spaced_name('SO HYOKETENG',name_crop()))
        self.assertIsNone(spaced_name('900101-10-1234',name_crop()))
        crop=name_crop();h,w=crop.shape[:2]
        lines=read_lines({'rec_texts':['SOH YOKETENG'],'rec_scores':[.99],
            'rec_polys':[[[0,0],[w-1,0],[w-1,h-1],[0,h-1]]],
            'textline_orientation_angles':[0],'doc_preprocessor_res':{'output_img':crop}})
        self.assertEqual(lines[0].text,'SOH YOKETENG')
        self.assertEqual(lines[0].name_text,'SOH YOKE TENG')

    def test_crop_retry_is_bounded_and_does_not_replace_original_ocr(self):
        page=edge_card(); lines=[OCRLine('KETUAPENGARAH',.99)]
        original=evaluate_mykad_back(lines)
        recognize=Mock(return_value=[OCRLine('PENDAFTARANNEGARA',.99)])
        result=retry_mykad_back(page,lines,original,recognize)
        self.assertTrue(result.passed)
        recognize.assert_called_once()
        self.assertLess(recognize.call_args.args[0].size,page.size)
        self.assertEqual([l.text for l in lines],['KETUAPENGARAH'])
        self.assertFalse(original.passed)

    def test_retry_failure_or_insufficient_evidence_never_changes_failure(self):
        lines=[OCRLine('KETUAPENGARAH',.99)];original=evaluate_mykad_back(lines)
        for recognize in (Mock(side_effect=RuntimeError),Mock(return_value=[]),Mock(return_value=lines),
                          Mock(return_value=[OCRLine('PENDAFTARANNEGARA',.1)])):
            result=retry_mykad_back(edge_card(),lines,original,recognize)
            self.assertIs(result,original)
            recognize.assert_called_once()
        for lines in ([],[OCRLine('PENDAFTARANNEGARA',.99)]):
            recognize=Mock()
            original=evaluate_mykad_back(lines)
            self.assertIs(retry_mykad_back(edge_card(),lines,original,recognize),original)
            recognize.assert_not_called()


if __name__=='__main__':
    unittest.main()
