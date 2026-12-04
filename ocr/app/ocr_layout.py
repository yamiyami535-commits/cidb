"""Optional name spacing from aligned OCR pixels; never rewrite raw OCR text."""
from dataclasses import dataclass
import re

import cv2
import numpy as np


@dataclass
class OCRLine:
    text: str
    confidence: float
    name_text: str | None = None


def spaced_name(text, crop):
    # No dictionary/token guesses and no changes to numbers, MRZ or punctuation.
    if not re.fullmatch(r"[A-Za-z]+(?: +[A-Za-z]+)*",text) or not 6 <= len(text.replace(' ','')) <= 50 or crop is None or min(crop.shape[:2]) < 8:
        return None
    existing=set()
    count=0
    for word in text.split():
        count+=len(word)
        existing.add(count)
    existing.discard(count)
    text=text.replace(' ','')
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    otsu, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)
    if not ink.any() or np.mean(ink > 0) > .5:
        return None
    # A single threshold joins blurred adjacent letters or splits faint glyphs.
    # Require character alignment AND stable word gaps across contrast levels.
    # This uses only this OCR polygon's pixels; never a name dictionary.
    dark = float(np.percentile(gray[ink > 0], 10))
    levels = np.linspace(dark, otsu, 29)
    votes = []
    for level in levels:
        binary = (gray <= level).astype(np.uint8)
        _, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
        keep = ((stats[:, cv2.CC_STAT_AREA] >= max(3, crop.shape[0]*.15)) &
                (stats[:, cv2.CC_STAT_HEIGHT] >= crop.shape[0]*.35))
        keep[0] = False
        occupied = np.any(keep[labels], axis=0)
        boundaries = np.flatnonzero(np.diff(np.r_[False, occupied, False]))
        starts, ends = boundaries[::2], boundaries[1::2]
        if len(starts) != len(text):
            votes.append(None)
            continue
        gaps = starts[1:]-ends[:-1]
        ordinary = float(np.median(gaps[gaps <= np.median(gaps)]))
        glyph_height = float(np.median(stats[keep, cv2.CC_STAT_HEIGHT]))
        splits = tuple((np.flatnonzero(gaps >= max(ordinary*2.5, glyph_height*.28, 4)) + 1).tolist())
        votes.append(splits)
    # Prefer the unique longest stable interval, not an isolated threshold that
    # happens to produce the expected character count through broken glyphs.
    spans = {}
    previous, run = None, 0
    for vote in votes:
        run = run+1 if vote is not None and vote == previous else 1
        if vote is not None:
            spans[vote] = max(spans.get(vote, 0), run)
        previous = vote
    if not spans:
        return None
    best = max(spans.values())
    winners = [split for split, count in spans.items() if count == best]
    if best < 3 or len(winners) != 1 or not 1 <= len(winners[0]) <= 5:
        return None
    splits = winners[0]
    # Never remove or relocate spaces already recognised by PaddleOCR.
    if not existing.issubset(splits):
        return None
    pieces = np.split(np.array(list(text)), splits)
    return " ".join("".join(piece) for piece in pieces)


def aligned_crop(image, polygon):
    points = np.asarray(polygon, np.float32)
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8 or
            points.shape != (4, 2) or not np.isfinite(points).all()):
        return None
    h, w = image.shape[:2]
    if np.any(points < 0) or np.any(points[:, 0] >= w) or np.any(points[:, 1] >= h):
        return None
    if not cv2.isContourConvex(points) or cv2.contourArea(points) < 20:
        return None
    width = int(round(max(np.linalg.norm(points[1]-points[0]), np.linalg.norm(points[2]-points[3]))))
    height = int(round(max(np.linalg.norm(points[3]-points[0]), np.linalg.norm(points[2]-points[1]))))
    if not (8 <= height <= 300 and 8 <= width <= 2000):
        return None
    target = np.float32([[0, 0], [width-1, 0], [width-1, height-1], [0, height-1]])
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(points, target), (width, height))


def read_lines(payload):
    texts, scores = payload.get("rec_texts", []), payload.get("rec_scores", [])
    polygons = payload.get("rec_polys", [])
    texts = [] if texts is None else texts
    scores = [] if scores is None else scores
    polygons = [] if polygons is None else polygons
    preprocessor = payload.get("doc_preprocessor_res", {})
    # Paddle polygons refer to this output, which may be rotated/unwarped.
    # Do not silently substitute the original upload's coordinate system.
    image = preprocessor.get("output_img") if hasattr(preprocessor, "get") else None
    angles = payload.get('textline_orientation_angles')
    detected = payload.get('dt_polys')
    lines = []
    for index, raw in enumerate(texts):
        text = str(raw).strip()
        if not text:
            continue
        score = float(scores[index]) if index < len(scores) else 0.
        name_text = None
        if score >= .9 and re.fullmatch(r"[A-Za-z]+(?: +[A-Za-z]+)*", text) and 6 <= len(text.replace(' ','')) <= 50 and index < len(polygons):
            try:
                angle = None
                # Paddle's angles index detection polygons, which can include
                # lines subsequently removed by recognition confidence filtering.
                if detected is not None and angles is not None and len(detected) == len(angles):
                    matches = [i for i, polygon in enumerate(detected)
                               if np.array_equal(np.asarray(polygon), np.asarray(polygons[index]))]
                    if len(matches) == 1:
                        angle = angles[matches[0]]
                elif angles is not None and len(angles) == len(polygons) == len(texts):
                    angle = angles[index]
                crop = aligned_crop(image, polygons[index])
                if crop is not None and angle in (0, 1):
                    # PaddleX uses 0=upright, 1=180-degree rotation, not degrees.
                    if angle == 1:
                        crop = cv2.rotate(crop, cv2.ROTATE_180)
                    name_text = spaced_name(text, crop)
            except (ValueError, TypeError, cv2.error):
                pass  # Optional layout evidence never corrupts raw recognition.
        lines.append(OCRLine(text, score, name_text))
    return lines
