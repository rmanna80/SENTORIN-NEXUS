# The platform through each kind of investigator's eyes

Written 2026-12-17. For each unit: what their cases are made of, what NEXUS gives them today, what is missing, and
what will not be built because the product rules forbid it. The build order at the end comes from counting how many
units each gap blocks. Nothing here is based on interviews with serving investigators; that is what a pilot is for.

Status words: **works** (built and tested on fictional cases), **partly**, **missing**, **ruled out**.

| Unit | Their evidence is mostly | Helps today | Missing | Ruled out |
|---|---|---|---|---|
| Child abuse / special victims | Interviews, caregiver accounts given at different times, medical and school records, child-services reports, a phone | Timeline, conflicts between accounts, "referred to but not held", local-only processing | **Redaction of the child's and family's details (built in 0.8.0)**; messages from a phone extraction; one person's account compared across dates | Any assessment of whether a child or caregiver is truthful |
| Homicide / major crime | Statements, call records, CCTV, photographs, phone extractions, forensic reports | Timeline with gaps, photo and video review, call-log patterns, briefing for people joining, tasks | A statement checked against the call records; messages from phones; a list of who has been spoken to | Tracking a person across cameras; naming a person from a face |
| Financial crime / fraud | Ledgers, bank statements, invoices, e-mail, contracts | Record checks (below-limit amounts, duplicate invoices, shared accounts, creator approves), document-versus-ledger, e-mail threads, PDF tables | Bank statements without clean headings; totals by period; following money between accounts | A "fraud score" for a person or vendor |
| Narcotics / organised crime | Call records, phone extractions, surveillance logs, seizure records | Identifier index (one number in many files), call-before-entry pattern, connections graph | Messages from phones; frequency tables for call records (who contacts whom, when) | Network "importance" rankings of people; location tracking |
| Cyber / digital forensics | Extraction reports, logs, e-mail with headers, file listings | Hashing on receipt, custody chain, metadata reading, e-mail header parsing | Extraction report formats; log files as tables; large volumes | Anything that reaches out to a suspect system |
| Burglary / property / robbery | Photographs, CCTV stills, property lists, pawn and sales records, statements | Photo comparison (same scene, same item), OCR of serial numbers, serials in the identifier index | Matching a stolen-property list against seized-property and sales lists | Identifying a person in CCTV |
| Missing persons | Last-seen accounts, phone and bank activity, messages, CCTV | Timeline and its gaps, "referred to but not held", tasks | Messages; last-activity summary per identifier | Live location or account monitoring |
| Traffic / collision | Scene photographs, dashcam, witness statements, vehicle data | Photo and video review, statement conflicts, timeline | Vehicle data-recorder exports as tables | Speed or fault determination |
| Arson / fire | Scene photographs over time, reports, insurance and financial records | Photo comparison, record checks, document conflicts | Nothing specific beyond the shared gaps | Cause determination |
| Internal affairs / professional standards | Complaints, body-worn video, reports, policy documents, access logs | Audit and custody chains, complete disclosure package, record checks on access logs, strict case isolation | **Redaction of complainant details (0.8.0)**; restricted cases hidden even from administrators already works | Any scoring of an officer |
| Cold case | Decades of paper, scans, old statements, re-submitted exhibits | OCR, briefing, "referred to but not held", source dependency (which reports copy which) | Scanned handwriting; very large page counts | Nothing specific |
| Prosecutor / disclosure officer | Everything above, received as a package | Disclosure package with hashes, custody log and every finding | **A redacted copy (0.8.0)**; a schedule of withheld material (the redaction log is the start of one) | Leaving out material that does not help the case: not possible by design |

## Gaps by how many units they block

1. **Redaction for release** (child abuse, internal affairs, prosecutors, any case with a protected witness or informant). **Built in 0.8.0.**
2. **Messages from phone extractions read as conversations** (child abuse, homicide, narcotics, cyber, missing persons). **Built in 0.8.0** for CSV and spreadsheet exports; not yet tried on a real extraction report, and PDF or HTML reports are not read as messages.
3. **A statement checked against records** ("I never called her" beside a call log). Homicide, child abuse, fraud.
4. **One person's account across dates** set side by side. Child abuse, homicide.
5. **Who contacts whom** tables for call records. Narcotics, homicide, missing persons. **Built in 0.8.0** (counts per pair, direction, first, last, busiest hour).
6. **List against list** (stolen property against seized or sold). Property crime.
7. **False conflicts on real e-mail with tables of numbers** (found in 0.7.0, still open). Everyone.

## Redaction: what it does and where it stops

A person enters the details to protect. A redacted disclosure package then replaces each one wherever it is found in
text, removes it from PDF pages (the text is deleted from the file, not covered), redacts file names and every record
in the package, and reads every produced file back; if a protected detail is still readable the package is refused.
Originals are never changed and the complete, unredacted package remains available.

Where it stops, and why a person must read the copy before release:

* It finds the exact details entered, in any spacing or capitalisation. It does not know a nickname, a misspelling,
  "her daughter", or a detail nobody entered.
* It does not look inside pictures, recordings or scanned pages. Those items are **withheld** from a redacted copy and
  listed with the reason, unless the person producing it chooses to include them unchecked.
* Word and Excel files are not redacted in place: the text read from them is released instead, marked as such.
* A PDF page that mixes text with a large picture is withheld, because the picture cannot be read.
* Reports produced on the Reports screen are not redacted; only the disclosure package is.
* It has been tested on fictional files only. It has not been reviewed against any jurisdiction's disclosure rules.
