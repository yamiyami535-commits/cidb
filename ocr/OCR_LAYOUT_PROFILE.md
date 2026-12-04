# OCR layout spacing and performance diagnostics

## December 4: automatic approval enabled

At the user's explicit request, the experimental release restriction is removed.
`VisualValidationService._inspect_cross_out` now sets readiness after complete
inspection with supported ID exclusion coverage. Candidate geometry, cross-out
and signature detectors, name/number extraction and Paddle settings are unchanged.
`apply_document_validation` explicitly sets both `verified=true` and
`status=VERIFIED` on success. The one-page/image/form default success status and
the two-page PDF's unconditional status downgrade were corrected. Diagnostic
release/readiness messages and portal text now reflect the actual result.

Remaining approval gates:

| Gate | Failure behaviour |
| --- | --- |
| Existing upload type, size, PDF limits and decodability | Existing request error; no approval |
| Image quality, document recognition and single-page card layout | Existing rejection/manual-review result; no visual bypass |
| Readable OCR and extracted name plus NRIC/passport number | Missing identity cannot approve; existing extraction stays unchanged |
| Average OCR confidence where the route already requires it | Existing threshold remains; no new threshold on other routes |
| Cross-out and external customer signature | Both aggregate states must be PRESENT; absent rejects, uncertain requires review, errors fail |
| All pages inspected, including complete signature inspection and supported ID exclusions | Missing coverage or an unresolved boundary on any page prevents approval, even with a PRESENT signature elsewhere |
| Detector availability, deadlines and valid configured references | Errors/incomplete coverage cannot be hidden by another page's positive evidence |

CIDB wording, embedded-signature presence/identification and an absent optional
reference library are not mandatory. A configured invalid reference library
still prevents supported signature coverage. A confident signature on any page
suffices; fully inspected extra ambiguous ink does not veto it when boundaries
are supported. No fixed signature coordinates or new shape rules were introduced.

Validation:

- Real `IC COPY .pdf`: **VERIFIED, verified=true**, expected full name matched,
  front/back recognition 6/7, two document regions and both visual checks PRESENT.
  25,119 ms total, 23,581 ms Paddle. Raw OCR fingerprint matches the previous run.
- **163 Python tests passed** (18.688 seconds), including the all-route status
  checks and independent coverage/inspection gates. Positive evidence with
  incomplete metadata cannot approve; missing/uncertain/error cases remain closed.
- Portal HTTP/browser tests passed for verified and withheld outcomes, all five
  uploads, diagnostics, authentication, zero testing writes/callbacks and the
  existing three-field RPA contract. All replays use local test services only.

Known limitation retained explicitly in synthetic tests: printed cursive or an
external facsimile may produce PRESENT evidence and now qualify when the other
checks pass. Approval is not handwriting authentication. These synthetic cases
remain distinct from the real submitted PDF validation. The earlier dated
release-hold results below are historical, not the current approval policy.

## December 3: single-page MyKad interpretation and optional embedded annotations

The supplied `IC COPY .pdf` is one page with two cards and an external signature.
Paddle's document-orientation stage returned a 180-degree page while its textline
stage corrected each recognised line. The raw enumeration was consequently
backwards relative to the cards; selecting the next item after the NRIC returned
header noise as the name. The old one-page MyKad branch also labelled this input
as a cancellation form and did not independently recognise its back card.

`app/mykad_page.py` now groups the existing recognition polygons within supported
card regions in the *matching Paddle preprocessor output*, not the original
upload's coordinate system. Textline orientation establishes reading direction
per card. The existing name and NRIC extractors then operate on the unique front;
a second region needs independent back evidence. Missing boundaries, ambiguous
fronts, unknown second regions or inconsistent text orientation remain manual
review. The original page still supplies all visual evidence. There is no extra
Paddle inference, fixed split, positional front/back assumption, name dictionary,
or change to cross-out/customer-signature thresholds.

