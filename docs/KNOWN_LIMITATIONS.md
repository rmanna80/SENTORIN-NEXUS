# Known limitations

This is a research prototype. It has not been validated for operational use, has had no independent
security assessment, and makes no compliance claim (including CJIS). Read this before relying on anything it reports.

## Not verified in the development environment

| Item | State |
|---|---|
| Docker images and `docker-compose.yml` | Built and run end to end in CI on every push since 0.7.0 (`scripts/deploy_test.sh`). **Never deployed anywhere that persists**, never run behind TLS, never run for longer than a test |
| TLS / reverse proxy (`Caddyfile`) | Written, not exercised |
| GPU execution | Not available; every measurement is CPU-only (2 cores) |
| Local language model (Ollama) | Client, guard rails and verification tested against an **HTTP stub only**. No real model was ever run. Generated-answer quality is unknown |
| `faster-whisper` provider | Code path present, never executed (model download blocked) |
| ClamAV scanning | The scanner is in the Docker image **without a signature database**, so uploads there are accepted with a warning and not scanned. No scan has ever been run against a real signature set |
| Multi-worker operation on PostgreSQL | Job claiming is an atomic compare-and-set UPDATE (unit-tested for double-claim). The deployment test runs two workers, but only on two small files; a full case has only been run with one worker at a time |
| 10,000-file and long-video scale | See `docs/deployment/hardware.md` for exactly what was and was not measured |
| Browsers other than Chrome | Not tested |

## Analysis engines

### Seen on real public data (0.7.0, `docs/REAL_DATA.md`)

* **Contradictions in real e-mail were all false** (4 of 4): a table of figures inside a message reads as statements that disagree about a quantity. Treat contradiction findings drawn from messages containing tables or lists of numbers with suspicion.
* **OCR is slow**: about 12 seconds per scanned receipt on two CPU cores. A shop name was read correctly on 30 of 40 receipts, a date on 38, a total on 40.
* **Tables with no header row, or whose header is a row of numbers, are not read as tables** (their text is still searchable). Column headings must be in English. Amounts written `10.000,00` are not parsed.
* **"Amounts just below a limit" no longer reports a repeated identical figure** unless a case document states the limit. Someone keeping payments under a threshold with the same figure each time would not be reported against a round number.
* **More than three unusual values in a column are reported once**, citing the five furthest. The others are not individually listed.
* **The fixes were written after seeing these particular files.** Expect the next real ledger or mailbox to expose more.

### Records, e-mail and the identifier index (added in 0.5.0)

