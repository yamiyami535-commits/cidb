# Experimental external customer-signature evidence

The `opencv_crossout` backend now runs `opencv-external-signature-v4` alongside
`opencv-crossout-v6`. They share paper-background evidence for edge-touching
documents while retaining separate content-crossing and exclusion checks.
PaddleOCR models, NRIC extraction, receiving routes, response schemas, database
operations and RPA delivery are unchanged. The December 3 layout/recognition
changes are described in [OCR_LAYOUT_PROFILE.md](OCR_LAYOUT_PROFILE.md).

**December 4: automatic approval is enabled at the user's request** when all
mandatory checks pass. The v6/v4 detection algorithms are unchanged. Readiness
requires completed inspection and supported document exclusions on every page;
one confident external signature on any page suffices. Missing optional clean
references or embedded-signature identification do not themselves block approval.
Unknown evidence remains `MANUAL_REVIEW`; confirmed missing requirements and
processing errors retain the existing rejection/error mechanisms.

`approval_ready` now reflects inspection/exclusion readiness, not an experimental
release hold. Successful API results use `verified=true`, `status=VERIFIED` on all
routes. The testing page displays the actual readiness value. Historical release
hold results below describe earlier runs, not current policy. Printed cursive or
facsimiles outside an ID may still resemble pen marks; enabling approval does not
improve that unchanged detector limitation or authenticate the signer's identity.

## What runs

1. Existing cross-out inspection finishes on every supplied page with its
   existing timeout. Signature processing has its own bounded timeout and never
   modifies those results or original pixels.
2. Optional clean, tightly cropped ID references are located using ORB features and
   RANSAC homography. Alignment needs distributed inliers and plausible geometry.
   Each surface is also searched separately so repeated copies do not defeat
   feature matching. No fixed page position, card count of two, form template or
   `TANDA TANGAN PEMOHON` wording is required.
3. Entire matched IDs are excluded from customer-signature evidence. Without a
   matching clean ID image, a paper-separated rectangular surface can supply a
   conservative exclusion: plausible aspect ratio, rectangularity, minimum area,
   supported paper background and an expanded boundary uncertainty band are
   required. All large objects are excluded. Unsupported objects make coverage uncertain.
   Ink touching these exclusions is not cut into an artificial external candidate.
4. Confirmed cross-out strokes and nearby strong parallel partners bound an
   excluded annotation band. An uncertain partner is never upgraded to a
   confirmed cross-out. Unrelated uncertain rules do not erase external signatures.
5. Remaining connected ink components are inspected for signature-like stroke
   structure. Aligned printed text and straight closed frames (including complex
   hatching inside them) cannot provide affirmative signature evidence.
   Simple, tiny, noisy or ambiguous marks stay uncertain. Shape tests
   are evidence thresholds, not requirements for how a customer must sign.
6. Embedded reference patches are compared against actual aligned pixels. An
   expected location alone is not reported as a visible embedded signature.

There is no signature-name matching, personal signature template or claim of
authenticity. The supplied two-blue-block illustration describes the external
location only and is not used as a matching template. Standalone signature files
from Downloads were not used as templates or signed-submission test evidence.

`app/signature_layout.py` implements this relational guidance. It partitions
external search space around all excluded IDs, identifies optional text-row/rule
field hints, and supplies context around detected ink. These areas never affect
the signature decision. There is no OCR keyword requirement, fixed form layout,
signature silhouette match or additional PaddleOCR inference. A text/rule hint
means a possible form field; it does not claim to read the applicant label.

The testing page distinguishes layout guidance from clean ID reference matching.
Grey polygons mark document exclusions, dashed teal boxes indicate search
context, and separate candidate boxes show ink evidence. Other search areas and
their reasons are available in a collapsed detail list. These are additions only
inside existing opt-in diagnostics; ordinary API response schemas are unchanged.

## Reference assets and local configuration

No production reference library is bundled or auto-generated from submissions.
The observed missing-library message came from an empty default
`SIGNATURE_REFERENCE_MANIFEST_PATH`; no `ocr/.env` was present in this checkout.
The previous release required a clean-ID match even for obvious external ink.
The supplied blue-block illustration cannot populate that library: it has no
real ID features or embedded signature patches.

In v2, layout guidance is always active and needs no asset configuration. External
candidate evidence can be established using supported document exclusions;
missing optional clean ID references leave embedded-signature identity uncertain.
An explicitly configured but broken library still blocks affirmative customer
signature evidence. An absent library is not a failed visual-service startup.

