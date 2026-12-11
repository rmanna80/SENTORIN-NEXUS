# Benchmark: how to show the analysis is better, not just bigger

The claim worth making is narrow: **more accurate, verifiable analytical findings in less investigator time.**
Ten metrics measure it. None of them is about a person, and arrests, charges and convictions are never measured:
they reward wrong associations and confirmation bias.

## The ten metrics

| Metric | What it measures | How it is computed here | Needs |
|---|---|---|---|
| Connection precision | share of surfaced links that are valid | valid links / links reported | known answers, or reviewer decisions |
| Connection recall | share of known valid links found | required links found / required links | known answers |
| Contradiction recall | ability to find established inconsistencies | planted conflicts found / planted conflicts | known answers |
| Citation accuracy | whether sources support findings | each citation is re-opened and the quote checked against the source | nothing (automatic) - see caveat |
| Unsupported claim rate | statements with no evidence reference | findings and assistant statements without a citation / all | nothing (automatic) |
| Time to verified finding | investigator time | time from a finding appearing to a person verifying it | real reviewers |
| Evidence review coverage | share of evidence actually examined | items analysed / items in the case, with failed and quarantined listed | nothing (automatic) |
| Source dependency accuracy | telling independent sources from repeats | pairs of documents correctly called dependent or independent | known answers |
| False association rate | incorrect connections | wrong links / links reported, plus "must not link" violations | known answers, or reviewer decisions |
| Investigator acceptance rate | usefulness after human review | findings verified or partly verified / findings reviewed | real reviewers |

Two caveats that matter:

* **Citation accuracy is a floor, not the whole metric.** The automatic check proves the cited source exists and contains
  the quoted text. Whether that text *supports the finding* is a human judgement; it shows up in the acceptance rate.
* **Time to verified finding is not "time saved".** Time saved needs the same work timed without the system. The platform
  records elapsed time honestly and makes no saving claim.

## Where each number comes from

**On a benchmark case** (answers known): `python -m evaluations.run` writes `evaluations/results/latest.json`;
the `scorecard` section holds all ten. The two reviewer metrics are reported as `null` there, with the reason,
because no person takes part in an automated run.

**On a live case** (answers unknown): the *Analysis quality* panel on the case overview, or
`GET /api/v1/metrics?case_id=...` (`agents/quality_metrics.py`). It reports coverage, citation accuracy, unsupported
claim rate, source independence, and the reviewer-based figures from real review actions. It shows "—" until there is
something to measure. Recall and dependency accuracy are listed as *requires ground truth*: on real casework nobody
knows the complete set of true links, so no honest system can report recall there.

## Current results (fictional "Lantern Quay" case, 2026-12-07, CPU only)

| Metric | Result | Sample |
|---|---|---|
| Connection precision | 1.00 | 6 links |
| Connection recall | 1.00 | 6 links (4 required pairs) |
| Contradiction recall | 0.83 | 5 of 6; the paraphrased conflict is missed by design |
| Citation accuracy (automatic) | 1.00 | 50 citations |
| Unsupported claim rate | 0.00 | 26 findings + 9 assistant statements |
| Time to verified finding | not measured | needs investigators. Machine time from upload to reviewable findings: see `latest.json` |
| Evidence review coverage | 1.00 | 88 of 88 items (2 exact duplicates analysed through their originals) |
| Source dependency accuracy | 1.00 | 11 document pairs (6 dependent, 5 independent) |
| False association rate | 0.00 | 6 links; 0 of 3 must-not-link pairs joined |
| Investigator acceptance rate | not measured | needs investigators |

**Read these as a regression baseline, not as accuracy.** One fictional case, written by the same author as the
detectors, with small samples and thresholds tuned on it. Specifically for source dependency: two of the four
dependent groups were planted; the other two I had labelled *independent* until the first run showed the documents
share a sentence word for word, and I corrected the labels. A score that reflects labels revised after seeing the
detector's output is weaker evidence than a blind one.

