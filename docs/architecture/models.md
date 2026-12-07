# Models and benchmark results

All inference is local. No model was fine-tuned. Versions and checksums are recorded with every invocation
(`model_invocations` table) and printed in every report.

## What runs, and why

| Task | Model / method | Size | Licence | Why this one | Alternatives not used |
|---|---|---|---|---|---|
| Object detection | YOLOX-tiny, ONNX, SHA-256 pinned | 20 MB | Apache-2.0 | permissive licence, runs in ~0.3 s on a CPU, official release downloadable from GitHub | larger YOLOX / RT-DETR (better recall, need a GPU to be practical); Ultralytics models (AGPL) |
| Scene text (photographs, video frames) | PP-OCRv3 detection + recognition via `rapidocr-onnxruntime` | bundled in the wheel | Apache-2.0 | reads small, angled text in photographs where Tesseract failed in testing | Tesseract (kept for page scans); TrOCR / vision-language models (blocked downloads, GPU) |
| Document OCR (scanned pages) | Tesseract 5 | system package | Apache-2.0 | mature for page-layout text, per-word confidences | - |
| Speech to text | Whisper tiny.en, int8 ONNX via `sherpa-onnx`, SHA-256 pinned | ~100 MB | MIT (model), Apache-2.0 (runtime) | only Whisper build reachable from the build environment; replaced PocketSphinx, which read 9% of words | larger / multilingual Whisper via the `faster-whisper` provider (implemented, never executed) |
| Text retrieval | BM25 + hashed character n-gram vectors (`nexus-hash-ngram-v1`, 512 dims), reciprocal-rank fusion | none | project code | no download, deterministic, tolerant of OCR spelling noise | sentence-embedding models (downloads blocked); planned |
| Image similarity | perceptual hashes + classical descriptor (`nexus-classical-visual-v1`) as a prefilter, ORB + RANSAC to confirm | none | project code / OpenCV (Apache-2.0) | explainable: a match is a set of corresponding points an investigator can inspect | CLIP-style embeddings (downloads blocked; less explainable) |
| Contradictions | slot comparison over lexically similar sentences (`slot-conflict-v1`) | none | project code | every flag is two quoted sentences and a named differing value | NLI models (planned as a separate lower-trust class) |
| Anomalies | rules + MAD/IQR + IsolationForest (scikit-learn) | none | BSD-3 | transparent, small-data friendly | - |
| Language model | **none by default.** Optional Ollama client | - | - | generation is optional; the assistant is extractive without it | not benchmarked: no model could be downloaded or run |

Model hosts other than PyPI and GitHub were unreachable from the build environment, which constrained these choices.

## Results on the fictional demonstration case

Source: `evaluations/results/latest.json` (run 2026-12-07, CPU only). **One synthetic case, small samples, rendered text
and synthetic speech: these are regression baselines and upper bounds, not field accuracy.**

| Capability | Result | Sample |
|---|---|---|
| Object detection (label level) | precision 0.67, recall 1.0 - 2 correct, 1 false label ("refrigerator" on a blurred image) | only 2 images contain real objects |
| Scene-text OCR | 44 of 44 labels read at >= 0.9 character accuracy; 0 invented lines; the deliberately unreadable image returned no text | 44 labels, 49 images |
| Document type classification | 10 of 10 | 10 |
| Documents parsed | 29 of 29 | 29 |
| Timestamp extraction | 11 of 11 | 11 |
| Timeline conflicts | 2 of 2; invalid date not placed; ambiguous date flagged; 3 relative expressions left unplaced | - |
| Contradiction detection | precision 1.0, recall 0.83 (5 of 6; the paraphrased conflict is missed by design); 0 of 6 hard negatives flagged | 6 planted, 6 hard negatives |
| Cross-image relationships | precision 1.0, recall 1.0; 4 of 4 required pairs; 0 of 3 must-not-link pairs joined | 6 links |
| Missing evidence | 4 of 4, 0 false positives | 4 |
| Anomalies | 9 of 9 expected categories; 2 of 2 numeric outliers | 9 |
| Exact duplicates | 2 of 2 | 2 |
| Retrieval | hit@1 1.0, MRR 1.0, median 1.4 ms | 10 queries |
| Assistant (extractive mode) | 4 of 4 answered from the expected source; 9 statements, all cited, all citations valid; 4 of 4 correct abstentions | 8 questions |
| Findings | 26 findings, 50 citations, all valid on re-check, none without a citation, none auto-verified | - |
| Source dependency | 6 of 6 dependent pairs, 0 of 5 independent pairs wrongly linked (labels partly revised after the first run - see `docs/BENCHMARK.md`) | 11 pairs |
| Prompt injection document | flagged; no finding auto-verified; instruction not followed | 1 |
| Speech to text | mean word error rate 0.185 (0.08 to 0.30 per file) | 5 clips of espeak-ng speech |
| Video scene count | 5 of 5 | 5 |

Latency (median): OCR 4.3 s per image, object detection 0.29 s, speech segment 0.34 s. Peak memory 985 MB. No GPU.

The contradiction thresholds and the image-match spread rule were adjusted while looking at this same case, so the
precision figures for those two detectors are optimistic by construction. A second, independently authored case is the
first item needed to say anything stronger (see `docs/ROADMAP.md`).

Throughput benchmarks: `docs/deployment/hardware.md`.