Prepare reviewed, unmarked reference images for each supported ID version and
passport layout. Crop to the ID itself, preserve printed graphics and embedded
signatures, and use appropriately cleared/non-customer sample assets. Do not use
a marked submission as its own production reference. No model weights, training
dataset or new Python dependency is required.

Suggested package:

```text
signature-reference-library/
  manifest.json
  references/
    mykad-front-clean.png
    mykad-back-clean.png
    passport-clean.png
```

Copy `deploy/signature-references.example.json` as a starting structure, then
replace the filenames, SHA-256 values, release identifier and reference-local
embedded-signature rectangles. The example's zero hashes and rectangles are
illustrative and must not be used as real asset metadata. Multiple versions may
share a `kind` (`mykad_front`, `mykad_back`, `passport`). All files must stay
inside the package and pass checksum verification. Embedded-signature annotations
are optional for every kind, including MyKad backs; omit `embedded_signatures`
or use `[]` when no patch is needed. Their presence is never a verification
condition. For optional annotations, use normalized `[x1/width,y1/height,x2/width,y2/height]`
coordinates on that particular clean reference; these are transformed onto the
submission, not treated as fixed page coordinates.

Compute each image's hash with PowerShell:

```powershell
(Get-FileHash -LiteralPath 'C:\references\mykad-back-clean.png' -Algorithm SHA256).Hash.ToLower()
```

For layout guidance without clean ID references, set `VISUAL_BACKEND=opencv_crossout`
and leave `SIGNATURE_REFERENCE_MANIFEST_PATH` empty. Approval remains held.
When a reviewed clean ID package is available, set in `ocr/.env`, preserving
other settings, and restart OCR:

```dotenv
VISUAL_BACKEND=opencv_crossout
SIGNATURE_REFERENCE_MANIFEST_PATH=C:/references/signature-reference-library/manifest.json
SIGNATURE_TIMEOUT_SECONDS=10
```

This manifest is separate from `VISUAL_MANIFEST_PATH`, which remains for the
existing ONNX backend. Invalid signature assets leave cross-out detection
available and signature origin uncertain. Assets load once per service instance.
Reference limits (64 entries, fewer than 8 matched instances per page), candidate
limits, low resolution and timeouts never silently turn incomplete coverage into
approval. Existing API/PDF page limits remain unchanged.

## Testing commands

```powershell
# Synthetic unit/endpoint regressions; no private ID pixels in the suite.
.\.venv-visual\Scripts\python.exe -m unittest discover -s tests -q

# Actual local visual inspection, no PaddleOCR or DB/RPA side effects.
.\.venv-visual\Scripts\python.exe -m tools.profile_signatures --page 'C:\samples\front.png' --page 'C:\samples\back.png'
.\.venv-visual\Scripts\python.exe -m tools.profile_signatures --page 'C:\samples\combined.png' --references 'C:\references\manifest.json'

# Full existing Python endpoint, including real PaddleOCR.
.\.venv\Scripts\python.exe -m tools.profile_verification --front 'C:\samples\front.png' --back 'C:\samples\back.png'
.\.venv\Scripts\python.exe -m tools.profile_verification --pdf 'C:\samples\submission.pdf'
```

## Historical release-readiness investigation: v3 (2026-12-02)

**This release is NOT approval-ready.** `VisualValidationService._inspect_cross_out`
returns `VisualResult(..., approval_ready=False)`. The existing
`apply_document_validation` release gate then returns `MANUAL_REVIEW`, even when
both mandatory visual candidates are PRESENT. Configuring references does not
remove this hold. Missing optional embedded-signature identification is not the
reason for the supplied response's final status.

The library is still unconfigured because no reviewed production package for
the tested older MyKad was supplied. This checkout has no `ocr/.env`; the setting
defaults to empty. The isolated sample round-trip library is a different sample
ID version and must not be silently configured as production coverage.

Clean ID references serve two separate purposes: reliable alignment/exclusion
where geometry is insufficient, and positive identification of an embedded
printed signature by aligned patch comparison. They are **not required to ignore
all ink inside an already supported ID boundary**. The supplied illustration
continues to guide relational search only; its pixels are not a matching template.

New findings and corrections:

- A pale second ID could escape the colour-only surface detector, allowing its
  printed mark to become an external candidate. Closed pale outlines are now
  conservatively excluded. Unresolved outlines remain UNCERTAIN: geometry alone
  cannot distinguish a pale ID from a boxed form field. A signature in such a box
  therefore also requires reference/manual resolution, not automatic approval.
- Regular decorative stars could exceed the contour-complexity threshold. A
  regular geometric-outline filter now withholds affirmative signature evidence.
- One PRESENT signature on either page now satisfies signature aggregation when
  other pages are fully inspected with supported exclusions, even if they contain
  ambiguous extra ink. Errors, inspection limits and unresolved document coverage
  still block the aggregate. There is no requirement for every page to be signed.

Validation results (real cases and synthetic cases are distinct):

| Case | Source | Result |
| --- | --- | --- |
| Latest two-page PDF | Actual submitted `ic-front-sohyoke.pdf` | Cross-out PRESENT on both pages; external signature ABSENT/PRESENT; approval held |
| Earlier front/back with no external mark | Actual local PNGs | External signature ABSENT on both; embedded director mark does not count |
| Combined sample IDs with clean sample references | Local sample/reference round trip | Two matches, embedded signature PRESENT, external signature ABSENT |
| Above/below/beside, 90-degree rotation, two cards together | Synthetic | External candidates detected without fixed coordinates |
| Printed text, rules, hatching, frames, decorative star | Synthetic | No affirmative signature |
| Pale second card with an embedded mark | Synthetic | Mark excluded; unresolved layout remains UNCERTAIN |
| Cursive printed word / printed signature facsimile | Synthetic adversarial | **Can still produce PRESENT candidates; overall approval held** |
| Thin mark rotated 17 degrees and rescaled | Synthetic | Boundary supported, shape evidence insufficient: UNCERTAIN |

The current real PDF replay uses the existing PDF renderer and visual service,
without repeating unchanged PaddleOCR: 960 ms visual wall time, of which signature
inspection was 365.32 ms. These are local replay timings, not full OCR latency.
All 143 Python regressions and the portal HTTP/browser compatibility checks passed.
The adversarial cursive/facsimile test verifies
the approval hold, **not** reliable printed-vs-handwritten classification.
Cross-out outputs still match the saved real-page baseline exactly; seven frozen
cross-out/content/OCR/extraction/API/verifier files remain unchanged.

Before approval readiness can be reconsidered:

1. Resolve/contain printed-cursive and decorative false positives using evaluated
   evidence; do not globally lower shape thresholds. A printed facsimile can be
   pixel-identical to scanned handwriting, so image-only evidence cannot prove
   physical origin. Unsupported cases must remain manual review.
2. Obtain reviewed boundary/reference coverage for the MyKad versions and passport
   layouts intended for release, including pale, white and borderless documents.
   Current MyKad samples do not establish passport or all-layout support.
3. Build a separately labelled held-out evaluation set of signed and unsigned
   submissions: embedded-only signatures, form text/rules, stamps/logos, different
   signature styles/positions, combined/separate cards, rotations, low contrast,
   compression and signatures near document edges. Do not tune on the holdout.
4. Record false-positive, missed-signature and manual-review rates by document
   version/layout against agreed acceptance limits. Passing synthetic unit tests
   and one actual positive submission is not that evaluation.
5. Review those results and the supported release scope before changing the
   internal approval gate. Retain all mandatory, error and incomplete-page checks.

Relevant functions: `OpenCVSignatureDetector.detect`,
`signature_layout.unresolved_outlines`, `signature_layout.framed_graphic`,
`SignatureReferences.locate` / `embedded_comparison`,
`VisualValidationService._inspect_cross_out`, `apply_document_validation`.

## Previous v2 validation (2026-12-02)

The actual Downloads file `ic-front-sohyoke.pdf` was rendered by the existing
PDF endpoint and replayed with real PaddleOCR, without DB/RPA calls:

- Both pages: cross-out PRESENT. Every cross-out candidate matches the saved
  pre-change baseline exactly, including states, geometry, metrics and reasons.
- Page 1: external signature ABSENT. Page 2: one external signature-like
  candidate PRESENT at the supplied lower-right mark. Both card surfaces were
  excluded; the director's printed signature inside the back card did not count.
- Clean-ID image references remain NOT CONFIGURED; embedded identity remains
  UNCERTAIN. No test/submission was promoted into a production reference library.