Embedded-signature annotations are optional for every reference kind. Clean
references still undergo checksum, geometry and alignment validation. The
OpenCV testing-page check is informational: embedded signatures need not exist
or be identified. All marks inside supported document exclusions remain
ineligible; the optional ONNX policy now likewise rejects any candidate that
intersects a detected document, even without embedded-patch annotations.
The OpenCV release hold remains unchanged.

Local validation (original user-provided files; no persisted uploads or RPA calls):

| Input | Result | Processing |
| --- | --- | --- |
| `IC COPY .pdf`, one page | Expected full name matched; front/back scores 6/7; two card regions; cross-out and external signature PRESENT; MANUAL_REVIEW, verified=false | 27,070 ms total; 25,786 ms Paddle; 496 ms OCR layout; 429 ms cross-out/content; 156 ms signature |
| `ic-front-rowan.pdf`, two pages | Expected name matched; front/back scores 8/11; aggregate cross-out and external signature PRESENT; front cross-out still uncertain; MANUAL_REVIEW, verified=false | 39,923 ms total; 38,211 ms Paddle |
| Earlier unsigned front/back PNGs | Visual-only replay: customer signature ABSENT on both, including the back with a printed internal signature; approval_ready=false | 692 ms |

Timings are individual local runs, not a controlled speed comparison. Synthetic
regressions separately cover stacked/side-by-side and reversed card layouts,
180-degree orientation, filtered detection rows, external text exclusion,
ambiguous/missing layout evidence, missing signatures, single inference and
whole-page visual inspection. Full suite: **162 tests passed** (18.423 seconds).
Portal HTTP/browser checks also passed: all five upload modes, diagnostics,
mobile layout, zero test database writes/callbacks and the existing RPA contract.

The cancellation-form route and existing two-page/separate-image paths remain
unchanged. Select **MyKad PDF (one or two pages)** for combined card scans.
More than two pages remains outside the existing PDF input limit. Small,
overlapping or poorly bounded cards and mixed/uncertain text orientation may
still require manual review. Printed handwriting-like content outside IDs is
still a limitation of the experimental signature detector; this work does not
establish approval readiness.

## December 3: layout generalisation (cross-out v6 / signature v4)

The three submitted PDF cases revealed distinct problems; no pass thresholds or
automatic-approval gate were relaxed.

- `document_localization.paper_background` retains the existing uniform-rim test
  and adds agreement between uniform bright patches on opposing page edges.
  This handles cards touching the sides without assuming the full rim is paper.
  One white edge or conflicting backgrounds cannot establish paper support.
- `document_content.document_regions` evaluates bounded morphology scales and
  small-hole sealing for security patterns. Concave surface proposals can be
  repaired only to a supported quadrilateral with the existing dense-support
  requirement. Unknown edges are never replaced with the whole page.
- Content inspection samples beyond the actual erased stroke band, then searches
  the original eight pixels of independent context. Previously thick strokes
  could erase most of that fixed neighbourhood. Interior/content thresholds and
  exclusion of stroke pixels remain mandatory.
- Fragment consolidation proposes scale-aware short-gap unions but still measures
  contrast, support and gaps on original pixels; parallel tracks remain separate.
- `verifier._keyword_result` matches whole known phrases despite missing/added
  spaces. No fuzzy spelling or score reductions: `KETUAPENGARAH` still scores 3,
  below the back-side requirement of 4. CIDB text supplies no document score.
- `document_retry.retry_mykad_back` performs at most one retry, only after an
  insufficient nonzero back-recognition score and a single supported crop. It
  uses the existing preprocessing and PaddleOCR instance/models. Tiny/full-page
  crops, absent anchors, passed documents and ambiguous multiple regions are not
  retried. An unsuccessful retry retains the original failure. Only document
  recognition consumes retry text; identity extraction and original OCR lines
  are unchanged. Retry evidence appears in existing opt-in diagnostics.
  Additional retry text must meet the configured OCR confidence minimum before
  contributing recognition keywords; repeated phrases do not add duplicate score.
