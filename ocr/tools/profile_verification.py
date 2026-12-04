"""Local-only API profiling; no DB/RPA calls or retained uploads/identity output.

From ocr/: python -m tools.profile_verification [--front image --back image]
Without paths uses synthetic illustrations, explicitly NOT real-ID validation.
Requires the existing OCR runtime plus httpx for FastAPI's local TestClient.
"""
import argparse
import json
import os
import hashlib
from collections import Counter
from pathlib import Path
from time import perf_counter, process_time

import cv2
import numpy as np


def instrument_models(engine, measurements):
    """Profiling only: observe the pinned SDK without replacing inference."""
    class TimedModel:
        def __init__(self, model, name):
            self.model, self.name = model, name

        def __getattr__(self, name):
            return getattr(self.model, name)

        def __call__(self, *args, **kwargs):
            start = perf_counter()
            try:
                yield from self.model(*args, **kwargs)
            finally:
                measurements[self.name] = measurements.get(self.name, 0.) + (perf_counter()-start)*1000

    pipeline = engine.paddlex_pipeline._pipeline
    for name in ('text_det_model', 'text_rec_model', 'textline_orientation_model'):
        setattr(pipeline, name, TimedModel(getattr(pipeline, name), name))
    preprocessor = pipeline.doc_preprocessor_pipeline._pipeline
    for name in ('doc_ori_classify_model', 'doc_unwarping_model'):
        setattr(preprocessor, name, TimedModel(getattr(preprocessor, name), name))


def synthetic(back=False):
    image = np.full((600, 1000, 3), 255, np.uint8)
    cv2.rectangle(image, (100, 100), (900, 550), (225, 210, 195), -1)
    cv2.rectangle(image, (100, 100), (900, 550), (70, 70, 70), 2)
    texts = (['KETUA PENGARAH', 'PENDAFTARAN NEGARA', 'MALAYSIA'] if back else
             ['MALAYSIA', 'KAD PENGENALAN', 'MyKad', '900101-10-1234', 'SAMPLE CUSTOMER', '12 JALAN TEST'])
    for index, text in enumerate(texts):
        cv2.putText(image, text, (150, 150+index*60), cv2.FONT_HERSHEY_SIMPLEX, 1, (20,20,20), 2)
    cv2.line(image, (60,350), (350,60), (0,0,0),3)
    cv2.line(image, (90,380), (380,90), (0,0,0),3)
    return cv2.imencode('.png', image)[1].tobytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--front', type=Path)
    parser.add_argument('--back', type=Path)
    parser.add_argument('--pdf', type=Path, help='Replay the existing MyKad PDF endpoint.')
    parser.add_argument('--expected-name', help='Optional local assertion; the identity value is not printed.')
    parser.add_argument('--repeat', type=int, choices=range(1, 4), default=1)
    parser.add_argument('--mkldnn', action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument('--cpu-threads', type=int, choices=range(1, 65))
    args = parser.parse_args()
    if args.pdf and (args.front or args.back):
        parser.error('Use --pdf or --front/--back, not both.')
    if bool(args.front) != bool(args.back):
        parser.error('Supply both --front and --back, or neither for synthetic inputs.')
    front = args.front.read_bytes() if args.front else synthetic()
    back = args.back.read_bytes() if args.back else synthetic(True)
    if args.mkldnn is not None:
        os.environ['OCR_ENABLE_MKLDNN'] = str(args.mkldnn).lower()
    if args.cpu_threads is not None:
        os.environ['OCR_CPU_THREADS'] = str(args.cpu_threads)
    started = perf_counter()
    from app import main as api
    from app.config import Settings
    from app.visual_validation import VisualValidationService
    from fastapi.testclient import TestClient
    startup = (perf_counter()-started)*1000
    stages = {}
    instrument_models(api.ocr_service.engine, stages)
    api.visual_service = VisualValidationService(Settings(visual_backend='opencv_crossout'))
    with TestClient(api.app) as client:
        for run in range(args.repeat):
            start = perf_counter()
            cpu_start = process_time()
            stages.clear()
            response = client.post('/api/verify-mykad-pdf' if args.pdf else '/api/verify-document', data={'document_type':'mykad'},
                files={'document_pdf':('document.pdf',args.pdf.read_bytes(),'application/pdf')} if args.pdf else
                      {'mykad_front':('front.png',front,'image/png'), 'mykad_back':('back.png',back,'image/png')},
                headers={'X-OCR-Diagnostics':'1', 'X-API-Key':api.settings.api_key})
            body = response.json()
            diagnostic = body.get('diagnostics', {})
            wall_ms = (perf_counter()-start)*1000
            cpu_ms = (process_time()-cpu_start)*1000
            pages = diagnostic.get('pages', [])
            # Fingerprint raw recognition for repeat/runtime comparisons without
            # printing identity text or retaining images/responses.
            texts = [[line['text'] for line in page.get('ocr_lines', [])] for page in pages]
            print(json.dumps({'source':'provided PDF' if args.pdf else 'provided images' if args.front else 'synthetic images; not real-document validation',
                              'run':run+1, 'startup_ms':round(startup,2),
                              'request_wall_ms':round(wall_ms,2),
                              'cpu_ms':round(cpu_ms,2), 'effective_cpu_cores':round(cpu_ms/max(wall_ms,1),2),
                              'mkldnn':api.settings.ocr_enable_mkldnn, 'cpu_threads':api.settings.ocr_cpu_threads,
                              'model_stages_ms':{key:round(value,2) for key,value in stages.items()},
                              'raw_text_fingerprint':hashlib.sha256(json.dumps(texts).encode()).hexdigest(),
                              'name_spacing_used':any(line.get('layout_name_text') == body.get('extracted_name') for page in pages for line in page.get('ocr_lines', [])),
                              'expected_name_matches':body.get('extracted_name') == args.expected_name if args.expected_name else None,
                              'document_checks':{key:{'passed':value['passed'],'score':value['score']} for key,value in (body.get('documents') or {}).items()},
                              'back_retry':diagnostic.get('checks',{}).get('back_recognition_retry',{}).get('state'),
                              'cross_out':diagnostic.get('checks', {}).get('cross_out', {}).get('state'),
                              'customer_signature':diagnostic.get('checks', {}).get('customer_signature', {}).get('state'),
                              'pages':[{'detections':dict(Counter(d['state'] for d in page.get('detections', []))),
                                        'displayed':sum(bool(d.get('display')) for d in page.get('detections', [])),
                                        'boundary':page.get('cross_out_reasons', [])[:2]} for page in pages],
                              'signature_pages':[{'state':page.get('customer_signature'), 'embedded':page.get('embedded_signature'),
                                                  'layout':page.get('signature_layout'),
                                                  'candidates':sum(d['label']=='customer_signature' and d['state']=='present' for d in page.get('detections',[]))} for page in pages],
                              'processing_ms':diagnostic.get('processing_ms'),
                              'timings_ms':diagnostic.get('timings_ms'),
                              'status':body.get('status'), 'verified':body.get('verified'),
                              'pages_checked':diagnostic.get('pages_checked')}, indent=2), flush=True)


if __name__ == '__main__':
    main()
