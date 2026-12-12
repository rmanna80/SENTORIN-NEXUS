# Investigator guide

NEXUS organises a case's evidence and points you at things worth checking. It never decides what
happened, who is responsible, or whether someone is telling the truth. Everything it produces is
either a quotation from your evidence, a measurement, or a clearly labelled candidate for you to verify.

## Finding your way around

* The menu on the left is grouped: **Case** (overview and findings), **Evidence**, **Analysis**, **Reasoning**, **Records**.
* Under the top bar every screen says what it is for. **How to use this page** opens three short notes: what you should get from
  the screen, how to use it, and what it cannot tell you.
* The **Case Overview** shows four stages - add evidence, run the analysis, review findings, report - with the next one marked,
  and a short list of what needs your attention.
* **Technical detail** (top right) shows file fingerprints, analysis methods and model versions. Leave it off unless you need them.
* **Dark** switches the appearance. Both switches are remembered on your computer only.
* The side panel (**Sources & assistant**, right edge) opens by itself when you click a citation.

## Reading the labels

| Label | Meaning |
|---|---|
| Verified observation / Investigator-verified | A person with review rights confirmed it |
| Reported statement | Someone said or wrote it; shown as written; not checked for truth |
| Extracted metadata | Read from a file (EXIF, container). Describes the file or device clock, not necessarily the event |
| Computed result | A measurement or detector output (OCR text, object label, hash, outlier test) |
| Possible connection | A candidate link, e.g. two photographs that look alike. Not proof |
| AI-generated hypothesis | A suggestion or model-written sentence. Not a fact |
| Contradicted claim | Two sources differ. The system does not say which is right |
| Unknown / inconclusive | The system could not determine it and says so |

Colours: **green** = verified or completed, **amber** = unresolved or unverified, **red** = failed, quarantined or broken integrity.
There are no confidence percentages: the engines do not produce calibrated probabilities. Detector and OCR "scores" are raw engine values.

## 1. Create a case and add evidence

*Cases → New case.* Only members can see a case; add colleagues under *Case Overview → Assigned investigators*.

*Evidence Vault → Upload.* Record who acquired the items, when, from where and how - this starts the chain of custody.
On upload every file is identified by content (not by its name), hashed (SHA-256), stored unmodified and queued for local analysis.

| State | Meaning |
|---|---|
| Uploaded → Processing → Analyzing | Queued or being analysed locally |
| Completed | Analysed with no caveats |
| Requires review | Analysed, with a caveat you must read (OCR-read pages, machine transcript, unexamined regions, extension mismatch…) |
| Failed | Could not be analysed; **not covered by any analysis** until fixed |
| Quarantined | Rejected (unsupported, malformed or unsafe content). Stored but never opened or served |

A byte-identical second upload is recorded as an exact duplicate and analysed through its original.

## 2. Examine an image

Open an item from the vault. The examination workspace shows the **original pixels**; coordinates are original pixel coordinates.

* Zoom (wheel), pan (drag), *Fit*, *1:1*.
* Brightness, contrast, grayscale, invert: view-only adjustments.
* Server-computed views: single colour channel, edge visualization, local contrast (CLAHE).
* *Original vs derived* shows both side by side.
* Overlays: detected objects (cyan), text read by OCR (green), your annotations (amber).
* *Select region* → save an annotation or a cropped derived artifact.
* *Save as derived* stores the adjusted image as a separate, documented artifact. The original is never changed.

There is no generative enhancement or super-resolution, and none will be offered for establishing facts.
If text or objects cannot be resolved the result is "inconclusive" - the system does not guess.
The *hidden detail* pass re-examines overlapping tiles at 2× so small labels and background text get a second look; the
observation tab says how many regions were examined and how many were not.

*Image Intelligence* lists all photographs; select two and *Compare side by side* to see regions that differ after alignment.
Lighting, viewpoint and compression also cause differences - inspect the regions on the originals.

## 3. Documents, audio and video

* **Documents**: page text with the extraction method (native text or OCR), tables, and a server-rendered page image for PDFs.
  *Document Intelligence* shows conflicting statements side by side.
* **Audio**: playback with a machine transcript. Every segment is *unverified* until you press **Correct** and fix it against the
  audio; the machine text is kept alongside your correction. Tone, emotion and hesitation are never analysed.
* **Video**: playback, sampled-frame stepping, keyframes at scene changes with detected objects and on-screen text, transcript of the
  audio track. Nothing is tracked between frames and nobody is identified.

## 4. Run the analysis

*Case Overview → **RUN COMPREHENSIVE CASE ANALYSIS***. Progress counts finished steps. You can pause, resume, cancel and repeat.
The result lists what was analysed, what failed and what was excluded, plus the processing limitations that applied.

When you add evidence later, existing findings it may bear on are flagged *may be affected*; the next run re-evaluates them.
Findings that no longer hold are marked *superseded* - never deleted.

## 5. Work the results

* **Investigative Findings** - each has the evidence (click a citation to open the exact page, region, frame or transcript segment),
  other explanations that fit, the uncertainty, and how to verify. Review each: *Verify*, *Partially verified*, *Inconclusive* or *Reject*
  (notes required). Your corrections are kept in the revision history and are never overwritten by a later run.