- `ocr_layout.spaced_name` also handles partially spaced names. It preserves
  letters and every existing space, adding only stable image-supported gaps.
  Numbers, MRZ and punctuation are excluded; there is no name dictionary.

The bounded retry adds one OCR inference on affected submissions; it is not a
latency optimisation. Its inference/layout time is included in the existing
timing fields. No new model, dependency, external API or persistence is added.

Current synthetic coverage includes edge-touching/rotated cards, unknown paper,
sparse concave graphics, original-pixel stroke support, partially spaced names,
keyword boundaries, retry limits/errors, signature negatives and the release hold.
Real-document measurements are recorded separately below. Prior v5 measurements
and byte-comparison claims later in this file are historical, not v6 guarantees.

### Actual local PDF replays (2026-12-03)

All three PDFs ran through the existing `/api/verify-mykad-pdf` endpoint with real
PaddleOCR, without DB writes or RPA callbacks. No private images were added to tests.

| Submission | Document / visual result | Processing time |
| --- | --- | --- |
| `ic-front-rowan.pdf` | Both document sides pass; one boundary per page. Front cross-out remains UNCERTAIN; back cross-out and external signature PRESENT. Expected name confirmed. | 48.73 s total; 46.39 s Paddle; 0.40 s signature |
| `ic-front-awanita.pdf` | Back score changes from insufficient evidence to 7 after the single crop retry. Cross-outs on both pages and external signature PRESENT. Expected name confirmed. | Final replay 70.15 s total; 67.95 s Paddle including retry; 0.28 s signature |
| `ic-front-sohyoke.pdf` | Both document sides and visual checks pass. Name becomes `SOH YOKE TENG` using actual aligned pixels; raw OCR fingerprint unchanged. No retry needed. | 45.99 s total; 44.36 s Paddle; 0.29 s signature |

Every result remains `MANUAL_REVIEW`, `verified=false` under the existing release
hold. These are individual local measurements, not a speed comparison. The final
Azwanita replay overlapped regression tests; an earlier replay measured 57.02 s.
The crop retry increases work, and PaddleOCR remains the dominant cost.

The unsigned original front/back PNGs still yield external signature ABSENT,
including the back with its director signature. Synthetic regression cases cover
printed frames/hatching, decorative graphics, pale IDs, missing signatures and
the known cursive/facsimile ambiguity. No evidence here establishes production
false-positive rates. Rowan's front strokes and unsupported layouts remain review
cases; printed cursive/facsimile signature candidates still prevent release readiness.

Portal HTTP/browser checks passed (authentication, upload modes, evidence display,
zero test-page DB writes/RPA callbacks, existing result-delivery contract). One
50 ms ONNX timeout test raced during concurrent Paddle work. The final isolated
run passed all 152 tests in 18.0 seconds, without changing the inference deadline
or weakening that test. `git diff --check` also passed.

The raw PaddleOCR text and confidence remain unchanged. Optional `name_text`
metadata is generated from `rec_polys` in the matching
`doc_preprocessor_res.output_img` coordinate system. Per-line orientation is
mapped through detection polygons because recognition can filter some lines.
Unknown orientation, missing pixels, invalid polygons, unresolved touching/broken glyphs,
ambiguous gaps or low confidence leave the original text unchanged.

For a merged Latin name, spacing requires one visible glyph run per recognized
letter and clearly larger inter-word gaps over a unique stable interval of
contrast thresholds. A single Otsu threshold merged blurred glyphs on the actual
scan; isolated accidental character counts do not establish spacing. No dictionary, customer-provided
name or hardcoded expected name is used. Only `extract_name_value` consumes this
metadata, after checking that removing spaces preserves the recognized letters.
NRIC/passport extraction still receives the original text. Thus the old saved
`SOHYOKETENG` text alone cannot establish `SOH YOKE TENG`; the original aligned
pixels are necessary. Automated fixtures use synthetic text; the local v5 replay
below also exercised the actual aligned MyKad crop.

