"""Unit workspaces: for each kind of investigation, which evidence such cases usually hold, which screens matter
and in what order, what is not built yet, and what will not be built.

This is guidance written by the developers from published descriptions of investigative work and of comparable
products (docs/MARKET_REVIEW_2026-12.md, docs/INVESTIGATOR_REVIEW.md). It has not been reviewed by serving
investigators. It changes what is shown first; it never changes what analysis runs or what a user may access.
"""
from __future__ import annotations

# signal -> (what the case would hold, why it matters). A signal is true when the case holds evidence of that sort.
EVIDENCE = {
    "documents": "Statements, reports and other documents",
    "images": "Photographs or scans",
    "video": "Video (CCTV, body-worn, dashcam, interviews)",
    "audio": "Audio (calls, interviews, voicemail)",
    "calls": "Call records (a call log with from, to and time)",
    "messages": "Message exports from a phone or account",
    "payments": "Ledgers, bank statements or other payment records",
    "tables": "Other spreadsheets and registers (inventories, access logs, lists)",
}

# screen path -> label, as in the case navigation
S = {"briefing": "Case Briefing", "findings": "Investigative Findings", "tasks": "Leads & Tasks", "evidence": "Evidence Vault",
     "images": "Image Intelligence", "documents": "Document Intelligence", "media?kind=video": "Video Intelligence",
     "media?kind=audio": "Audio Intelligence", "records": "Records & Ledgers", "messages": "Messages & Contacts", "timeline": "Case Timeline",
     "people": "Identifier Index", "graph": "Evidence Graph", "map": "Evidence Map", "anomalies": "Anomalies", "hypotheses": "Hypothesis Review",
     "reports": "Reports"}

NEVER = ["Decide or suggest who is responsible", "Score, rank or profile a person", "Identify a person from a face or a voice",
         "Judge truthfulness from how someone looks, sounds or writes", "Track a person's movements or monitor an account"]


def _u(name, summary, evidence, tools, gaps, wont=()):
    return {"name": name, "summary": summary, "evidence": evidence, "tools": tools, "gaps": list(gaps), "wont": list(wont) + NEVER}