* **Anomalies** - irregularities in the records. Severity rates the data problem only. An anomaly is not an indication of wrongdoing.
* **Case Timeline** - reported events, camera and file times, conflicts, intervals with no documented event, and time expressions the
  system would not place ("the next morning"). Times with no zone are interpreted in the configured zone, shown on each event.
* **Evidence Graph** - solid lines are present in the evidence; dashed amber lines are candidates. Click two nodes to find a path.
  How connected something is means nothing about involvement.
* **Evidence Map** - only coordinates already in your evidence (photo GPS, coordinates written in documents). Addresses are listed, not geocoded.
* **Hypothesis Review** - write a theory, one claim per sentence. You get, per claim, the passages that use the same terms, passages with
  different values, and what nothing in the case supports; then the Skeptic's challenges. There is no score for the theory.
* **Competing explanations** (on Hypothesis Review) - record more than one theory and the matrix shows every evidence item against each:
  supports, contradicts, mixed, not addressed. Look at the last column: only evidence that relates *differently* to the theories helps
  you choose between them. There are no totals; counting cells would reward the most detailed theory and count copies as corroboration.
* **Case Model & Replay** - the case in one view: findings, assumptions nothing supports, uncertainties, open questions.
  *Replay*: pick a date, or click an entry in the change history, to see what was known then - useful for handovers, reviews and
  disclosure. *What if?*: tick an item to exclude it, or to treat its times as wrong, and see which findings and which claims in your
  theories would no longer stand. Nothing in the case is changed.
* **AI Case Assistant** - ask in plain language. Answers quote your evidence and cite it. If the evidence does not cover the
  question it says so. It cannot answer from general knowledge and will not speculate about people.
* **Reports** - generated as **DRAFT**; a user with approval rights approves them. Every export is logged.

## 6. What the system will not do

Determine guilt · score or rank people · recommend arrest or detention · identify anyone biometrically · track a person through
video · infer intent or deception from appearance, voice or wording · geocode or infer private addresses or movements ·
contact any outside service · act on its own.

## 7. Things that can mislead you

* **Similar is not same.** Visual matches and shared markings are candidates.
* **Clocks lie.** Camera and file times reflect device clocks and time zones.
* **OCR and transcripts contain errors**, especially names and numbers.
* **Absence of a finding is not a finding.** Conflicts worded differently are missed; the object detector knows 80 everyday categories.
* **Search is lexical.** It matches words and close spellings, not meanings. Try the words the document would use.

See `docs/KNOWN_LIMITATIONS.md`.

## Records & Ledgers, and the Identifier Index (added in 0.5.0)

**Records & Ledgers** lists each spreadsheet in the case. Start by checking the grey labels beside each column name:
they say how the system understood the column ("read as amount", "read as approved by"). If a column was read wrongly
or not at all, the totals and patterns for that table cannot be relied on.

Patterns found in the rows appear at the top and as findings in the *Record pattern* category. Each one names the rows
it rests on, gives ordinary explanations (a fixed monthly fee, a correction entered as a second row, a shared office
line) and says what to check. A pattern is a reason to pull the invoice or ask the question. It is not a conclusion
about anyone, and the system never says it is.

**Identifier Index** answers "where does this appear?" for a telephone number, e-mail address, account, organisation or
reference number. Pick an entry to read every passage that mentions it; click a passage to open the source. *Mentioned
together* counts passages containing both things, which is often just one row of a table. The list is alphabetical.
Names of people are listed only if your administrator has switched that on, and are found by pattern, so the list
will be incomplete.

**Timeline.** Table rows and e-mails are separate kinds. E-mails are shown by default; tick *Record entries* to add
payments, calls and messages, and use *Filter events* to narrow thousands of rows to one payee or number.

What these screens do not do: compare what a person said with what the records show; read tables inside PDFs;
follow money through several accounts; tell you which number belongs to whom.

## Case Briefing, Leads & Tasks, and the disclosure package (added in 0.6.0)

**Case Briefing** is where to start when you join a case someone else has been working. Read the items under
*Read these first* in order: they are the ones most findings rest on, and the reason is shown beside each. Then go
through the unresolved conflicts, what is referred to but not held, what reviewers have already decided (with their
notes), the theories on record, and the open tasks and questions. *Evidence nothing cites yet* deserves a look:
it is either routine or unexamined, and the system cannot tell which.

**Leads & Tasks** records what people have decided needs doing. Add one on the screen, or open a finding and choose
*Add a task for this finding*, which fills in the finding's "how to verify" text. A task cannot be closed without
writing what was done, or why it is not being pursued. The system never creates a task and never suggests who or
what to investigate.

**Disclosure package** (on *Reports*) produces one zip for a prosecutor, defence reviewer or auditor. It always
contains every original and every finding, including the ones a reviewer rejected: you cannot choose what goes in.
The recipient checks it with `sha256sum -c manifest.sha256`. Producing it is recorded in the custody log of every
file. It is not redacted, so treat it as you would the evidence itself.

**Statements in PDF.** A PDF bank statement or ledger with selectable text is now read as a table and appears on
*Records & Ledgers*. Check how the columns were read. A scanned statement is still read only as text.