## Timings

Opt-in diagnostics include high-resolution, request-scoped `timings_ms`:

- `ocr_preprocessing`: existing resizing, contrast, denoising and sharpening.
- `paddleocr_inference`: consuming the real PaddleOCR prediction generator,
  including orientation, unwarping, detection and recognition as configured.
- `ocr_layout`: result parsing and optional pixel-supported name spacing.
- `cross_out_candidates`: OpenCV stroke geometry, filtering and consolidation.
- `document_content`: document boundary and content-crossing validation.
- `evidence_previews`: cached original-image previews, encoded once per page.
- `evidence_formatting`: constructing opt-in diagnostics.
- `response_images`: the unchanged service watermark/response-image generation.
- `other`: remaining request time (decoding, quality/document checks, extraction
  and orchestration). HTTP transfer and startup are outside processing time.

The portal displays stage times with the result. Missing stage keys mean that
stage was not run, not zero processing cost. Early document/quality/identity
failures still stop verification. No asynchronous delivery, models, OCR image
size/quality settings, database code or RPA paths are changed by instrumentation.

## Local profile

From `ocr/`, using the existing PaddleOCR environment and `httpx` for the local
FastAPI TestClient:

```powershell
.\.venv\Scripts\python.exe -m tools.profile_verification --repeat 2
.\.venv\Scripts\python.exe -m tools.profile_verification --front 'C:\samples\front.png' --back 'C:\samples\back.png'
.\.venv\Scripts\python.exe -m tools.profile_verification --front 'C:\samples\front.png' --back 'C:\samples\back.png' --repeat 2 --no-mkldnn --cpu-threads 10
```

The first command uses generated synthetic illustrations. The second accepts
actual local image files. Both run the existing Python endpoint locally with
explicit OpenCV validation. They print timing/status aggregates, not recognized
identity data, make no database or RPA calls, and do not retain uploads. Startup
is reported separately from request processing. Existing models are used; this
tool does not reduce accuracy settings for a faster benchmark.
It also reports CPU time/effective cores, individual model-stage times, boundary
counts, candidate outcomes, and a raw-text fingerprint for comparisons. Model
instrumentation is confined to this local tool, not production prediction.

## Actual MyKad validation, 2026-11-30 (v5)

The exact files were located in Downloads: `Screenshot 2026-07-22 112936.png`
(609x374) and `Screenshot 2026-07-22 112948.png` (574x401). They were passed to the
existing `/api/verify-document` endpoint with real PaddleOCR, without mocked OCR.
Private identity images/results are not checked into the test suite.

Confirmed boundary failure: on the front, the largest old Canny contour covered
38.6% of the page but its rectangle covered 78.8%, so rectangularity failed the
existing 85% requirement. On the back, the largest contour covered only 3.7%
of the page, below the existing 12% area requirement. Annotated edges and pale
scan boundaries therefore could not define a card. Surface proposals now find
one supported region on each page while retaining these geometry thresholds
and the separate independent-content requirement.

The actual aligned name crop had only six occupied-column groups for eleven
recognized letters at the original threshold (102). Stable lower-contrast
segmentations preserve all eleven letters and the two visible word gaps. The
returned name now has the expected spacing; raw OCR text and NRIC are unchanged.

Runtime: Windows, Intel i7-10850H (6 physical/12 logical cores), PaddlePaddle
3.1.1, PaddleOCR 3.7.0, PaddleX 3.7.2. Models remain PP-OCRv6-medium detection and
recognition, UVDoc, and both existing orientation models. All stages and input
resolution remain enabled. Initialization is once per process, not per page.

