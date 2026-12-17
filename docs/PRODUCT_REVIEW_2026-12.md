# Product review, December 2026: more data, the investigator's seat, and comparable products

Three exercises led to version 0.5.0. This file records what was done, what was found and what was and was not
changed, so the reasoning can be checked later.

## 1. A second, larger case

`datasets/synthetic/case_fraud.py` writes "Northgate Supply", a fictional payments matter: 98 files, about 2,000
passages. A ledger of about 570 rows, a call log of about 870 rows, a message export, 46 e-mails (with quoted replies), 23 invoices,
five interviews, an audit memo, a policy, a gate log, a staff directory, 14 photographs and two voicemails.
Thirteen things were planted in it (`ground_truth.json`).

Run through version 0.4.0 unchanged, the analysis completed without error and was fast, but:

| Problem seen | Cause | Change in 0.5.0 |
|---|---|---|
| 2 of 13 planted items reported. Nothing in the ledger or call log was noticed | Tables were treated as text; no check looked across rows or across tables | `engines/records/tables.py`, `agents/records_analyst.py`: column roles are read from column names, then seven checks run (below) |
| 12 pairs of unrelated photographs reported as "same scene" | Every photo carried the same caption text; printed characters match each other anywhere | Areas where text was read are excluded from feature matching. Shared text is still reported, as shared text |
| Timeline of 2,015 entries, 1,806 of them table rows and e-mail header lines titled with boilerplate; 167 "unaccounted gaps" | Any sentence with a time became a reported event | Table rows are their own kind (`record_entry`) with readable titles ("Payment P9000: Elm Services, 4900.00 (approved by Sam Roe)"); each e-mail is one `message_sent` entry from its Date header; neither creates gaps; the screen has per-kind counts, a text filter and paging |
| 5 conflict findings and 5 "source dependency" groups, most produced by e-mail header lines and replies quoting earlier mail (now 2 and 1) | Headers and quoted text were compared as if they were statements by the author | `engines/documents/email.py` separates header, body and quoted text; only the body is compared |
| No way to ask "where does this number appear?" | Only money, places, organisations and reference codes were indexed | Telephone numbers, e-mail addresses and accounts are extracted; new *Identifier Index* screen |
| The one statistical outlier (a 48,500 payment) was detected, then dropped | Its citation quoted the row in a form the verifier could not find | The citation now points at the row passage |

After the changes: 11 of 13 planted items are reported, no false same-scene links, no timeline gaps, 17 findings in
total. Six findings were not planted: one of them (a second invoice whose total differs from the ledger) is a real
discrepancy in the generated data; one is seven routine e-mails sharing a stock sentence; two are the same label
read in two photographs; one is a second invoice number repeated with different amounts; one is a negation conflict
between two interviews. The two planted items not reported were not attempted, and are listed under limitations:
a person's denial of telephone contact against a call log, and a contract that nothing in the evidence names.

**Read this number with care.** The detectors were written after seeing this case fail, by the same author who
wrote the case. Eleven of thirteen is a regression baseline. It is not evidence of how the system performs on a
real ledger. `python -m evaluations.run_records` reproduces it.

### The record checks

Each reports the rows it rests on, lists ordinary explanations, and says how to verify.

| Check | Reports when |
|---|---|
| Amounts just below a limit | Four or more amounts for one party, and at least 60% of that party's amounts, fall within 5% below a round number or a limit stated in a case document, while under 10% of the whole table does |
| Identifier recorded twice | One reference number appears more than once for the same party, in a column where that is rare |
| Shared account / shared telephone | One account or number is recorded for two differently named parties, in one table or across tables |
| Creator is also approver | The name that created a party's record approved at least 90% (and at least three) of that party's entries |
| Calls before entries | At least four calls between one pair of numbers, and 70% of that pair's calls, begin within an hour before entries for one party, at five times the rate chance would give |
| Document against record | A document naming exactly one reference number gives a different total, or a later date, than the row with that number |
| Numeric outlier | (existing) a value far outside the rest of its column |

None of these says anything about a person. The wording is checked by a test that fails if words such as
"suspicious" or "fraud" appear in a result.

## 2. The investigator's seat

Each screen was walked through as five kinds of investigator would use it. What each would miss:

| Who | Would ask | State after 0.5.0 |
|---|---|---|
| Financial / fraud investigator | "Which payments look structured? Who set up this vendor? Does the invoice match the ledger?" | Covered by the record checks and the *Records & Ledgers* screen. Not covered: bank statement PDFs (tables inside PDFs are not read as tables), multi-currency, running balances, flows through several accounts |
| Detective on a property or violent case | "Where is this number / plate / serial mentioned? What happened in order?" | Identifier Index; timeline filter and kinds. Not covered: maps of call-detail records, phone extraction formats |
| Internal affairs / professional standards | "Who said what, and does it match the logs?" | Contradictions between statements: yes. A statement against a log: **no** (see limitations) |
| Cold-case reviewer | "What was never followed up? What is missing?" | Missing attachments and referenced files: yes. A list of open leads or tasks: **no** |
| Prosecutor / defence reviewer | "Show me everything that cuts against the theory. Give me the bundle." | Hypothesis review lists contradicting evidence. A disclosure bundle with hash manifest: **no** |

Not built in this version, in order of value: (1) leads and tasks raised from findings, with owner and outcome;
(2) a disclosure package (files, hash manifest, custody log, reviewed findings); (3) a suggested reading order for
a new team member; (4) tables inside PDFs. They are in `docs/ROADMAP.md`.

## 3. Comparable products

Reviewed from vendors' public descriptions in December 2026. Nothing here was tested hands-on, and marketing
describes intent more reliably than behaviour.

| Product | What it emphasises | Taken into NEXUS | Deliberately not taken |
|---|---|---|---|
| Cellebrite (Genesis / Pathfinder) | Conversational analysis over phone extractions; many formats incl. call-detail records and messages | Call and message tables as first-class records | Device extraction; cloud analysis |
| Longeye | Questions across all evidence incl. spreadsheets and financial records; every answer linked to source | Structured records analysed and cited row by row | Ranking material by "relevance" to a suspect |
| Closure | Every person named in a case; alternative theories; exculpatory material | Identifier index; (people's names behind a switch, see below). Alternative-theory matrix already existed | Automatic narrative of "what happened" |
| Tranquility (TimePilot) | Automatic timelines tied to sources; work products for prosecutors | Timeline entries for records and messages | Auto-written charging documents |
| Axon (Draft One, Evidence) | Transcription, summaries, redaction, sharing | (transcription existed) | Auto-drafted police reports |
| DataWalk and link-analysis tools | Entity extraction, link charts, financial flow, pattern detection | Shared-account, shared-number and timing patterns as cited findings | Risk scores for people or organisations |
| Veritone, Truleo | Summaries for handover; review of officer conduct | Nothing new | Scoring of individuals' behaviour |

Critics of these tools point to the same two risks: summaries that leave out context, and tools that surface what
supports a theory more readily than what undermines it. NEXUS's position is unchanged: nothing is shown without a
citation that is re-checked, every pattern lists its ordinary explanations, and nobody is scored.

## A decision that is yours: names of people

Since the first version this project has had a rule (ADR-13): no person entities. Three of the products above list
every person named in a case, and investigators expect it. A list of names with citations is not tracking,
identification or scoring, but it does move the product a step from "analyse evidence" towards "organise by
person", so it was not switched on for you.

**Decided 2026-12-17: on by default from 0.7.1.** The text below is the position at the time of the review.

What exists: `NEXUS_PERSON_INDEX=false` (default). With `true`, names that the evidence itself gives a reason to
read as a person (a title, a speech verb, an e-mail header, a "created by" column) appear in the Identifier Index
under *People*, alphabetically, with their passages. On the Northgate case that found 18 of 18 names with no false
entries; on real text expect misses and some non-people. There is no score, rank, profile page or cross-case lookup
either way. If you decide against it, delete `engines/documents/people.py`'s person rules and the setting.

## Follow-up, 0.6.0 (2026-12-12)

The four items listed above as "not built" were built: leads and tasks, the disclosure package, the case briefing
(which is the reading order), and tables inside PDFs. See `CHANGELOG.md`. Still not built: comparing a person's
statement with records, and tables in scanned documents. The person-name index remains off by default, awaiting a
decision.
