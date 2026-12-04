# Hardware requirements

Every number here was measured on the development machine: **2 x86-64 CPU cores, no GPU, SQLite, one worker process**
(Linux, Python 3.13). Raw results: `evaluations/results/benchmarks.json` and `evaluations/results/latest.json`.
Reproduce with `python -m evaluations.benchmarks.throughput --suite all`. Nothing below is extrapolated unless it says so.

## Measured

| Scenario | Result |
|---|---|
| 100 files (5 photographs, 95 text documents) | ingest 0.8 s; processing 26.4 s (3.8 files/s); comprehensive analysis 1.2 s; peak RSS 684 MB |
| 1,000 files (50 photographs, 950 text documents) | ingest 7.8 s (128 files/s); processing 271 s (3.7 files/s); comprehensive analysis 23 s; search median 6 ms; DB 73 MB; peak RSS 703 MB; 0 failed jobs |
| 10,000 text documents (no photographs), 85,091 passages | ingest 74 s (135 files/s); processing 284 s (35 files/s); comprehensive analysis 180 s; search median 57 ms (5.5 s for the first query, which builds the index); DB 782 MB; peak RSS 1.6 GB; 0 failed jobs |
| One 300-page text PDF | 2.8 s (106 pages/s) |
| One 60-minute video (320x240 test pattern, tone audio) | 112 s (32x real time); 400 sampled frames (frame cap), 223 keyframes; marked *requires review* because sampling fell below 1 fps |
| 8 concurrent sessions, 200 search/assistant requests, 300-document case | 45 requests/s, 0 errors; search median 91 ms, p95 203 ms (max 1.9 s on the first, index-building request); assistant median 159 ms |
| Fictional demonstration case (90 items: 50 photographs, 30 documents and records, 5 audio, 5 video; 2 are exact duplicates) | ingest + processing 211 s; comprehensive analysis 8.6 s; peak RSS 985 MB |

Per-item medians from the demonstration case: photograph 4.8 s, document 0.01 s, audio clip 0.5 s, video clip 1.0 s.
Per-model medians: scene-text OCR (full image plus tiles) 4.3 s per image; object detection 0.3 s per image; speech to text 0.34 s per segment.

**Photographs dominate.** OCR over a full image plus overlapping 2x tiles is the single largest cost on CPU. A case of
1,000 photographs is, by the per-item figure above, on the order of 1.3 hours on this machine with one worker
(an extrapolation from the 49-photograph measurement, not a measurement).

### Large corpus
The 10,000-item run used **text documents only**. A 10,000-item case with photographs was not run; from the per-photograph
cost it would be dominated by OCR and take many hours on this machine. The first attempt at this benchmark exposed a quadratic
loop in the timeline step (it had not finished after 15 minutes); that was fixed and the figures above are from the re-run.
The benchmark documents are generated from templates, so the analysis reported 6,219 contradiction candidates - a
property of the test data, and a reminder that review workload, not compute, is the practical limit on a corpus of near-duplicate text.
The search index is held in memory per case and rebuilt when the case changes; at 85,000 passages that rebuild took about 5 s.

## Not measured
* Any GPU configuration. GPU execution providers are not wired in; the ONNX models would need `onnxruntime-gpu` and testing.
* More than one worker process at a time, and PostgreSQL under load (functional tests pass on PostgreSQL 16; no benchmark was run against it).
* Real photographs at camera resolution (the synthetic images are 1280x960), real video content, real speech.
* A local language model. None was run; its requirements below are the published sizes of common models, not measurements.

## Recommendations

These are engineering judgement based on the measurements above, not validated configurations.

| Profile | Suggested | Basis |
|---|---|---|
| Evaluation / demonstration | 4 cores, 8 GB RAM, 20 GB disk | the demo case peaked under 1 GB RSS per process; API + worker + database + browser fit comfortably |
| Small unit (a few investigators, cases of hundreds of items) | 8+ cores, 16-32 GB RAM, SSD sized at 3x expected evidence volume, 2-4 workers | each worker holds its own models (~1 GB); workers scale processing roughly linearly until cores run out (expected, not measured) |
| With a local language model | add a GPU with 8-24 GB VRAM, or expect slow CPU inference | typical 7-8B-parameter models quantised to 4 bits need about 5-6 GB; unmeasured here |

Storage: originals are stored once (content-addressed), plus derived artifacts (thumbnails, keyframes, extracted audio).
In the 1,000-file run the database (73 MB) was larger than the vault (42 MB) because the files were small text documents; for
photo- and video-heavy cases the vault dominates. Backups are roughly the size of vault plus database.

Network: none required after installation. Bind the stack to a private interface and put TLS in front of it.