* **Column meanings are guessed from column names.** A column called `x7` is ignored; a column called `date` holding something else is dropped only if most values fail to parse. The *Records & Ledgers* screen shows how each column was read: check it.
* **The record checks use fixed thresholds** chosen on two fictional cases written by the same author as the checks. They will miss patterns that fall outside them (three payments under a limit instead of four; calls two hours before a payment) and can report ordinary business (a fixed monthly fee just under a round number).
* **Tables inside PDFs** are read when the PDF has a text layer. An unruled table is recognised only if it has a header line of at least three short labels followed by rows containing numbers or dates, and columns separated by clear white space; one such table per page. Cells that wrap onto a second line, columns that touch, two tables side by side, and headers in two rows will be read wrongly or not at all. **Scanned statements (images of tables) are not read as tables.** Tested on generated PDFs only, never on a real bank statement.
* **Background uploads** survive moving between screens, not closing or reloading the browser tab, signing out, or the session expiring: files not yet sent are then listed as not sent and must be chosen again. There is no resume of a partly sent file and no pause.
* **Leads & Tasks** has no notifications, reminders or workload view, and a task can only be assigned to a member of the case.
* **The disclosure package** is built in a file beside the vault and needs that much free disk space; `NEXUS_DISCLOSURE_MAX_BYTES` (50 GB default) caps it. Each original is read into memory whole, one at a time. The largest package ever built in a test is a few megabytes. It contains originals and records, not the derived artifacts (previews, transcripts, OCR text). It is not redacted: whoever receives it sees everything in the case. It is not a legal disclosure format for any jurisdiction.
* **The briefing's reading order** counts how many findings rest on each item. An item the analysis could not read well (a poor scan, a noisy recording) will be near the bottom or under "nothing cites yet" however important it is.
* **A person's statement is not compared with records.** "I never called her" next to a call log showing the calls is not reported. Statements are compared only with other statements.
* **E-mail** is recognised only as plain text beginning with From/To/Date/Subject lines. `.eml` attachments, `.mbox`, `.pst`, HTML mail and threading across files are not handled. Quoted text is recognised by `>` prefixes and "On ... wrote:" lines only.
* **Telephone numbers** are matched in North American and simple local formats; numbers written with spaces only, or international formats, may be missed. Two different people can share a number: the index lists text, it does not resolve identity.
* **Messages** are read from CSV and spreadsheet exports with recognisable column names only; no real phone-extraction report has been tried, PDF and HTML extraction reports are not read as messages, attachments and group-chat membership are not modelled, and times are not converted between time zones.
* **Redaction** finds only the exact details a person entered; it does not recognise nicknames or descriptions, does not look inside pictures, recordings or scans (those are withheld), releases Word and Excel content as text only, and applies to the disclosure package, not to reports. A person must read a redacted copy before release.
* **Names of people** (listed by default; `NEXUS_PERSON_INDEX=false` leaves them out) are found by pattern, not by a trained model: people introduced without a title, a role label (Victim, Suspect, Witness, ...), a speech verb, an e-mail header or a person-type column are missed; different spellings of one name are separate entries; two people with the same name are one entry. On the second-source corpus (`python -m evaluations.run_corpus`, 10 fictional cases) the index first listed 33 of 56 full names. Role labels were then added and CSV files with a title line were fixed, and it listed 56 of 56 (surnames 91 of 102; 51 of 52 listed names belong to someone in the ground truth). A different seed (25 cases) gave 128 of 128, but it uses the same templates, so both figures come from material the fixes were written against: they are a regression baseline, not an accuracy claim. Real reports name people in more ways than one generator does. Names that appear only in scanned pages were not counted.
* **The identifier index is computed on each request** from stored passages. It was measured on a 2,000-passage case only.
* **Excluding text areas from photo matching** depends on OCR having found the text. Text the OCR missed can still cause a false same-scene candidate.

* **Object detection** - YOLOX-tiny, 80 COCO categories, chosen because it runs on a CPU. It does not know weapons other than
  knife/scissors, documents, tools, drugs, licence plates or anything forensic. On the synthetic set only 2 images contain real
  objects, so its recall figure is from n=2 and it produced one false label on a blurred image. Treat labels as hints.
* **OCR** - printed Latin text. Handwriting is not recognised (it is reported unreadable, not guessed). The 100% label recall on the
  synthetic set reflects rendered fonts on clean backgrounds and is an upper bound.
* **Speech to text** - Whisper tiny.en: English only, the smallest model. Measured on synthetic espeak-ng speech; real interviews,
  accents, crosstalk and noise will be materially worse. No speaker diarisation. Every segment stays unverified until a person corrects it.
* **Contradiction detection** - compares *slots* (times, dates, counts, colours, amounts, negation) between sentences with similar
  wording. A conflict expressed in different words ("left before midnight" vs "was still there at 1 am") is missed - this is the one
  ground-truth miss, by design. It also cannot tell that two statements describe different events with similar wording.
  The wording gate (cosine >= 0.5 and token Jaccard >= 0.6) was tightened to remove false positives such as "locked the front office
  door at 18:00" vs "locked the rear dock door at 21:15". A measured consequence: "the alarm panel showed the rear door opened at 21:12"
  vs "I saw the rear door opened at 21:55" (Jaccard 0.43) is **no longer flagged**. No threshold separates those two cases; the
  thresholds were also chosen on the same synthetic case they are evaluated on, so expect them to need revisiting on other material.
* **Source dependency** - textual only: identical sentences, a stated reference to another item, or a byte-identical copy.
  Paraphrased copying and witnesses who conferred are invisible to it and are counted as independent. Items are grouped
  when a chain of links connects them, which can under-count independent sources. Written records only (not transcripts or text in images).
