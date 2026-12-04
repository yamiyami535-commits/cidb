"""Synthetic-only signature/reference regressions; no customer assets retained."""
import hashlib
import json
from pathlib import Path
import tempfile
from time import monotonic
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from app.config import Settings
from app.signature_detection import OpenCVSignatureDetector, SignatureResult
from app.cross_out_detection import CrossOutResult
from app.signature_references import SignatureReferences, embedded_comparison
from app.visual_types import Evidence, VisualResult
from app.visual_validation import VisualValidationService
from app.document_validation import apply_document_validation
from app.models import VerificationResponse


def pen(image, offset=(80, 530), color=(20, 20, 20)):
    x,y = offset
    t = np.linspace(0, 5*np.pi, 220)
    points = np.column_stack((x+np.linspace(0,130,len(t))+14*np.sin(t), y+22*np.sin(t*2)))
    cv2.polylines(image,[points.astype(np.int32)],False,color,2,cv2.LINE_AA)


def reference_package(root):
    card = np.full((300,500,3),(230,210,185),np.uint8)
    rng = np.random.default_rng(29)
    for x,y in rng.integers([15,15],[485,285],size=(180,2)):
        cv2.circle(card,(int(x),int(y)),int(rng.integers(2,5)),(80,105,100),1)
    # A printed/embedded mark with a known local reference region.
    cv2.rectangle(card,(170,180),(350,250),(230,210,185),-1)
    pen(card,(190,215))
    data = cv2.imencode('.png',card)[1].tobytes()
    (root/'back.png').write_bytes(data)
    (root/'manifest.json').write_text(json.dumps({'format_version':1,'release_id':'synthetic-test-only',
        'references':[{'kind':'mykad_back','image':'back.png','sha256':hashlib.sha256(data).hexdigest(),
                       'embedded_signatures':[[.34,.6,.7,.84]]}]}))
    return card,SignatureReferences(root/'manifest.json')


def page_with(card, origin=(100,80), size=(700,800)):
    page=np.full((*size,3),255,np.uint8)
    x,y=origin
    page[y:y+card.shape[0],x:x+card.shape[1]]=card
    return page


class SignatureDetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.card,self.refs=reference_package(Path(self.temp.name))
        self.detector=OpenCVSignatureDetector(self.refs)

    def detect(self,page,crosses=()):
        return self.detector.detect(page,crosses,monotonic()+10)

    def test_embedded_signature_is_not_customer_signature(self):
        result=self.detect(page_with(self.card))
        self.assertEqual(result.reference_state,'matched')
        self.assertEqual(result.embedded_state,'present')
        self.assertEqual(result.state,Evidence.ABSENT)
        self.assertFalse(any(d['label']=='customer_signature' and d['state']=='present' for d in result.detections))

    def test_external_marks_at_different_positions_and_page_rotation(self):
        for origin,position in (((100,80),(100,530)),((100,270),(80,100)),((20,80),(570,300))):
            page=page_with(self.card,origin)
            pen(page,position)
            for image in (page,np.rot90(page).copy()):
                result=self.detect(image)
                self.assertEqual(result.state,Evidence.PRESENT,result.reasons)

    def test_geometry_guidance_does_not_require_clean_id_references(self):
        page=page_with(self.card)
        pen(page)
        missing=OpenCVSignatureDetector().detect(page,[],monotonic()+10)
        self.assertEqual(missing.state,Evidence.PRESENT)
        self.assertEqual(missing.reference_state,'not_configured')
        self.assertEqual(missing.embedded_state,'uncertain')
        self.assertEqual(missing.layout['state'],'supported')
        self.assertFalse(missing.layout['fixed_coordinates'])
        self.assertFalse(missing.layout['signature_shape_matching'])
        self.assertTrue(any(a['basis']=='candidate_context' for a in missing.areas))

    def test_unknown_second_object_blocks_affirmative_signature(self):
        page=page_with(self.card)
        pen(page)
        cv2.circle(page,(710,160),55,(210,180,160),-1)
        self.assertEqual(self.detect(page).state,Evidence.UNCERTAIN)

    def test_label_and_underline_alone_cannot_pass(self):
        page=page_with(self.card)
        cv2.putText(page,'TANDA TANGAN PEMOHON',(100,530),cv2.FONT_HERSHEY_SIMPLEX,.65,(0,0,0),1)
        cv2.line(page,(100,600),(380,600),(0,0,0),2)
        result=self.detect(page)
        self.assertNotEqual(result.state,Evidence.PRESENT)
        self.assertTrue(any(a['basis']=='label_and_rule' for a in result.areas))

    def test_geometry_only_embedded_signature_never_becomes_external(self):
        result=OpenCVSignatureDetector().detect(page_with(self.card),[],monotonic()+10)
        self.assertEqual(result.state,Evidence.ABSENT)
        self.assertEqual(result.embedded_state,'uncertain')

    def test_geometry_guidance_supports_varying_positions_rotation_and_card_count(self):
        for origin,position in (((100,80),(100,530)),((100,270),(80,100)),((20,80),(620,500))):
            page=page_with(self.card,origin)
            pen(page,position)
            for image in (page,np.rot90(page).copy()):
                result=OpenCVSignatureDetector().detect(image,[],monotonic()+10)
                self.assertEqual(result.state,Evidence.PRESENT,result.reasons)
        page=page_with(self.card,size=(1050,800))
        page[470:770,100:600]=self.card
        pen(page,(230,900))
        result=OpenCVSignatureDetector().detect(page,[],monotonic()+10)
        self.assertEqual(len(result.document_regions),2)
        self.assertEqual(result.state,Evidence.PRESENT,result.reasons)

    def test_printed_text_rules_and_hatched_graphics_are_not_signatures(self):
        for kind in ('text','rule','hatch','frame','star'):
            page=page_with(self.card)
            if kind=='text':
                cv2.putText(page,'SIGNATURE',(80,550),cv2.FONT_HERSHEY_COMPLEX,1.5,(0,0,0),2)
            elif kind=='rule':
                cv2.line(page,(80,530),(260,530),(0,0,0),2)
            elif kind=='star':
                angles=np.arange(10)*np.pi/5
                radius=np.where(np.arange(10)%2,22,55)
                points=np.column_stack((200+radius*np.cos(angles),540+radius*np.sin(angles))).astype(np.int32)
                cv2.polylines(page,[points],True,(0,0,0),2)
            else:
                cv2.rectangle(page,(80,480),(260,600),(0,0,0),2)
                if kind=='hatch':
                    for x in range(80,240,20):
                        cv2.line(page,(x,600),(x+20,480),(0,0,0),2)
            result=OpenCVSignatureDetector().detect(page,[],monotonic()+10)
            self.assertNotEqual(result.state,Evidence.PRESENT,kind)

    def test_pale_second_card_cannot_leak_its_embedded_signature(self):
        page=page_with(self.card,size=(1100,800))
        cv2.rectangle(page,(100,500),(600,800),(246,246,246),-1)
        cv2.rectangle(page,(100,500),(600,800),(100,100,100),2)
        cv2.putText(page,'IDENTITY DOCUMENT',(140,550),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,0,0),1)
        pen(page,(190,700))
        for image in (page,np.rot90(page).copy()):
            result=OpenCVSignatureDetector().detect(image,[],monotonic()+10)
            self.assertEqual(result.state,Evidence.UNCERTAIN)
            self.assertTrue(any(r['source']=='closed_outline' for r in result.document_regions))
            self.assertFalse(any(d['state']=='present' for d in result.detections))

    def test_signature_in_unidentified_form_box_requires_manual_resolution(self):
        page=page_with(self.card)
        cv2.rectangle(page,(60,470),(340,610),(0,0,0),2)
        pen(page)
        result=OpenCVSignatureDetector().detect(page,[],monotonic()+10)
        self.assertEqual(result.state,Evidence.UNCERTAIN)

    def test_resampled_slanted_mark_with_insufficient_shape_evidence_stays_uncertain(self):
        page=page_with(self.card)
        pen(page)
        rotation=cv2.getRotationMatrix2D((400,350),17, .85)
        rotated=cv2.warpAffine(page,rotation,(800,700),borderValue=(255,255,255))
        result=OpenCVSignatureDetector().detect(rotated,[],monotonic()+10)
        # Known false-negative/review case: boundaries are supported, but
        # resampling changes the thin mark's shape evidence. Do not relax it.
        self.assertEqual(result.layout['state'],'supported')
        self.assertEqual(result.state,Evidence.UNCERTAIN,result.reasons)

    def test_ordinary_uncertain_rule_does_not_erase_nearby_signature(self):
        page=page_with(self.card)
        pen(page)
        crosses=[{'state':'uncertain','line':[80,530,270,530],'metrics':{'support':1.,'contrast':180}}]
        self.assertEqual(self.detect(page,crosses).state,Evidence.PRESENT)

    def test_tiny_pen_mark_is_uncertain_rather_than_asserted_absent(self):
        page=page_with(self.card)
        cv2.line(page,(100,530),(104,534),(0,0,0),1)
        self.assertEqual(self.detect(page).state,Evidence.UNCERTAIN)

    def test_cross_out_band_cannot_supply_signature(self):
        page=page_with(self.card)
        pen(page,(100,530))
        crosses=[{'state':'present','line':[80,500,270,500],'metrics':{'support':1.,'contrast':180}},
                 {'state':'uncertain','line':[80,560,270,560],'metrics':{'support':1.,'contrast':180}}]
        self.assertNotEqual(self.detect(page,crosses).state,Evidence.PRESENT)

    def test_pen_inside_or_touching_card_is_ineligible(self):
        for position in ((210,210),(80,380)):
            page=page_with(self.card)
            pen(page,position)
            self.assertNotEqual(self.detect(page).state,Evidence.PRESENT)

    def test_two_cards_together_are_located_independently(self):
        page=page_with(self.card,size=(1050,800))
        page[470:770,100:600]=self.card
        pen(page,(230,900))
        result=self.detect(page)
        self.assertEqual(len(result.document_regions),2)
        self.assertEqual(result.state,Evidence.PRESENT,result.reasons)

    def test_blank_reference_location_does_not_prove_embedded_ink(self):
        gray=cv2.cvtColor(self.card,cv2.COLOR_BGR2GRAY)
        blank=gray.copy()
        blank[180:252,170:350]=210
        self.assertFalse(embedded_comparison(gray,blank,(.34,.6,.7,.84))[0])

    def test_unknown_layouts_and_timeouts_do_not_pass(self):
        page=np.full((700,800,3),255,np.uint8)
        pen(page)
        self.assertEqual(self.detect(page).state,Evidence.UNCERTAIN)
        with self.assertRaises(TimeoutError):
            self.detector.detect(page,[],monotonic()-1)

    def test_invalid_reference_package_fails_closed_without_breaking_crossout(self):
        service=VisualValidationService(Settings(visual_backend='opencv_crossout',signature_reference_manifest_path='missing.json'))
        service.initialize()
        self.assertIsNotNone(service.detector)
        self.assertIsNone(service.signature_detector.references)
        page=page_with(self.card)
        pen(page)
        result=service.signature_detector.detect(page,[],monotonic()+10)
        self.assertEqual(result.state,Evidence.UNCERTAIN)
        self.assertEqual(result.reference_state,'error')


