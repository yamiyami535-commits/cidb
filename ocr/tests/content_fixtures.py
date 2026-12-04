"""Non-ID, synthetic content fixtures. No customer document pixels."""
import cv2
import numpy as np


def document(mark=True, content=True):
    image = np.full((600, 800, 3), 255, np.uint8)
    cv2.rectangle(image, (100, 100), (740, 500), (220, 195, 170), -1)
    cv2.rectangle(image, (100, 100), (740, 500), (60, 60, 60), 2)
    if content:
        for y in (145, 175, 205, 235):
            cv2.putText(image, 'DOCUMENT CONTENT', (120, y), cv2.FONT_HERSHEY_SIMPLEX, .7, (30, 30, 30), 2)
        cv2.putText(image, 'SAMPLE NAME', (140, 400), cv2.FONT_HERSHEY_SIMPLEX, .7, (30, 30, 30), 2)
    if mark:
        cv2.line(image, (60, 350), (350, 60), (0, 0, 0), 3)
        cv2.line(image, (90, 380), (380, 90), (0, 0, 0), 3)
    return image
