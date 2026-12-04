"""Experimental external-ink evidence, separate from cross-out detection.

No signature template, expected name, label or fixed page position is used.
Whole IDs and cross-out annotations are excluded. Rule evidence does not prove
who signed or whether ink was physically added; approval remains release-held.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

from .signature_references import deadline_check
from .signature_layout import GUIDE_ID, supported_surface, external_areas, candidate_area, text_row_components, ruled_sections, framed_graphic, unresolved_outlines
from .visual_types import Evidence
from .document_localization import paper_background


@dataclass
class SignatureResult:
    state: Evidence
    reasons: list[str]
    detections: list[dict] = field(default_factory=list)
    reference_state: str = 'uncertain'
    reference_regions: list = field(default_factory=list)
    document_regions: list = field(default_factory=list)
    embedded_state: str = 'uncertain'
    layout: dict = field(default_factory=dict)
    areas: list[dict] = field(default_factory=list)
    inspection_complete: bool = False


def surface_exclusions(image, diagnostics=None):
    """Conservative exclusion extents, NOT the cross-out content detector.

    Multiple large paper-separated objects are excluded even when their ID
    version is unknown. Unsupported geometry prevents affirmative evidence.
    """
    h, w = image.shape[:2]
    lab, background, paper_known, paper = paper_background(image,.015,18)
    if diagnostics is not None:
        diagnostics.update(paper)
    distance = np.linalg.norm(lab-background, axis=2)
    mask = (distance > 25).astype(np.uint8)*255
    k = max(7, round(min(h,w)*.025) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k,k),np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k,k),np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # No minimum fraction matching a one-card form: small IDs in combined pages
    # must also be excluded. Unknown large photos/graphics cannot be signatures.
    regions = [cv2.convexHull(c) for c in contours if cv2.contourArea(c) >= max(400, .003*h*w)]
    return regions, paper_known


def annotation_mask(shape, detections, scale):
    mask = np.zeros(shape, np.uint8)
    candidates = []
    for item in detections:
        metrics = item.get('metrics', {})
        if not item.get('line') or metrics.get('support', 0) < .7 or metrics.get('contrast', 0) < 40:
            continue
        a, b = np.asarray(item['line'], np.float32).reshape(2,2)*scale
        delta = b-a
        length = float(np.linalg.norm(delta))
        if length < 25:
            continue
        candidates.append((a,b,delta/length,item.get('state')=='present'))
    def paired(first, second):
        a,b,direction,_ = first
        c,d,other,_ = second
        normal = np.array([-direction[1],direction[0]])
        gap = abs(float((c-a)@normal))
        lo,hi = sorted([float((c-a)@direction),float((d-a)@direction)])
        return (abs(float(direction@other)) >= .97 and gap < .12*min(shape) and
                min(np.linalg.norm(b-a),hi)-max(0.,lo) > 25)
    # An uncertain parallel partner of a confirmed cross-out can bound its
    # annotation band. This excludes ink; it NEVER upgrades cross-out evidence.
    # Unrelated uncertain rules must not erase an external signature.
    lines = [line[:3] for line in candidates if line[3] or
             any(other[3] and paired(line,other) for other in candidates)]
    for a,b,_ in lines:
        cv2.line(mask, tuple(np.rint(a).astype(int)), tuple(np.rint(b).astype(int)), 255, 13)
    for i,(a,b,direction) in enumerate(lines):
        for c,d,other in lines[i+1:]:
            normal = np.array([-direction[1],direction[0]])
            gap = abs(float((c-a)@normal))
            if abs(float(direction@other)) >= .97 and gap < .12*min(shape):
                lo,hi = sorted([float((c-a)@direction),float((d-a)@direction)])
                if min(np.linalg.norm(b-a),hi)-max(0.,lo) > 25:
                    cv2.fillConvexPoly(mask, cv2.convexHull(np.rint([a,b,c,d]).astype(np.int32)),255)
    return cv2.dilate(mask,np.ones((7,7),np.uint8))


class OpenCVSignatureDetector:
    release_id = 'opencv-external-signature-v4'

    def __init__(self, references=None, reference_issue='Optional clean ID references are not configured. Supported document boundaries exclude all internal marks; embedded-signature identification is not required.', reference_error=False):
        self.references, self.reference_issue = references, reference_issue
        self.reference_error = reference_error

    def detect(self, image, cross_detections, deadline):
        deadline_check(deadline)
        h,w = image.shape[:2]
        scale = min(1.,1600/max(h,w))
        if scale < .25 or min(h,w) < 100:
            return SignatureResult(Evidence.UNCERTAIN,['Insufficient resolution for complete signature inspection.'])
        view = cv2.resize(image,(round(w*scale),round(h*scale))) if scale < 1 else image
        gray = cv2.cvtColor(view,cv2.COLOR_BGR2GRAY)
        paper={}
        surfaces, paper_known = surface_exclusions(view,paper)
        matches = self.references.locate(view,deadline,surfaces) if self.references is not None else []
        mask = np.zeros_like(gray)
        matched_mask = np.zeros_like(gray)
        for match in matches:
            cv2.fillConvexPoly(matched_mask,np.rint(match['polygon']).astype(np.int32),255)
        matched_mask = cv2.dilate(matched_mask,np.ones((13,13),np.uint8))
        unknown = 0
        geometry = []
        unmatched = 0
        for polygon in surfaces:
            surface = np.zeros_like(gray)
            cv2.fillConvexPoly(surface,polygon,255)
            if np.mean(matched_mask[surface > 0] > 0) < .9:
                unmatched += 1
                supported = supported_surface(polygon,gray.shape)
                if supported is None:
                    unknown += 1
                else:
                    geometry.append(supported)
                    cv2.fillConvexPoly(mask,np.rint(supported).astype(np.int32),255)
            mask |= surface
        mask |= matched_mask
        mask = cv2.dilate(mask,np.ones((13,13),np.uint8))
        outlines = unresolved_outlines(gray,mask)
        for polygon in outlines:
            cv2.fillConvexPoly(mask,polygon,255)
        if outlines:
            mask = cv2.dilate(mask,np.ones((13,13),np.uint8))
            unknown += len(outlines)
        areas = external_areas(mask,scale)
        mask |= annotation_mask(gray.shape,cross_detections,scale)
        known = bool(matches or geometry) and unknown == 0 and paper_known and not self.reference_error
        layout = {'guide_id':GUIDE_ID,'state':'supported' if known else 'uncertain',
                  'paper_background':paper,
                  'fixed_coordinates':False,'signature_shape_matching':False,
                  'id_reference_state':'error' if self.reference_error else 'not_configured' if self.references is None else 'matched' if unmatched == 0 and matches else 'uncertain'}
        reasons = [f'Excluded {len(matches)} reference-matched ID(s), {len(geometry)} geometrically supported document surface(s) and {unknown} unresolved object(s).',
                   'Applicant-section guidance is active: search outside every document, with no fixed position, label or signature template.']
        if self.references is None:
            reasons.append(self.reference_issue)
        if not known:
            reasons.append('Document exclusion coverage is unconfirmed; external marks cannot establish customer-added origin.')
        if paper['method'] != 'uniform_rim':
            reasons.append(f"Paper background: {paper['method'].replace('_',' ')}; rim support {paper['rim_support']:.1%}. No fixed document position is assumed.")
        if outlines:
            reasons.append('Closed pale object boundaries were excluded; they may be IDs or form boxes and require reference/manual resolution.')
        ink = cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,12)
        ink[gray > 220] = 0
        count, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
        if count > 10000:
            return SignatureResult(Evidence.UNCERTAIN,reasons+['Ink inspection limit exceeded.'])
        detections = []
        unresolved_ink = False
        outside = []
        # Evaluate whole components; never turn a clipped fragment of an ID or
        # cross-out into a new signature by erasing its intersecting pixels.
        for index in range(1,count):
            deadline_check(deadline)
            x,y,cw,ch,area = map(int,stats[index])
            if area < 3:
                continue
            component = labels[y:y+ch,x:x+cw] == index
            if np.any(mask[y:y+ch,x:x+cw][component]):
                continue
            if area < 12 or cw < 6 or ch < 6:
                unresolved_ink = True
                continue
            outside.append(index)
        if len(outside) >= 256:
            return SignatureResult(Evidence.UNCERTAIN,reasons+['External-ink candidate limit prevents complete inspection.'],layout=layout,areas=areas)
        text_components = text_row_components(stats,outside)
        areas.extend(ruled_sections(gray,mask,scale,stats,text_components))
        for index in outside:
            deadline_check(deadline)
            x,y,cw,ch,area = map(int,stats[index])
            component = labels[y:y+ch,x:x+cw] == index
            binary = component.astype(np.uint8)*255
            contours,_ = cv2.findContours(binary,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
            perimeter = sum(cv2.arcLength(c,True) for c in contours)
            complexity = float(perimeter/max(np.hypot(cw,ch),1))
            fill = area/(cw*ch)
            graphic = framed_graphic(binary)
            # Straight rules, boxes and isolated type glyphs are not affirmative
            # handwriting evidence. Small/simple marks remain uncertain, not absent.
            expressive = bool(complexity >= 4.5 and .025 <= fill <= .55 and cw >= 18 and ch >= 12 and index not in text_components and not graphic)
            state = 'present' if expressive and known else 'uncertain'
            reason = ('Connected signature-like ink outside all supported document exclusions and cross-out bands.' if expressive else
                      'External ink has insufficient shape evidence to distinguish a pen mark from text, a rule or a graphic.')
            if index in text_components:
                reason = 'Aligned, similarly sized components form a text row; this is not affirmative signature evidence.'
            if graphic:
                reason = 'A closed frame or regular geometric outline indicates a graphic; contour complexity is not signature evidence.'
            if not known:
                reason += ' Document exclusion coverage is incomplete.'
            # Suppress small printed glyphs in the main overlay, but retain the
            # uncertainty in the aggregate rather than claiming a missing mark.
            detections.append({'label':'customer_signature','state':state,
                'box':[x/scale,y/scale,(x+cw)/scale,(y+ch)/scale],
                'method':'external_ink','display':expressive,'reason':reason,
                'metrics':{'contour_complexity':round(complexity,3),'ink_fraction':round(fill,3),
                           'text_row':index in text_components,'framed_graphic':graphic,'outside_document_exclusions':True}})
            if expressive:
                areas.append(candidate_area(detections[-1]['box'],mask,scale))
        reference_regions, documents, embedded = [], [], []
        documents.extend({'kind':'document_surface','source':'geometry','polygon':(polygon/scale).tolist()} for polygon in geometry)
        documents.extend({'kind':'unresolved_object','source':'closed_outline','polygon':(polygon.reshape(-1,2)/scale).tolist()} for polygon in outlines)
        for match in matches:
            polygon = match['polygon']/scale
            documents.append({'kind':match['kind'],'source':'reference','polygon':polygon.tolist(),'inliers':match['inliers']})
            for item in match['embedded']:
                box = (np.asarray(item['box'])/scale).tolist()
                reference_regions.append(box)
                embedded.append(item['state'])
                detections.append({'label':'embedded_signature','state':item['state'],'box':box,
                    'method':'aligned_reference_comparison','display':True,
                    'reason':'Printed reference patch compared after whole-card alignment; ineligible as a customer signature.',
                    'metrics':{'edge_similarity':item['similarity']}})
        candidates = [d for d in detections if d['label']=='customer_signature']
        state = (Evidence.PRESENT if any(d['state']=='present' for d in candidates) else
                 Evidence.UNCERTAIN if candidates or unresolved_ink or not known else Evidence.ABSENT)
        if unresolved_ink:
            reasons.append('Small external ink components are unresolved; they are not affirmative signature evidence.')
        reasons.append('External signature-like candidate found.' if state == Evidence.PRESENT else
                       'No customer-added signature was established.' if state == Evidence.UNCERTAIN else
                       'No eligible external pen mark found outside the supported document exclusions.')
        deadline_check(deadline)
        return SignatureResult(state,reasons,detections,layout['id_reference_state'],reference_regions,documents,
                               'present' if 'present' in embedded else 'uncertain' if embedded or self.references is None or unmatched or not known else 'absent',layout,areas,True)
