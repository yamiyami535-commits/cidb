"""Reference-only card alignment for external signature inspection.

The reference is a tightly cropped, unmarked ID, never a submission/form layout.
No references are learned from incoming documents. Matches establish exclusion
regions; even a matching embedded signature cannot be customer evidence.
"""
import json
from pathlib import Path
from time import monotonic

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .document_references import DocumentReferences, ReferenceSpec, checked_asset


class SignatureManifest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format_version: int = Field(ge=1, le=1)
    release_id: str = Field(min_length=1)
    references: list[ReferenceSpec] = Field(min_length=1, max_length=64)


def deadline_check(deadline):
    if monotonic() > deadline:
        raise TimeoutError('Signature reference inspection deadline exceeded.')


def embedded_comparison(reference, observed, region):
    """Compare actual aligned pixels, not just an expected signature location."""
    h, w = reference.shape
    a, b, c, d = region
    x1, y1, x2, y2 = int(a*w), int(b*h), int(c*w), int(d*h)
    ref, seen = reference[y1:y2, x1:x2], observed[y1:y2, x1:x2]
    if min(ref.shape, default=0) < 5:
        return False, 0.
    edges = cv2.Canny(ref, 60, 150)
    other = cv2.Canny(seen, 60, 150)
    if np.count_nonzero(edges) < 20 or np.count_nonzero(other) < 20:
        return False, 0.
    kernel = np.ones((3, 3), np.uint8)
    recall = np.mean(cv2.dilate(other, kernel)[edges > 0] > 0)
    precision = np.mean(cv2.dilate(edges, kernel)[other > 0] > 0)
    similarity = float(min(recall, precision))
    return similarity >= .7, round(similarity, 3)


class SignatureReferences:
    def __init__(self, manifest_path):
        path = Path(manifest_path).resolve()
        self.manifest = SignatureManifest.model_validate(json.loads(path.read_text(encoding='utf-8')))
        # Reuse existing checksum, package-boundary, kind, box and feature checks.
        library = DocumentReferences(path.parent, self.manifest.references)
        self.entries = []
        for spec, shape, points, descriptors in library.entries:
            asset = checked_asset(path.parent, spec.image, spec.sha256)
            gray = cv2.imdecode(np.frombuffer(asset.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            gray = cv2.resize(gray, (shape[1], shape[0]), interpolation=cv2.INTER_AREA)
            self.entries.append((spec, gray, points, descriptors))

    def locate(self, image, deadline, search_regions=None):
        """Find each ID anywhere on a page, including multiple sides/instances."""
        if search_regions:
            # Repeated instances have equally good descriptors and fail Lowe's
            # ratio test on the whole page. Search independent surface proposals
            # as well, retaining a full-page search for pale/white ID layouts.
            found = []
            h,w = image.shape[:2]
            for region in search_regions:
                deadline_check(deadline)
                x,y,rw,rh = cv2.boundingRect(region)
                x,y = max(0,x-12),max(0,y-12)
                crop = image[y:min(h,y+rh+24),x:min(w,x+rw+24)]
                for match in self.locate(crop,deadline):
                    match['polygon'] += np.float32([x,y])
                    for item in match['embedded']:
                        item['box'] = (np.asarray(item['box'])+[x,y,x,y]).tolist()
                    found.append(match)
            for match in self.locate(image,deadline):
                if not any(cv2.pointPolygonTest(p['polygon'],tuple(match['polygon'].mean(axis=0).astype(float)),False)>=0 for p in found):
                    found.append(match)
            if len(found) >= 8:
                raise ValueError('Signature reference instance limit reached.')
            return found
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        points, descriptors = cv2.ORB_create(nfeatures=5000).detectAndCompute(gray, None)
        if descriptors is None or len(points) < 12:
            return []
        found = []
        matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        for spec, reference, source_points, source_descriptors in self.entries:
            remaining = np.arange(len(points))
            for _ in range(8):
                deadline_check(deadline)
                if len(remaining) < 12:
                    break
                pairs = matcher.knnMatch(source_descriptors, descriptors[remaining], k=2)
                good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < .7*p[1].distance]
                if len(good) < 12:
                    break
                source = np.float32([source_points[m.queryIdx].pt for m in good])
                target = np.float32([points[remaining[m.trainIdx]].pt for m in good])
                transform, inliers = cv2.findHomography(source, target, cv2.RANSAC, 3.)
                if transform is None or inliers is None or inliers.sum() < 12 or inliers.mean() < .6:
                    break
                h, w = reference.shape
                support = source[inliers.ravel().astype(bool)]
                if cv2.contourArea(cv2.convexHull(support)) < .15*w*h:
                    break
                polygon = cv2.perspectiveTransform(np.float32([[[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]]]), transform)[0]
                ih, iw = gray.shape
                if (not np.isfinite(polygon).all() or not cv2.isContourConvex(polygon) or
                        not .005*ih*iw <= abs(cv2.contourArea(polygon)) <= 1.1*ih*iw or
                        np.any(polygon < -8) or np.any(polygon[:, 0] > iw+8) or np.any(polygon[:, 1] > ih+8)):
                    break
                edges = np.linalg.norm(np.roll(polygon, -1, axis=0)-polygon, axis=1)
                if edges.min() < 40 or max(edges[0]/edges[2], edges[2]/edges[0], edges[1]/edges[3], edges[3]/edges[1]) > 2:
                    break
                # Remove the whole matched instance, not just one cluster of
                # inliers, before looking for another instance of this card.
                remaining = np.array([i for i in remaining if cv2.pointPolygonTest(polygon, points[i].pt, False) < 0])
                if any(cv2.pointPolygonTest(p['polygon'], tuple(polygon.mean(axis=0).astype(float)), False) >= 0 for p in found):
                    continue
                aligned = cv2.warpPerspective(gray, np.linalg.inv(transform), (w, h), borderValue=255)
                embedded = []
                for region in spec.embedded_signatures:
                    a, b, c, d = region
                    projected = cv2.perspectiveTransform(np.float32([[[a*w,b*h],[c*w,b*h],[c*w,d*h],[a*w,d*h]]]), transform)[0]
                    present, similarity = embedded_comparison(reference, aligned, region)
                    embedded.append({'box': [float(projected[:,0].min()), float(projected[:,1].min()),
                                             float(projected[:,0].max()), float(projected[:,1].max())],
                                     'state': 'present' if present else 'uncertain', 'similarity': similarity})
                found.append({'kind': spec.kind, 'polygon': polygon, 'embedded': embedded,
                              'inliers': int(inliers.sum())})
                if len(found) >= 8:
                    # Do not silently truncate an arbitrarily crowded document.
                    raise ValueError('Signature reference instance limit reached.')
        deadline_check(deadline)
        return found
