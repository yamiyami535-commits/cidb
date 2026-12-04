"""Shared paper evidence; never treats padding or the whole page as an ID."""
import cv2
import numpy as np


def paper_background(image, rim_fraction=.02, tolerance=15):
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    h,w = image.shape[:2]
    n = max(2, round(min(h,w)*rim_fraction))
    strips = [lab[:n], lab[-n:], lab[:,:n].transpose(1,0,2), lab[:,-n:].transpose(1,0,2)]
    rim = np.concatenate([s.reshape(-1,3) for s in strips])
    background = np.median(rim,axis=0)
    residual = np.linalg.norm(rim-background,axis=1)
    fraction = float(np.mean(residual < tolerance))
    if background[0] >= 210 and fraction >= .8:
        return lab, background, True, {'method':'uniform_rim','rim_support':round(fraction,3),
                                      'foreground_distance':max(25.,float(np.percentile(residual,80))*3)}
    # Edge-touching cards contaminate side strips. Require agreement between
    # multiple independently uniform bright patches on opposing page edges.
    patches=[]
    for side,strip in enumerate(strips):
        for patch in np.array_split(strip,8,axis=1):
            pixels=patch.reshape(-1,3)
            centre=np.median(pixels,axis=0)
            if centre[0] >= 230 and np.mean(np.linalg.norm(pixels-centre,axis=1)<8) >= .95:
                patches.append((side,centre,len(pixels)))
    if patches:
        centre=np.median([p[1] for p in patches],axis=0)
        agreeing=[p for p in patches if np.linalg.norm(p[1]-centre)<8]
        sides={p[0] for p in agreeing}
        coverage=sum(p[2] for p in agreeing)/len(rim)
        if len(agreeing)>=4 and coverage>=.35 and ({0,1}<=sides or {2,3}<=sides):
            return lab,centre,True,{'method':'opposing_paper_patches','rim_support':round(fraction,3),'patches':len(agreeing)}
    return lab,background,False,{'method':'unconfirmed','rim_support':round(fraction,3)}


def surface_polygon(contour, support):
    """Repair concave surface segmentation only with dense measured support."""
    polygon=cv2.approxPolyDP(contour,.025*cv2.arcLength(contour,True),True)
    if 4 <= len(polygon) <= 8 and cv2.isContourConvex(polygon):
        return polygon
    if support is None:
        return None
    hull=cv2.convexHull(contour)
    polygon=cv2.approxPolyDP(hull,.025*cv2.arcLength(hull,True),True)
    if len(polygon)!=4 or not cv2.isContourConvex(polygon):
        return None
    mask=np.zeros_like(support)
    cv2.fillConvexPoly(mask,polygon,255)
    if np.mean(support[mask>0]>0) < .85:
        return None
    return polygon
