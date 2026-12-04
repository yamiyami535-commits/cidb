"""One bounded recognition retry on a supported back-card crop, never approval."""
from time import monotonic
import cv2

from .document_content import document_regions
from .verifier import evaluate_mykad_back
from .diagnostics import current
from .config import settings


def retry_mykad_back(image, lines, original, recognize):
    if original.passed or original.score == 0:
        return original
    observer=current.get()
    reason='No single supported document crop was available; original recognition outcome retained.'
    result=original
    retry_lines=[]
    try:
        h,w=image.shape[:2]
        scale=min(1.,1000/max(h,w))
        view=cv2.resize(image,(round(w*scale),round(h*scale))) if scale<1 else image
        deadline=monotonic()+2
        def check():
            if monotonic()>deadline:
                raise TimeoutError('Document crop localisation deadline exceeded.')
        regions,_=document_regions(view,cv2.cvtColor(view,cv2.COLOR_BGR2GRAY),check)
        if len(regions)==1:
            x,y,cw,ch=cv2.boundingRect(regions[0])
            x1,y1=max(0,int(x/scale)-8),max(0,int(y/scale)-8)
            x2,y2=min(w,int((x+cw)/scale)+8),min(h,int((y+ch)/scale)+8)
            # Avoid repeating an effectively full-page or tiny inference.
            if min(x2-x1,y2-y1)>=100 and (x2-x1)*(y2-y1)<.85*w*h:
                retry_lines=recognize(image[y1:y2,x1:x2].copy())
                supported=[line for line in retry_lines if line.confidence >= settings.min_ocr_confidence]
                candidate=evaluate_mykad_back(list(lines)+supported)
                if candidate.passed and candidate.matched_keywords:
                    result=candidate
                    reason='Back-card recognition confirmed by one supported-crop retry with the same OCR engine and unchanged score requirement.'
                else:
                    reason='One supported-crop retry did not supply sufficient document evidence; original outcome retained.'
    except Exception as error:
        reason=f'Back-card retry was unavailable ({type(error).__name__}); original recognition outcome retained.'
    if observer is not None:
        observer.additional_checks['back_recognition_retry']={
            'state':'passed' if result.passed else 'uncertain','reason':reason,
            'evidence':[{'text':line.text,'confidence':float(line.confidence)} for line in retry_lines]}
    return result