- Overall `MANUAL_REVIEW`, `verified=false`, approval hold unchanged.
- One full request measured 51,536 ms: PaddleOCR 50,025.87 ms, signature
  inspection 227.79 ms, cross-out candidates 257.18 ms, document content
  382.36 ms. Startup was 12,109.71 ms separately. This run overlapped local
  regression work and is not a performance comparison; OCR was not changed.

The original front/back PNGs without an external signature were also replayed:
both external signatures ABSENT, including the back with its embedded signature.
The combined unmarked sample was replayed against the existing isolated sample
reference library: two IDs matched, embedded signature PRESENT, external signature
ABSENT. This is a sample/reference round trip, not an older-MyKad production library.

All 138 Python tests passed, including synthetic position/rotation/card-count,
labels/underlines, printed text, framed hatching, tiny marks, unknown geometry,
bad references, embedded signatures, cross-out annotation exclusion, aggregation
and release-hold tests. Portal HTTP/browser tests passed, including search-area
presentation, unchanged cross-out overlays, and zero testing DB writes/callbacks.
Seven frozen cross-out/content/OCR/extraction/API/verifier files retained their
pre-task SHA-256 hashes. Synthetic positives are separate from the actual PDF
replay; neither establishes signature authenticity or production accuracy.

## Historical v1 validation (2026-12-01)

The actual Downloads files `Screenshot 2026-07-22 112936.png` and
`Screenshot 2026-07-22 112948.png` were replayed through the existing endpoint:

- Cross-out PRESENT on both pages; the existing one-front/two-back accepted
  stroke evidence is unchanged.
- Spaced name and NRIC unchanged; raw OCR fingerprint matches the prior replay.
- Signature UNCERTAIN with no matching reference library configured. The
  embedded director's signature did not become affirmative customer evidence.
- Total processing 25,709 ms; signature processing 46.27 ms; real PaddleOCR
  24,860.22 ms. Timings vary; this is not a broader performance guarantee.
- Overall `MANUAL_REVIEW`, `verified=false`.

An isolated, ignored local sample library was also made from `ic-front.jpg`
and `ic-back.png` solely to test image matching. `Untitled Design (2).png`
contains those sample cards together. It yielded two matched IDs, embedded
signature PRESENT and no accepted external signature; the initial replay found
ABSENT. Signature processing was about 309 ms, with reference initialization
outside that stage. This is sample/reference round-trip evidence, not proof of
matching the older MyKad version or a genuine signed customer submission. It
was not configured in the service's `.env` or promoted to a production library.

Synthetic tests exercise external marks above/below/beside cards, rotation,
repeated cards, embedded marks, unknown second cards, labels/underlines,
cross-out bands, touching/inside marks, tiny marks, missing/bad references,
blank embedded regions, multi-page aggregation, errors and the release hold.
Portal browser tests check separate signature evidence visibility, cross-out
overlay compatibility, and withheld approval. HTTP tests retain zero test-page
DB writes/RPA callbacks and the existing production callback contract.
Final verification: 133 Python tests passed, plus the isolated portal HTTP and
headless-browser suite. The five frozen cross-out/OCR/extraction files retained
their pre-task SHA-256 hashes.

## Remaining validation and limitations

The current PDF supplies one actual external-mark case, not a representative
labelled evaluation set. A clean reference for this older MyKad version remains
unavailable. Obtain reviewed clean references and broader signed/unsigned
samples before considering release of the approval hold. The illustration is
layout guidance, not a labelled positive signature sample.

Image processing cannot reliably distinguish every handwritten mark from a
printed facsimile or decorative graphic outside the ID. Disconnected, faint,
very small, crowded or simple signatures may remain uncertain. White/unknown
document boundaries and signature-only pages without established ID coverage
also remain uncertain. Conservative boundary padding may exclude a legitimate
mark very close to a card. Geometry does not identify an ID version or guarantee
that every pale/white object has been found. Passport support needs appropriate
boundary/reference evidence and validation;
it has not been established by these MyKad tests. No evidence here authenticates
the person who signed.

Implementation: `app/signature_detection.py`, `app/signature_layout.py`, `app/signature_references.py`,
integration in `app/visual_validation.py` and `app/diagnostics.py`, release hold
in `app/visual_types.py` and `app/document_validation.py`, and presentation in
`public/assets/ocr-testing.js`. Cross-out, OCR, and identity extraction files were
checked byte-for-byte against their pre-task hashes.