UNITS: dict[str, dict] = {
    "general": _u("General investigation", "A sensible order for any case when no unit is chosen.",
        ["documents", "images", "calls", "messages"],
        [("briefing", "Start here: where the case stands and what to read first."), ("timeline", "Everything dated, in order, with the gaps."),
         ("findings", "What analysis found, each with its evidence, waiting for your review."), ("people", "Every number, account and name, and where each appears."),
         ("tasks", "Turn what you noticed into leads someone owns."), ("reports", "Reports, the disclosure package and a redacted copy.")],
        ["A statement checked line by line against records"]),
    "child_abuse": _u("Child abuse and special victims", "Cases built on accounts given at different times, records from other agencies, and usually a phone.",
        ["documents", "messages", "images", "audio", "video"],
        [("reports", "First: enter the child's and family's details under Redacted copy, so nothing leaves unprotected."),
         ("timeline", "Put each account, medical visit and report in order; the gaps show what is unexplained."),
         ("findings", "Conflicts between accounts are listed with both passages side by side."),
         ("briefing", "'Referred to but not held' lists records the evidence mentions that nobody has obtained yet."),
         ("messages", "Read message exports as conversations and search them."), ("media?kind=audio", "Search interview recordings by what was said."),
         ("tasks", "Record each records request and its outcome.")],
        ["One person's accounts across dates set side by side", "Redaction inside pictures, recordings and scans (these are withheld instead)"],
        ["Assess whether a child or caregiver is credible"]),
    "homicide": _u("Homicide and major crime", "Large, mixed cases: statements, call records, CCTV, photographs, phones, forensic reports, and a team that changes.",
        ["documents", "calls", "messages", "video", "images", "audio"],
        [("briefing", "For anyone joining: what is known, what conflicts, what is missing."), ("timeline", "The sequence of events with unaccounted intervals marked."),
         ("messages", "Conversations in time order and who-contacts-whom tables for call records."), ("media?kind=video", "Review video by sampled frames and what is visible."),
         ("images", "Compare photographs: same scene, same item, edits."), ("people", "One number or name across every file."),
         ("hypotheses", "Set competing explanations against the evidence for and against each."), ("tasks", "Leads, owners and outcomes."),
         ("reports", "The disclosure package with hashes and the custody log.")],
        ["A statement checked against call records", "A list of who has been spoken to and who has not"],
        ["Follow a person from camera to camera"]),
    "financial": _u("Financial crime and fraud", "Ledgers, bank statements, invoices, contracts and e-mail.",
        ["payments", "documents", "tables", "messages"],
        [("records", "How each column was read, totals by party, and patterns such as amounts just under a limit or one person creating and approving."),
         ("findings", "Each pattern and each document-against-ledger difference, with the rows cited."), ("documents", "E-mail threads, invoices and contracts with what they state."),
         ("people", "One account or reference number across every file."), ("timeline", "Payments and messages on one line."), ("anomalies", "Unusual values in a column, summarised per column."),
         ("reports", "Reports and the disclosure package.")],
        ["Bank statements without clear headings", "Following money from account to account", "Totals by month or quarter"],
        ["Give a vendor or person a fraud score"]),
    "narcotics": _u("Narcotics and organised crime", "Call records, phone extractions, surveillance logs and seizure records, often across several phones.",
        ["calls", "messages", "tables", "images", "documents"],
        [("messages", "Conversations, and per pair of numbers: how many contacts, each direction, first, last and busiest hour."),
         ("people", "A number, account or name that appears in more than one file."), ("graph", "Evidence items joined by the identifiers they share."),
         ("records", "Seizure and surveillance logs as tables, with calls-before-entries patterns."), ("timeline", "Calls, messages and log entries together."), ("tasks", "Leads and outcomes.")],
        ["Phone-extraction reports in PDF or HTML form", "Several phones compared in one view"],
        ["Rank people in a network by importance"]),
    "cyber": _u("Cyber and digital forensics", "Extraction reports, logs, e-mail with headers, file listings.",
        ["tables", "messages", "documents"],
        [("evidence", "Every file hashed on receipt, with its custody chain and metadata."), ("records", "Logs and listings read as tables."), ("messages", "Message exports as conversations."),
         ("documents", "E-mail with header fields read separately from the body."), ("timeline", "Log entries and messages in order."), ("reports", "Package with hashes for the examiner's report.")],
        ["Native extraction formats (only CSV and spreadsheet exports are read)", "Very large logs"],
        ["Connect to or probe any outside system"]),
    "property": _u("Burglary, robbery and property crime", "Photographs, CCTV stills, property lists, pawn and sales records, statements.",
        ["images", "video", "tables", "documents"],
        [("images", "Same scene or same item across photographs; text and serial numbers read from pictures."), ("people", "A serial number or reference across photographs, lists and receipts."),
         ("records", "Property, pawn and sales lists as tables."), ("media?kind=video", "Video by sampled frames."), ("timeline", "When each thing was recorded."), ("tasks", "Canvass and follow-up leads.")],
        ["A stolen-property list matched against seized or sold property"],
        ["Identify a person in CCTV"]),
    "missing": _u("Missing persons", "Last-seen accounts, phone and bank activity, messages, CCTV. Time matters most.",
        ["documents", "messages", "calls", "payments", "video"],
        [("timeline", "The last known sequence and the first gap."), ("messages", "Latest conversations first to last, and who was in contact."), ("records", "Last recorded payments and calls."),
         ("briefing", "What the evidence mentions that has not been obtained."), ("tasks", "Every enquiry with an owner and an outcome.")],
        ["A last-activity summary per number or account"],
        ["Live location or account monitoring"]),
    "traffic": _u("Traffic and collision", "Scene photographs, dashcam, witness statements, vehicle data.",
        ["images", "video", "documents", "tables"],
        [("images", "Scene photographs compared and their metadata read."), ("media?kind=video", "Dashcam and CCTV by sampled frames."), ("findings", "Conflicts between witness accounts."),
         ("timeline", "The sequence as recorded."), ("map", "Where located evidence was recorded."), ("reports", "Reports and the disclosure package.")],
        ["Vehicle data-recorder exports"],
        ["Estimate speed or assign fault"]),
    "arson": _u("Arson and fire", "Scene photographs over time, fire and insurance reports, financial records.",
        ["images", "documents", "payments", "video"],
        [("images", "Photographs of the same place at different times."), ("records", "Insurance and financial records as tables with patterns."), ("findings", "Conflicts between reports and accounts."),
         ("timeline", "Events and payments in order."), ("reports", "Reports and the disclosure package.")],
        [], ["Determine the cause of a fire"]),
    "internal_affairs": _u("Internal affairs and professional standards", "Complaints, body-worn video, reports, policies and access logs, where who saw what matters as much as the evidence.",
        ["documents", "video", "tables", "audio"],
        [("reports", "First: protect the complainant's details under Redacted copy. The complete package stays available."),
         ("evidence", "Custody chain for every item and who has opened it."), ("records", "Access logs as tables: who did what, and when."), ("findings", "Conflicts between reports and recordings' transcripts."),
         ("media?kind=video", "Body-worn video by frames and transcript."), ("timeline", "Reports, log entries and recordings in order.")],
        ["Redaction inside video and audio"],
        ["Score or rank an officer"]),
    "cold_case": _u("Cold case review", "Years of paper, scans, old statements and re-submitted exhibits, read by someone new to the case.",
        ["documents", "images", "tables"],
        [("briefing", "The quickest way into a case you did not work."), ("documents", "Scanned pages read by OCR and searchable."), ("findings", "Which reports repeat an earlier report rather than confirm it."),
         ("briefing", "'Referred to but not held': exhibits and records mentioned but absent."), ("people", "Names, numbers and references across decades of files."), ("tasks", "Re-submissions and re-interviews as leads.")],
        ["Handwriting", "Very large page counts"]),
    "prosecution": _u("Prosecutor or disclosure officer", "Receives the whole case and must hand over what the law requires, with sensitive details protected.",
        ["documents"],
        [("reports", "The disclosure package: every original with its hash, the custody log and every finding; and a redacted copy."), ("evidence", "The custody chain behind any item."),
         ("findings", "Every finding, including those that do not help the case; none can be left out of the package."), ("briefing", "A one-page account of the case.")],
        ["A formal schedule of withheld material (the redaction log is the start of one)", "Redaction inside pictures, recordings and scans"]),
}


def units() -> list[dict]:
    return [{"id": k, "name": v["name"], "summary": v["summary"]} for k, v in UNITS.items()]