| Measurement, two pages | Original supplied v4 | v5 first request | v5 warm request |
|---|---:|---:|---:|
| PaddleOCR inference, ms | 51154.37 | 26112.84 | 25965.59 |
| OCR layout, ms | 56.09 | 108.51 | 108.10 |
| Cross-out candidates, ms | 351.07 | 347.55 | 443.38 |
| Document content, ms | 22.85 | 216.23 | 93.81 |
| Total processing, ms | 51658.60 | 26879.30 | 26684.70 |

Startup was 6446.33 ms, outside request timing. A fresh unaccelerated replay
measured 56.31s cold / 52.09s warm for inference alone, confirming the reported
bottleneck rather than a one-time model download. The v5 warm inference stages:
document orientation 37.29ms, unwarping 4750.77ms, text detection 10896.96ms,
line orientation 116.37ms, text recognition 9934.37ms (remaining inference time
is pipeline overhead).

The cause was blanket `enable_mkldnn=False`, forcing unaccelerated CPU kernels.
The current pinned runtime completed repeated oneDNN requests without the
historical PIR failure. Defaults now use `OCR_ENABLE_MKLDNN=true` and
`OCR_CPU_THREADS=6`; no library upgrade, precision reduction or model replacement
was needed. Texts and polygons matched the baseline exactly; maximum confidence
drift was 0.000014. Raw recognition fingerprints matched across repeated endpoint
runs. This is evidence for these samples, not a universal accuracy guarantee.

Two-thread unaccelerated inference did not help (60.06/61.82s per pair).
Accelerated 2-thread and 6-thread runs were similar (about 25-28s); constraining
OpenMP to 2 threads worsened inference to about 59-60s and was not adopted.
Accelerated requests consumed about 8.2-8.5 effective cores versus about 2-3.4
in the unaccelerated profile: the SDK's math-thread setting is not a process-wide
CPU quota. Plan deployment concurrency accordingly. Runtime errors still fail
closed; no automatic retry/fallback is introduced. The explicit false setting
remains available for a deployment with incompatible CPU kernels.

Detection: one confirmed stroke on the front, two on the back, with one region
on each page. Remaining candidates stay uncertain and off the primary overlay.
Both requests remain `MANUAL_REVIEW`, `verified=false`; signature checks remain
not implemented. Two available unmarked sample-card images and unmarked artwork
crops from these same pages produced zero accepted cross-outs. Crops are derived
negative tests, not separate original unmarked scans. Synthetic regressions also
cover pale boundaries, annotation branches, blank cards, margins, wording alone,
frames, chevrons and repeated diagonal hatching.

Limitations: a printed diagonal indistinguishable from an added line can still
fool appearance heuristics; this is not origin/authenticity detection. Unknown
surroundings and ambiguous name spacing remain unconfirmed. A broader labelled
evaluation is still needed. Runtime remains about 27s per pair on this machine;
the speedup does not make OCR instantaneous.

A historical response containing only `processing_ms=53234` cannot be broken
down retrospectively. Its previews were replaced with `[image shown separately]`,
so neither its exact inference duration nor real-image accuracy can be replayed
without the original images. Synthetic timing is not real-document validation.

## Measured local synthetic run (v4)

Real PaddleOCR inference on two synthetic illustrations, existing cached models
and unchanged recognition settings; no mocked inference in this benchmark:

| Stage | Milliseconds |
|---|---:|
| PaddleOCR inference | 53526.12 |
| OCR preprocessing | 29.38 |
| OCR layout/spacing | 38.12 |
| Cross-out candidates | 153.31 |
| Document content | 38.97 |
| Original previews | 12.13 |
| Response images | 30.98 |
| Diagnostic formatting | 0.17 |
| Other | 39.02 |
| Total processing | 53868.2 |

Startup was 5466.56 ms, separate from request time. The request remained
`MANUAL_REVIEW`, `verified=false`, with two pages inspected. Two earlier local
synthetic runs took 46.56 and 48.84 seconds, also dominated by inference.
These results identify the local bottleneck; they do not establish the breakdown
or detection accuracy of the user's historical real-document request.
