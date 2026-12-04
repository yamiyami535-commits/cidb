"""Read-only local visual replay; no OCR/DB/RPA calls or retained uploads.

python -m tools.profile_signatures --page front.png --page back.png [--references manifest.json]
Real negative pages do not validate positive signature accuracy. This tool never
constructs references from submissions or enables automatic approval.
"""
import argparse
import json
from time import perf_counter
from pathlib import Path

import cv2
import numpy as np

from app.config import Settings
from app.diagnostics import Diagnostics, current
from app.visual_validation import VisualValidationService


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    inputs=parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--page',type=Path,action='append')
    inputs.add_argument('--pdf',type=Path,help='Render using the existing PDF input implementation.')
    parser.add_argument('--references',type=Path)
    args=parser.parse_args()
    if args.pdf:
        from app.pdf_input import render_pdf_pages
        data=render_pdf_pages(args.pdf.read_bytes())
    else:
        data=[path.read_bytes() for path in args.page]
    images=[cv2.imdecode(np.frombuffer(item,np.uint8),cv2.IMREAD_COLOR) for item in data]
    if any(image is None for image in images):
        parser.error('Unreadable input image.')
    service=VisualValidationService(Settings(visual_backend='opencv_crossout',
        signature_reference_manifest_path=str(args.references.resolve()) if args.references else ''))
    observer=Diagnostics()
    token=current.set(observer)
    start=perf_counter()
    try:
        result=service.inspect(images)
        print(json.dumps({'cross_out':result.cross_out.value,'signature':result.signature.value,
            'approval_ready':result.approval_ready,'pages_checked':result.pages_checked,
            'wall_ms':round((perf_counter()-start)*1000,2),
            'timings_ms':{key:round(value,2) for key,value in observer.timings.items()},
            'pages':[{'cross_out':p['cross_out'],'signature':p['customer_signature'],
                'embedded':p['embedded_signature'],'reference_state':p['reference_state'],
                'matched_cards':sum(r.get('source')=='reference' for r in p.get('signature_document_regions',[])),
                'geometry_exclusions':sum(r.get('source')=='geometry' for r in p.get('signature_document_regions',[])),
                'layout':p.get('signature_layout',{}),
                'search_areas':len(p.get('signature_areas',[])),
                'signature_candidates':sum(d['label']=='customer_signature' for d in p.get('detections',[])),
                'reasons':p.get('signature_reasons',[])} for p in observer.pages]},indent=2))
    finally:
        current.reset(token)


if __name__=='__main__':
    main()