class ApprovalReadinessTests(unittest.TestCase):
    def test_boundary_and_inspection_coverage_independently_gate_final_approval(self):
        from app.diagnostics import Diagnostics, current
        present = SignatureResult(Evidence.PRESENT, [], layout={'state':'supported'}, inspection_complete=True)
        absent = SignatureResult(Evidence.ABSENT, [], layout={'state':'supported'}, inspection_complete=True)
        noise = SignatureResult(Evidence.UNCERTAIN, [], layout={'state':'supported'}, inspection_complete=True)
        unknown = SignatureResult(Evidence.UNCERTAIN, [], layout={'state':'uncertain'}, inspection_complete=True)
        incomplete = SignatureResult(Evidence.PRESENT, [], layout={'state':'supported'}, inspection_complete=False)
        unsupported = SignatureResult(Evidence.PRESENT, [], layout={'state':'uncertain'}, inspection_complete=True)
        for signatures, expected in (([present,absent],'VERIFIED'),([absent,present],'VERIFIED'),
                                     ([present,noise],'VERIFIED'),([present,unknown],'MANUAL_REVIEW'),
                                     ([present,incomplete],'MANUAL_REVIEW'),([present,unsupported],'MANUAL_REVIEW'),
                                     ([absent,absent],'INVALID_DOCUMENT')):
            with self.subTest(expected=expected, signatures=signatures):
                service = VisualValidationService(Settings(visual_backend='opencv_crossout'))
                service.initialize()
                observer = Diagnostics()
                token = current.set(observer)
                try:
                    with patch.object(service.detector,'detect',return_value=CrossOutResult(Evidence.PRESENT,[],[])), \
                         patch.object(service.signature_detector,'detect',side_effect=signatures):
                        response = apply_document_validation(VerificationResponse(verified=True,status='MANUAL_REVIEW',message='test'),
                            images=[np.full((100,100,3),255,np.uint8) for _ in signatures],
                            extracted_name='TEST NAME',extracted_document_number='TEST1234',service=service)
                    self.assertEqual(response.status, expected)
                    self.assertEqual(response.verified, expected == 'VERIFIED')
                    self.assertEqual(response.diagnostics['model']['approval_ready'], expected != 'MANUAL_REVIEW')
                    self.assertEqual(response.diagnostics['checks']['visual_release']['state'],
                                     'not_approved' if expected == 'MANUAL_REVIEW' else 'approved')
                finally:
                    current.reset(token)

    def test_present_on_either_page_survives_ambiguous_ink_but_not_incomplete_inspection(self):
        image=np.full((100,100,3),255,np.uint8)
        present=SignatureResult(Evidence.PRESENT,[],layout={'state':'supported'},inspection_complete=True)
        noise=SignatureResult(Evidence.UNCERTAIN,[],layout={'state':'supported'},inspection_complete=True)
        limited=SignatureResult(Evidence.UNCERTAIN,[],layout={'state':'supported'},inspection_complete=False)
        unknown=SignatureResult(Evidence.UNCERTAIN,[],layout={'state':'uncertain'},inspection_complete=True)
        for pages,expected in (([present,noise],Evidence.PRESENT),([noise,present],Evidence.PRESENT),
                               ([present,limited],Evidence.UNCERTAIN),([present,unknown],Evidence.UNCERTAIN)):
            service=VisualValidationService(Settings(visual_backend='opencv_crossout'))
            service.initialize()
            with patch.object(service.detector,'detect',return_value=CrossOutResult(Evidence.PRESENT,[],[])), \
                 patch.object(service.signature_detector,'detect',side_effect=pages):
                result=service.inspect([image,image])
            self.assertEqual(result.signature,expected)
            self.assertEqual(result.approval_ready, expected == Evidence.PRESENT)

    def test_release_does_not_claim_to_authenticate_external_handwriting(self):
        # Known limitation: a facsimile can have identical visible pixels to pen
        # ink. Retain this adversarial case explicitly; enabling the release does
        # not improve printed-vs-handwritten accuracy or change the detector.
        for kind in ('cursive','facsimile'):
            page=page_with(np.full((300,500,3),(230,210,185),np.uint8))
            if kind=='cursive':
                cv2.putText(page,'Applicant',(90,550),cv2.FONT_HERSHEY_SCRIPT_COMPLEX,2,(0,0,0),2)
            else:
                pen(page)
            service=VisualValidationService(Settings(visual_backend='opencv_crossout'))
            service.initialize()
            evidence=service.signature_detector.detect(page, [], monotonic()+10)
            with patch.object(service.detector,'detect',return_value=CrossOutResult(Evidence.PRESENT,[],[])):
                response=apply_document_validation(VerificationResponse(verified=True,status='VERIFIED',message='test'),
                    images=[page],extracted_name='TEST NAME',extracted_document_number='TEST1234',service=service)
            self.assertEqual(response.verified, evidence.state == Evidence.PRESENT)
            self.assertEqual(response.status, 'VERIFIED' if evidence.state == Evidence.PRESENT else 'MANUAL_REVIEW')
            if kind == 'facsimile':
                self.assertTrue(response.verified, 'Known facsimile ambiguity must remain visible in evaluation.')

    def test_pages_aggregate_signature_evidence_without_hiding_unknown_coverage(self):
        image=np.full((100,100,3),255,np.uint8)
        for states,expected in (((Evidence.ABSENT,Evidence.PRESENT),Evidence.PRESENT),
                                ((Evidence.PRESENT,Evidence.UNCERTAIN),Evidence.UNCERTAIN),
                                ((Evidence.PRESENT,Evidence.ERROR),Evidence.ERROR)):
            service=VisualValidationService(Settings(visual_backend='opencv_crossout'))
            service.initialize()
            with patch.object(service.detector,'detect',return_value=CrossOutResult(Evidence.PRESENT,[],[])), \
                 patch.object(service.signature_detector,'detect',side_effect=[SignatureResult(s,[],
                     layout={'state':'uncertain' if s == Evidence.UNCERTAIN else 'supported'},inspection_complete=True) for s in states]):
                result=service.inspect([image,image])
            self.assertEqual(result.signature,expected)
            self.assertEqual(result.cross_out,Evidence.PRESENT)
            self.assertEqual(result.pages_checked,2)
            self.assertEqual(result.approval_ready, expected == Evidence.PRESENT)

    def test_signature_timeout_preserves_cross_out_result(self):
        service=VisualValidationService(Settings(visual_backend='opencv_crossout'))
        service.initialize()
        with patch.object(service.detector,'detect',return_value=CrossOutResult(Evidence.PRESENT,[],[])), \
             patch.object(service.signature_detector,'detect',side_effect=TimeoutError):
            result=service.inspect([np.full((100,100,3),255,np.uint8)])
        self.assertEqual(result.cross_out,Evidence.PRESENT)
        self.assertEqual(result.signature,Evidence.ERROR)
        self.assertFalse(result.approval_ready)

    def test_affirmative_candidates_without_readiness_still_cannot_approve(self):
        response=VerificationResponse(verified=True,status='VERIFIED',message='test')
        class Service:
            def inspect(self,images):
                return VisualResult(Evidence.PRESENT,Evidence.PRESENT,len(images),False)
        result=apply_document_validation(response,images=[object()],extracted_name='TEST NAME',
            extracted_document_number='TEST1234',service=Service())
        self.assertFalse(result.verified)
        self.assertEqual(result.status,'MANUAL_REVIEW')


if __name__=='__main__':
    unittest.main()
