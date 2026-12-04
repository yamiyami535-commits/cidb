"""Interpret a one-page MyKad submission in Paddle's aligned coordinate frame.

Only extraction uses these groups. Visual checks always inspect the complete
original upload, including the paper outside the cards. No second OCR inference,
fixed front/back position, name dictionary or document-number rewrite is used.
"""
from time import monotonic

import cv2
import numpy as np

from .document_content import document_regions
from .verifier import evaluate_mykad_front, evaluate_mykad_back, extract_document_name


class PageLines(list):
    def __init__(self, lines=(), groups=(), reason='Document layout evidence is unavailable.'):
        super().__init__(lines)
        self.groups = list(groups)
        self.layout_reason = reason


def line_angle(payload, index):
    """Recognition can filter detection rows; map orientation by polygon."""
    polygons = payload.get('rec_polys', [])
    detected = payload.get('dt_polys')
    angles = payload.get('textline_orientation_angles')
    if angles is None or index >= len(polygons):
        return None
    if detected is not None and len(detected) == len(angles):
        matches = [i for i, polygon in enumerate(detected)
                   if np.array_equal(polygon, polygons[index])]
        return angles[matches[0]] if len(matches) == 1 else None
    if len(angles) == len(polygons):
        return angles[index]
    return None


def ordered_group(entries):
    """Resolve reading direction from recognised text, not page position."""
    directions, weights = [], []
    for line, polygon, angle in entries:
        if angle in (0, 1) and line.confidence >= .8 and len(line.text) >= 3:
            direction = polygon[1]-polygon[0]
            length = np.linalg.norm(direction)
            if length > 0:
                directions.append(direction/length * (1 if angle == 0 else -1))
                weights.append(line.confidence)
    if len(directions) < 2:
        return None
    direction = np.average(directions, axis=0, weights=weights)
    if np.linalg.norm(direction) < .85:
        return None  # Conflicting text directions must not invent reading order.
    direction /= np.linalg.norm(direction)
    normal = np.array([-direction[1], direction[0]])
    positioned = [(float(p.mean(axis=0)@normal), float(p.mean(axis=0)@direction), line)
                  for line, p, _ in entries]
    height = float(np.median([np.ptp(p@normal) for _, p, _ in entries]))
    rows = []
    for y, x, line in sorted(positioned, key=lambda item: (item[0], item[1])):
        if not rows or y-rows[-1][0] > max(2., height*.5):
            rows.append((y, []))
        rows[-1][1].append((x, line))
    return [line for _, row in rows for _, line in sorted(row, key=lambda item: item[0])]


def group_page(payload, lines):
    """Use OCR polygons only with the matching preprocessor output image."""
    result = PageLines(lines)
    image = payload.get('doc_preprocessor_res', {}).get('output_img')
    if not isinstance(image, np.ndarray) or image.ndim != 3:
        return result
    polygons = payload.get('rec_polys')
    raw = payload.get('rec_texts', [])
    if polygons is None or len(polygons) != len(raw):
        return result
    deadline = monotonic()+2

    def check_deadline():
        if monotonic() > deadline:
            raise TimeoutError('Document layout inspection deadline exceeded.')

    try:
        scale = min(1., 1000/max(image.shape[:2]))
        view = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image
        masks, _ = document_regions(view, cv2.cvtColor(view, cv2.COLOR_BGR2GRAY), check_deadline)
        if not 1 <= len(masks) <= 2:
            result.layout_reason = 'Expected one or two supported card regions; layout is unresolved.'
            return result
        entries = [[] for _ in masks]
        line_index = 0
        for index, text in enumerate(raw):
            if not str(text).strip():
                continue
            check_deadline()
            line = lines[line_index]
            line_index += 1
            polygon = np.asarray(polygons[index], np.float32)
            if polygon.shape != (4, 2) or not np.isfinite(polygon).all():
                continue
            stamp = np.zeros(view.shape[:2], np.uint8)
            cv2.fillConvexPoly(stamp, np.rint(polygon*scale).astype(np.int32), 255)
            area = np.count_nonzero(stamp)
            if not area:
                continue
            memberships = [i for i, mask in enumerate(masks)
                           if np.count_nonzero((stamp > 0) & (mask > 0))/area >= .8]
            if len(memberships) == 1:
                entries[memberships[0]].append((line, polygon, line_angle(payload, index)))
        groups = [ordered_group(group) for group in entries]
        if any(group is None or not group for group in groups):
            result.layout_reason = 'Card text orientation or coverage is unresolved.'
            return result
        result.groups = groups
        result.layout_reason = f'{len(groups)} card region(s) interpreted using aligned OCR positions and text orientation.'
    except (TimeoutError, ValueError, TypeError, IndexError, cv2.error):
        result.layout_reason = 'Document layout inspection failed or exceeded its limit.'
    return result


def extract_page(lines):
    """Require one identifiable front; independently check another card if present."""
    groups = getattr(lines, 'groups', [])
    reason = getattr(lines, 'layout_reason', 'Document layout evidence is unavailable.')
    fronts = [evaluate_mykad_front(group) for group in groups]
    front_labels = {'KAD PENGENALAN', 'IDENTITY CARD', 'MYKAD', 'WARGANEGARA'}
    eligible = [i for i, (document, number) in enumerate(fronts)
                if document.passed and number and front_labels.intersection(document.matched_keywords)]
    if len(eligible) != 1:
        return None, None, {}, False, reason+' A unique MyKad front could not be established.'
    index = eligible[0]
    document, number = fronts[index]
    documents = {'mykad_front': document}
    passed = True
    for other, group in enumerate(groups):
        if other != index:
            back = evaluate_mykad_back(group)
            documents['mykad_back'] = back
            back_labels = {'KETUA PENGARAH', 'PENDAFTARAN NEGARA', 'JABATAN PENDAFTARAN NEGARA', 'TOUCH N GO'}
            passed = passed and back.passed and bool(back_labels.intersection(back.matched_keywords))
    name = extract_document_name(groups[index])
    if not passed:
        reason += ' The other card could not be independently established as a MyKad back.'
    return name, number, documents, passed, reason
