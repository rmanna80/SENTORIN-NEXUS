# Testing on real public data (December 2026)

Until version 0.7.0 every measurement in this project used files written by the project itself. This page records
the first tests on real data, what broke, what was changed, and what is still wrong.

## What "real" means here

Real case evidence is not published, and this project's rules forbid using it. What was used is **real public
data**: files produced by real organisations and people, published for reuse, with nothing invented by this project.

| Data | Source (GitHub) | Why it is useful |
|---|---|---|
| Los Angeles city payment ledger, 159,243 rows, plus a 463-row council expenditure list | `datadesk/checkbook-la-watchdog` (an archive of the city's open-data portal) | A real ledger: real column names, real long tail of amounts, real standing payments |
| One mailbox from the Enron e-mail corpus, 2,364 messages | `shenzhun/creating-enron-spam-corpus-from-raw-data` (the corpus was released by a US regulator in 2003) | Real internet-format mail: folded headers, extra headers, forwards, replies |
| 11 PDFs with tables and their correct cell values | `tabulapdf/tabula-java` test resources | An answer key the project did not write |
| 40 scanned shop receipts with their totals and dates | `zzzDavid/ICDAR-2019-SROIE` | Real scans, from small photos to 35-megapixel pages |

Kaggle and the government data portals themselves could not be reached from the development environment (only
package registries and GitHub are allowed there). To add a dataset from elsewhere, download it yourself and point
`evaluations/run_public.py --dir` at a folder laid out the same way, or allow the host in your Claude settings.

**None of this data is in the repository.** `python scripts/fetch_public_data.py` downloads it (about 110 MB) and
`python -m evaluations.run_public` repeats every number below, writing `evaluations/results/public_latest.json`.
The e-mail and receipts contain real names and addresses: keep them out of the repository, screenshots and demos.

## Results

| Test | First run | After the changes in 0.7.0 |
|---|---|---|
| Ledger: patterns reported on 159,243 rows | Not runnable as a fair test: budget codes were read as bank accounts and the department as the payee. First 20,000 rows: 21 false "shared account" results; with the payee corrected, 11 "amounts just below a limit", every one a rent or lease | **1** result on the whole file (five varying payments to one bank between 14,250 and 15,000), in 8 s |
| E-mail: fields agreeing with Python's standard mail parser, of 2,364 | subject 1,470 (62%), recipients 1,312 (55%), end of headers 0 | 2,364 on all three. The system now uses that same parser for this format, so this shows nothing is lost on real mail; it is not an independent accuracy figure |
| PDF tables: cells read exactly, of 2,033 | 1,669 | 1,661 (82%). In the 9 PDFs whose tables have drawn lines: **98%**. Two PDFs are not read as tables at all (a grid of numbers with no header row; a table whose header is a row of years, in Hebrew) |
| Receipts: known value found in the OCR text, of 40 | run stopped by the operating system: a 35-megapixel scan needed 5.5 GB of memory and 55 s | total **40**, date **38**, shop name **30**; peak memory 1.7 GB; **11.6 s per receipt** on 2 CPU cores |
| All of it as one case through the running system (73 files: 60 e-mails, 5 PDFs, 6 receipts, 2 ledgers) | 73 of 73 processed; **946 findings** | 73 of 73 processed; **17 findings** |

The 17 findings on the real case, read one by one:

* 6 "referred to but not held" (attachments named in e-mails): **all correct**. The corpus has no attachments.
* 5 "many values far from typical" (one per amount column): true, and deliberately low-key. A ledger has a long tail.
* 1 "73 of 73 items have no acquisition details": correct (the test uploaded them without any).
* 1 "the same text was read in two photographs": two receipts from the same shop. Correct, and uninteresting.
* 4 "contradictions": **all four are wrong.** Three come from one e-mail containing a table of gas volumes, read as
  conflicting statements about a quantity; one compares dates in two unrelated newsletters.

## What changed because of this

| Change | File |
|---|---|
| Budget and classification columns (department, fund, account code, fiscal month) are a role of their own, never a party or a bank account | `engines/records/tables.py` |
| With several name columns, the payee is the one headed vendor/payee/supplier, not the first | same |
| A heading whose values do not fit falls through to the next reading (`payment_id` is not an amount) | same |
| "Shared account/number" is not reported for a column in which sharing is common | same |
| "Amounts just below a limit" against a round number requires the amounts to vary; against a limit stated in a case document a repeated figure is still reported | same |
| Twelve more date formats and ten more amount headings seen in real exports | same |
| Internet-format mail parsed with the standard library: any header order, folded lines, X- headers, forwarded blocks | `engines/documents/email.py` |
| Whole-image OCR pass capped at 2,800 pixels on the long side; regions of large scans are no longer enlarged | `engines/vision/ocr.py` |
| More than three unusual values in a column, or more than three files without acquisition details, are reported once | `agents/anomaly_analyst.py` |
| Unusual-value test only on columns understood as an amount, duration or measure | same |
| Title rows above a ruled PDF table are skipped when finding its header | `engines/documents/parse.py` |

Each has a test in `tests/unit/test_real_data_lessons.py` or `tests/integration/test_records_pipeline.py`. Both
fictional evaluation cases score exactly as before.

## What this does not show

* Whether any finding would be right about a real investigation. There is no answer key for that in public data.
* Anything about call-detail records, phone extractions, bank statements, body-camera video or interviews: no
  suitable public data was reachable. The receipts are the only real images; the only real audio tested remains none.
* Behaviour on data that is not in English. Column headings in Spanish (a real campaign-donor PDF in the test set)
  are not understood, and amounts written `10.000,00` are not parsed.
* The fixes were written after seeing these files. The numbers are a baseline to stop regressions on them, and
  the next unseen ledger or mailbox should be expected to expose more.