* **Case replay** - exact for evidence, findings, theories and questions. Timeline events, contradictions, anomalies and graph
  links are rebuilt on each analysis and keep no history, so a replay does not show them. Reviews made before version 0.3.0 did not
  record the earlier classification, so a replay of those shows the present label.
* **What-if** - recalculates from recorded citations and passages; the detectors are not re-run, so it shows what would be lost, not
  what new finding might appear. "Distrust this time" covers timeline, time/date conflicts and timestamp anomalies only.
* **Hypothesis matrix** - "supports" and "contradicts" are lexical relations from the per-claim review, with the same blind spots as
  search (no paraphrase). It shows no totals on purpose; it cannot tell you which theory is right.
* **Timeline intervals** - derived from the precision of the source text (hour, day, month) in the assumed time zone.
* **Search and the assistant** - lexical (BM25 plus hashed character n-grams). No semantic embedding model: synonyms and paraphrases are not matched.
  Without a language model the assistant returns quoted passages and structured lookups; it does not synthesise.
* **Cross-image comparison** - ORB features and RANSAC; finds the same scene or object under modest viewpoint change. Fails on
  textureless scenes, large viewpoint changes and heavy blur. Shared-marking detection depends on OCR having read the marking.
* **Image manipulation** - error-level analysis is offered as a visualisation only and never produces a finding; there is no validated tamper detector.
* **Timeline** - explicit dates and times only. Relative expressions are listed, not placed. Time zones are assumed from configuration when absent.
* **Anomalies** - rule-based and simple robust statistics over what was extracted; extraction errors propagate.
* **Video** - sampled frames and scene-change keyframes; no tracking, no action recognition, long videos are sampled sparsely.
* **File types** - no email (.eml/.msg/.pst), no mobile extractions, no CAD/RMS formats, no archives (rejected), no spreadsheets beyond CSV/XLSX basics.

### ARGUS interview records (added in 0.9.6, `docs/ARGUS_LINK.md`)
* The record is the interviewer's account. Its digest shows it is unchanged since ARGUS wrote it, not who wrote it or
  that the session happened as described. The case reference is a routing label, not a credential.
* Spoken answers are not transcribed; only answers chosen on screen are listed. Session times are the interviewing
  computer's clock.
* Prompts and notes are read like any document, so a relative expression in a prompt ("this morning") can appear
  among the timeline's unplaced mentions.
* Tested with one record written by ARGUS 0.2.0 from a simulated interview, on one computer. Not tested with a real
  interview or across a network.

## Evaluation

All figures come from **one fictional case** (90 items) authored alongside the detectors. Sample sizes are small
(6 contradictions, 4 required image pairs, 11 document pairs for source dependency, 10 retrieval queries, 5 audio clips). They demonstrate that the pipeline works
end to end and catch regressions; they are **not** estimates of field accuracy. No calibrated confidence exists anywhere in the system.

## Security

* No independent penetration test or code audit.
* Rate limiting is in-process: with several API processes each has its own counters.
* No per-file sandbox for parsers (Pillow, PyMuPDF, ffmpeg, Tesseract run in the worker process); isolation is container-level only.
* No PostgreSQL row-level security; case isolation is enforced in the application layer.
* Vault key rotation and re-encryption of pre-key objects are not implemented.
* Audit and custody logs are tamper-*evident*, not tamper-proof: a database superuser can disable triggers and rewrite a chain consistently. Signed checkpoints (key outside the database) expose that for everything before the newest checkpoint; events after it, and deletion of the newest checkpoints, still rely on an externally kept copy of the newest checkpoint.
* The web app's session is an HttpOnly cookie, so an XSS flaw could act within the open page but could not copy the session out (CSP mitigates the first). Sign-out ends every session of that user, not only the current one; there is no per-device session list yet.
* SSO/OIDC, hardware keys and per-case key separation are not implemented.

* With SQLite, loading a large batch while a worker is running can fail with "database is locked" (seen when loading the
  demo case next to a running worker). Load first, then start the worker, or use PostgreSQL.

## Product gaps

Evidence deletion and retention policies · case export/import between installations · notifications ·
real-time collaboration · redaction tooling · mobile layout · localisation · accessibility audit (not performed).
