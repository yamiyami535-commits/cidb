"""Relational guidance from the applicant-signature illustration.

The illustration says 'outside the ID', not 'at these page coordinates'.
These regions are search/display context only; they never establish a signature.
No signature pixels or whole-form template are matched.
"""
import cv2
import numpy as np


GUIDE_ID = 'external-applicant-section-v1'


def framed_graphic(binary):
    """A straight closed outline remains a graphic even with complex ink inside."""
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, .015*perimeter, True)
        if (3 <= len(polygon) <= 6 and cv2.isContourConvex(polygon) and
                cv2.contourArea(polygon) > .65*binary.size and
                cv2.arcLength(polygon, True) >= .93*perimeter):
            return True
        # Regular stars/seals can have a long contour without handwriting.
        points = polygon.reshape(-1, 2).astype(float)
        if len(points) >= 8 and len(points) % 2 == 0:
            radii = np.linalg.norm(points-points.mean(axis=0), axis=1)
            edges = np.linalg.norm(points-np.roll(points,1,axis=0), axis=1)
            even, odd = radii[::2], radii[1::2]
            if (min(even.mean(),odd.mean()) < .7*max(even.mean(),odd.mean()) and
                    even.std()/max(even.mean(),1) < .12 and odd.std()/max(odd.mean(),1) < .12 and
                    edges.std()/max(edges.mean(),1) < .12):
                return True
    return False


def unresolved_outlines(gray, exclusion_mask):
    """Exclude closed pale objects missed by colour, without declaring them IDs.

    A pale card and a form box may look alike. Both prevent a confident external
    origin claim unless an existing surface/reference already accounts for them.
    """
    edges = cv2.Canny(gray, 40, 120)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    regions = []
    covered = exclusion_mask.copy()
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        area = cv2.contourArea(contour)
        if area < max(400, .003*gray.size):
            break
        polygon = cv2.approxPolyDP(contour, .02*cv2.arcLength(contour,True), True)
        if not 4 <= len(polygon) <= 8 or not cv2.isContourConvex(polygon):
            continue
        rect = cv2.minAreaRect(polygon)
        a,b = rect[1]
        if min(a,b) < 40 or area/max(a*b,1) < .85:
            continue
        region = np.zeros_like(gray)
        cv2.fillConvexPoly(region,polygon,255)
        if np.mean(covered[region>0]>0) >= .85:
            continue
        regions.append(polygon)
        covered |= cv2.dilate(region,np.ones((13,13),np.uint8))
        if len(regions) >= 32:
            # Any unresolved object already holds the page uncertain; no pass
            # can result from hitting this conservative exclusion limit.
            break
    return regions


def supported_surface(polygon, shape):
    """Return a conservative card exclusion, or None for unknown geometry."""
    area = cv2.contourArea(polygon)
    rect = cv2.minAreaRect(polygon)
    rw, rh = rect[1]
    if (min(rw,rh) < 40 or not 1.1 <= max(rw,rh)/min(rw,rh) <= 2.4 or
            area/max(rw*rh,1) < .9 or area < .005*shape[0]*shape[1]):
        return None
    # Surface colour fades near scan edges. Use the enclosing supported rectangle
    # with a conservative boundary uncertainty band, never its eroded interior.
    padding = max(8., .1*min(rw,rh))
    expanded = (rect[0], (rw+2*padding,rh+2*padding), rect[2])
    return cv2.boxPoints(expanded)


def external_areas(mask, scale):
    """Partition free page space around ALL exclusions, independent of position."""
    h,w = mask.shape
    contours,_ = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    rectangles = [cv2.boundingRect(c) for c in contours]
    ys = sorted({0,h,*[v for _,y,_,rh in rectangles for v in (y,y+rh)]})
    areas=[]
    for top,bottom in zip(ys,ys[1:]):
        if bottom-top < 12:
            continue
        blocked = np.any(mask[top:bottom]>0,axis=0)
        edges = np.flatnonzero(np.diff(np.r_[False,~blocked,False]))
        for left,right in zip(edges[::2],edges[1::2]):
            if right-left < 12 or (right-left)*(bottom-top) < 400:
                continue
            areas.append({'box':[float(left/scale),top/scale,float(right/scale),bottom/scale],
                'basis':'outside_document_exclusions','state':'search_area',
                'reason':'Possible applicant-signature area outside excluded documents; location is not signature evidence.',
                'display':False})
    return areas


def candidate_area(box, mask, scale):
    """Context around a candidate; does not assume a below-card arrangement."""
    x1,y1,x2,y2 = np.rint(np.asarray(box)*scale).astype(int)
    margin=max(8,int(min(x2-x1,y2-y1)*.25))
    h,w=mask.shape
    a,b,c,d=max(0,x1-margin),max(0,y1-margin),min(w,x2+margin),min(h,y2+margin)
    if np.any(mask[b:d,a:c]):
        a,b,c,d=x1,y1,x2,y2
    return {'box':[a/scale,b/scale,c/scale,d/scale], 'basis':'candidate_context',
        'state':'search_area','display':True,
        'reason':'External candidate search area inferred from current document boundaries; not a template match or a signature pass.'}


def text_row_components(stats, outside):
    """Regular rows of separated glyphs are text evidence, not signatures."""
    result=set()
    for index in outside:
        x,y,w,h,area=stats[index]
        if not (5 <= h <= 100 and w <= 2.5*h):
            continue
        neighbours=[]
        for other in outside:
            a,b,c,d,_=stats[other]
            if .7*h <= d <= 1.4*h and c <= 2.5*d and abs((b+d)-(y+h)) <= .25*h and abs(a-x) <= 10*h:
                neighbours.append(other)
        if len(neighbours)>=4:
            result.update(neighbours)
    return result


def ruled_sections(gray, mask, scale, stats, text_components):
    """Label/rule structure is an optional field hint, not semantic recognition."""
    ink=cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,31,12)
    ink[mask>0]=0
    width=max(30,round(min(gray.shape)*.04))
    areas=[]
    for vertical in (False,True):
        kernel=np.ones((width,1) if vertical else (1,width),np.uint8)
        lines=cv2.morphologyEx(ink,cv2.MORPH_OPEN,kernel)
        contours,_=cv2.findContours(lines,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour)
            length,thickness=(h,w) if vertical else (w,h)
            if length < width or length/max(1,thickness) < 12:
                continue
            nearby=[]
            for index in text_components:
                a,b,c,d,_=map(int,stats[index])
                if (abs((a+c/2)-(x+w/2)) < (length if not vertical else length*.5) and
                    abs((b+d/2)-(y+h/2)) < (length if vertical else length*.5)):
                    nearby.append((a,b,a+c,b+d))
            if len(nearby)<4:
                continue
            a=min(x,*[r[0] for r in nearby]); b=min(y,*[r[1] for r in nearby])
            c=max(x+w,*[r[2] for r in nearby]); d=max(y+h,*[r[3] for r in nearby])
            if np.any(mask[b:d,a:c]):
                continue
            area={'box':[a/scale,b/scale,c/scale,d/scale],'basis':'label_and_rule',
                  'state':'search_area','display':True,
                  'reason':'A text-like row beside a rule suggests a form field. This optional layout hint does not prove a signature.'}
            if not any(np.linalg.norm(np.asarray(area['box'])-p['box']) < 10 for p in areas):
                areas.append(area)
            if len(areas)>=12:
                return areas
    return areas