## Second case: "Northgate Supply" (records-heavy, 2026-12-11)

`python -m evaluations.run_records` -> `evaluations/results/northgate_latest.json`. 98 files, about 2,000 passages.

| | 0.4.0 | 0.5.0 |
|---|---|---|
| Planted items reported (of 13) | 2 | 11 |
| Findings not planted | not counted | 6 (each listed in the results file) |
| Unrelated photographs linked as the same scene | 12 | 0 |
| Timeline "unaccounted gaps" produced by table rows | 167 | 0 |
| Conflict findings / source-dependency groups | 5 / 5 | 2 / 1 (e-mail headers, quoted replies and table rows are no longer compared as prose) |
| Citations on findings, all re-verified | - | 71 |

The 0.4.0 column was run without the staff directory file, which was added to the case afterwards; 0.4.0 had no
check that could have used it. The two items not reported are not attempted by design of the current checks (a denial
against a call log; a contract nothing names). **The checks were written after this case failed, by the author of the
case.** The table shows that known failures are fixed and stay fixed. It does not estimate accuracy on real records.

## What would make the claim credible

1. **A second and third synthetic case written by someone who has not seen the detectors**, scored blind.
2. **Authorised, de-identified historical cases with known analytical findings.** Requirements before any such data
   is loaded: written authorisation from the owning agency, de-identification done by the agency before export,
   an installation with no outbound network, and deletion on completion. Ground truth uses the same JSON layout as
   `datasets/ground_truth/lantern_quay.json` (sections `contradictions`, `cross_image`, `missing`, `source_dependency`),
   so `evaluations/run.py` scores it unchanged. Never use real case material without that authorisation.
3. **A timed reviewer study** for the two human metrics: the same case packet worked by investigators with and without
   the system, measuring time to each verified finding, acceptance rate, and - most important - whether known
   wrong associations get accepted. Until that exists, any "faster" or "more useful" claim is unproven.
4. **Report the misses.** Publish false positives and missed items alongside every score, as `latest.json` already does.

## How the vision document maps to what exists

| # | Capability | State |
|---|---|---|
| 1 | Evidence discovery without a prompt | built (comprehensive analysis produces reviewable findings) |
| 2 | Reasoning across photographs, documents, audio, video | partly: shared timeline, cross-references and one text index; no joint image-text model |
| 3 | Living knowledge graph with provenance and review state | built; history of *when* a link changed is limited to findings, not graph edges |
| 4 | Anti-confirmation-bias / competing hypotheses | built: per-theory support, conflicts and Skeptic, plus a side-by-side matrix of every theory against the same evidence (no totals, no ranking) |
| 5 | Missing evidence register | built (missing files, attachments, inventory gaps, unplaced times, open questions) |
| 6 | Contradiction detection with benign explanations | built; wording must be close (see limitations) |
| 7 | Timeline with uncertainty | built (precision per event, conflicts, gaps, unplaced expressions); a day-only or hour-only time is stored and drawn as an interval |
| 8 | Deep visual analysis, non-biometric | built; no validated tamper detection |
| 9 | Evidence dependency detection | built (word-for-word sentences, stated reliance, exact copies) |
| 10 | Counterfactual reasoning | built as a what-if over recorded citations: exclude an item or distrust its times and see which findings and theory claims still stand. The detectors are not re-run |
| 11 | Specialised analysts with a verification gate | built |
| 12 | Case replay ("what was known on a date") | built for evidence, findings (with their wording and review state at that time), theories and questions, plus a change history with who and why. Timeline, contradictions and graph keep no history and are not replayed |
| 13 | Evidence integrity | built |
| 14 | Investigative digital twin | built as the *case model*: one structured view of items, findings, theories, assumptions, uncertainties and open questions, queryable as of any past moment. A model of the evidence, not a simulation of events |
| 15 | Proof-carrying findings | built; findings now also say when their sources are not independent |
