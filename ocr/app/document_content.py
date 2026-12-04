"""Conservative geometric document/content evidence, without CIDB text input.

This is not an authenticity or document-template classifier. Unknown boundaries
or unsupported content cannot establish a cross-out and remain uncertain.
"""
import cv2
import numpy as np

from .visual_types import Evidence
from .document_localization import paper_background, surface_polygon


def document_regions(view, clean_gray, deadline_check, diagnostics=None):
    """Propose supported card surfaces as well as closed edge outlines.

    Edge contours alone merge annotations with a card or fragment at pale scan
    boundaries. Surface segmentation uses a measured, uniform paper background;
    it never assumes the page or an arbitrary bounding rectangle is a document.
    Both proposal sources pass the same area/shape/interior-support checks.
    """
    h, w = clean_gray.shape
    outlines = cv2.morphologyEx(cv2.Canny(cv2.GaussianBlur(clean_gray, (5, 5), 0), 40, 100),
                              cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    contours, _ = cv2.findContours(outlines, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    proposals = [(contour, 'edge', None) for contour in contours]
    # Lab distance retains pale chromatic boundaries lost by grayscale Canny.
    lab, background, paper_known, paper = paper_background(view)
    # Unknown/nonuniform surroundings must not invent a foreground boundary.
    if paper_known:
        threshold = paper.get('foreground_distance',25.)
        foreground = (np.linalg.norm(lab-background, axis=2) > threshold).astype(np.uint8)*255
        # Remove thin annotation/text branches BEFORE closing holes in a surface.
        # Large openings can erase pale/security-pattern surfaces. Evaluate a
        # bounded scale pyramid; every proposal must meet the same support rules.
        surface_proposals=[]
        for size in sorted({7,max(7,round(min(h,w)*.02)|1),max(7,round(min(h,w)*.035)|1)},reverse=True):
            deadline_check()
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
            opened = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, kernel)
            opened = cv2.morphologyEx(opened, cv2.MORPH_CLOSE, kernel)
            contours, _ = cv2.findContours(opened, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            surface_proposals.extend((contour,'surface',opened) for contour in contours)
        # Seal small security-pattern holes before removing thin annotations.
        # This additional proposal still needs measured dense surface support.
        sealed=cv2.morphologyEx(foreground,cv2.MORPH_CLOSE,np.ones((7,7),np.uint8))
        size=max(7,round(min(h,w)*.035)|1)
        sealed=cv2.morphologyEx(sealed,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(size,size)))
        contours,_=cv2.findContours(sealed,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        surface_proposals.extend((contour,'surface',sealed) for contour in contours)
        proposals=surface_proposals+proposals
    regions, sources = [], []
    rejected = {'area':0,'shape':0,'outline':0,'surface_support':0}
    for contour, source, support in proposals:
        deadline_check()
        area = abs(cv2.contourArea(contour))
        if not .12*w*h <= area <= .95*w*h:
            rejected['area'] += 1
            continue
        rw, rh = cv2.minAreaRect(contour)[1]
        if min(rw, rh) <= 0 or not 1.1 <= max(rw, rh)/min(rw, rh) <= 2.3 or area/(rw*rh) < .85:
            rejected['shape'] += 1
            continue
        polygon = surface_polygon(contour,support)
        if polygon is None:
            rejected['outline'] += 1
            continue
        mask = np.zeros_like(clean_gray)
        cv2.fillConvexPoly(mask, polygon, 255)
        if support is not None and np.mean(support[mask > 0] > 0) < .85:
            rejected['surface_support'] += 1
            continue
        mask = cv2.erode(mask, np.ones((9, 9), np.uint8))
        if any(np.count_nonzero((mask > 0) & (existing > 0))/max(np.count_nonzero(mask), 1) > .9 for existing in regions):
            continue
        regions.append(mask)
        sources.append(source)
    if diagnostics is not None:
        diagnostics.update(paper=paper,rejected=rejected)
    return regions, sources


def validate_content(image, result, deadline_check):
    height, width = image.shape[:2]
    scale = min(1., 1000/max(height, width))
    view = cv2.resize(image, (round(width*scale), round(height*scale))) if scale < 1 else image
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    remove = np.zeros_like(gray)
    for item in result.detections:
        if item['metrics']['support'] < .75 or item['metrics']['contrast'] < 45:
            continue
        a, b = np.array(item['line']).reshape(2, 2)*scale
        delta = abs(b-a)
        if min(delta) < .15*max(delta):
            continue
        detector_scale = min(1., 1600/max(height, width))
        ink_width = item['metrics'].get('stroke_width', 5)*scale/detector_scale
        cv2.line(remove, tuple(np.rint(a).astype(int)), tuple(np.rint(b).astype(int)), 255, max(5, int(np.ceil(ink_width+6))))
    deadline_check()
    # Exclude the candidate ink itself from document-boundary/content evidence.
    clean = cv2.inpaint(gray, remove, 3, cv2.INPAINT_TELEA) if remove.any() else gray
    edges = cv2.Canny(cv2.GaussianBlur(clean, (3, 3), 0), 40, 120)
    edges[cv2.dilate(remove, np.ones((5, 5), np.uint8)) > 0] = 0
    clean_color = cv2.inpaint(view, remove, 3, cv2.INPAINT_TELEA) if remove.any() else view
    diagnostics={}
    regions, sources = document_regions(clean_color, clean, deadline_check, diagnostics)
    for item in result.detections:
        deadline_check()
        a, b = np.array(item['line']).reshape(2, 2)*scale
        length = np.linalg.norm(b-a)
        points = np.rint(np.linspace(a, b, max(20, int(length/3)))).astype(int)
        points[:, 0] = np.clip(points[:, 0], 0, w-1)
        points[:, 1] = np.clip(points[:, 1], 0, h-1)
        confirmed = False
        best = {'interior_fraction': 0., 'content_samples': 0}
        # Search beyond the band erased above, then retain the original eight
        # pixels of independent context. A fixed eight-pixel window could sit
        # entirely inside the erased band for thick strokes or resized pages.
        detector_scale=min(1.,1600/max(height,width))
        ink_width=item['metrics'].get('stroke_width',5)*scale/detector_scale
        context_radius=8+int(np.ceil(max(5,ink_width+6)/2))+2
        for region in regions:
            inside = region[points[:, 1], points[:, 0]] > 0
            fraction = float(np.mean(inside))
            hits = 0
            for x, y in points[inside]:
                local = edges[max(0,y-context_radius):y+context_radius+1, max(0,x-context_radius):x+context_radius+1]
                interior = region[max(0,y-context_radius):y+context_radius+1, max(0,x-context_radius):x+context_radius+1]
                hits += int(np.count_nonzero((local > 0) & (interior > 0)) >= 3)
            if hits > best['content_samples']:
                best = {'interior_fraction': round(fraction, 3), 'content_samples': hits}
            if fraction >= .12 and length*fraction >= 15 and hits >= max(4, int(inside.sum()*.15)):
                confirmed = True
                break
        item['metrics']['document_content'] = {**best, 'confirmed': confirmed,'context_radius':context_radius}
        if not confirmed:
            if item['state'] == 'present':
                item['state'] = 'uncertain'
            item['display'] = False
            item['reason'] += ' Document-content crossing is unconfirmed (unknown boundary, margin-only stroke or insufficient independent content).'
        else:
            item['reason'] += ' Stroke intersects an identified document interior with independent content beside the stroke.'
            item['display'] = bool(item['display'] and (item['state'] == 'present' or
                (item['metrics'].get('length_evidence') and item['metrics']['support'] >= .8)))
    result.state = (Evidence.PRESENT if any(item['state'] == 'present' for item in result.detections) else
                    Evidence.UNCERTAIN if result.detections or result.state == Evidence.UNCERTAIN else Evidence.ABSENT)
    result.reasons.insert(0, f"Document-content check: {len(regions)} geometric document region(s); "
                          "only strokes crossing independent interior content can qualify.")
    result.reasons.insert(1, f"Boundary evidence: {sources.count('surface')} paper-separated surface(s), {sources.count('edge')} closed edge region(s).")
    paper=diagnostics['paper']
    result.reasons.insert(2, f"Paper background: {paper['method'].replace('_',' ')}; rim support {paper['rim_support']:.1%}. "
        "Boundary proposals rejected: "+', '.join(f'{count} {reason.replace("_"," ")}' for reason,count in diagnostics['rejected'].items())+'.')
    if result.state != Evidence.PRESENT:
        result.reasons = [reason.replace('Cross-out stroke evidence found using OpenCV rules; not an overall approval.',
                                         'No stroke has both affirmative appearance and confirmed document-content crossing.') for reason in result.reasons]
    deadline_check()
    return result
