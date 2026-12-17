"""A small fictional records set (ledger, vendor list, staff directory, call log, policy, invoice, two e-mails) with
known patterns in it. Used by the tests and by the browser-test fixtures; small enough to process in seconds."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta

COLS = ["payment_date", "payment_id", "payee", "payee_account", "amount", "approved_by", "invoice_no"]
POLICY = "PAYMENT APPROVAL POLICY (FICTIONAL)\n\nPayments of 5,000 or more require a second approval by the financial controller.\n"
INVOICE = "INVOICE (FICTIONAL)\n\nInvoice number: INV-9002\nInvoice date: 2026-03-20\nElm Services\n\nSite visit and inspection.\n\nTotal due: $4,124.00\n"
MAIL_1 = ("From: Kim Yu <kim.yu@firm.example>\nTo: Ann Lee <ann.lee@firm.example>\nDate: Tue, 10 Feb 2026 09:15:00 -0500\nSubject: Elm contract\n\n"
          "Purchasing has no signed contract for Elm Services on file. The storeroom door was locked at 6 pm on Friday.\n")
MAIL_2 = ("From: Ann Lee <ann.lee@firm.example>\nTo: Kim Yu <kim.yu@firm.example>\nDate: Tue, 10 Feb 2026 11:40:00 -0500\nSubject: RE: Elm contract\n\n"
          "I will ask Sam for it today.\n\n> Purchasing has no signed contract for Elm Services on file. The storeroom door was locked at 6 pm on Friday.\n")
VENDORS = (["vendor", "phone", "created_by", "created_on"], [["Alder Ltd", "555-0001", "Raj Patel", "2024-01-01"], ["Elm Services", "555-0002", "Sam Roe", "2026-01-02"]])
STAFF = (["employee", "desk_phone"], [["Sam Roe", "555-0002"], ["Ann Lee", "555-0009"]])
CALL_COLS = ["start_time", "caller", "callee", "duration_seconds"]


def ledger_rows() -> list[list[str]]:
    rows, t0 = [], datetime(2026, 1, 5, 9, 0)
    for i in range(120):                                     # ordinary traffic: four payees, varied amounts, two approvers
        payee = ["Alder Ltd", "Birch Co", "Cedar Inc", "Dogwood LLC"][i % 4]
        rows.append([(t0 + timedelta(hours=7 * i)).strftime("%Y-%m-%d %H:%M"), f"P{i:04d}", payee, f"ACCT 10-{i % 4}", f"{300 + (i * 137) % 3900:.2f}",
                     ["Ann Lee", "Raj Patel"][i % 2], f"INV-{5000 + i}"])
    for j in range(6):                                       # six payments to one payee just under 5,000, all approved by its creator
        rows.append([(t0 + timedelta(days=3 * j + 1, hours=4)).strftime("%Y-%m-%d %H:%M"), f"P9{j:03d}", "Elm Services", "ACCT 99-1", f"{4900 + j * 12:.2f}", "Sam Roe", f"INV-{9000 + j}"])
    rows.append(["2026-02-01 10:00", "P7000", "Birch Co", "ACCT 10-1", "810.00", "Ann Lee", "INV-5001"])     # INV-5001 a second time for Birch Co
    rows.append(["2026-02-02 10:00", "P7001", "Fir Trading", "ACCT 10-0", "120.00", "Ann Lee", "INV-7777"])  # Alder's account under another name
    return rows


def call_rows() -> list[list[str]]:
    elm = [r for r in ledger_rows() if r[2] == "Elm Services"]
    calls = [[r[0].replace(" 13:", " 12:") + ":00", "555-0002", "555-0777", "180"] for r in elm]     # one hour before each Elm payment
    return calls + [[f"2026-01-{5 + i % 20:02d} {8 + i % 9:02d}:{(i * 13) % 60:02d}:00", f"555-01{i % 20:02d}", f"555-02{i % 17:02d}", "75"] for i in range(150)]


def to_csv(cols: list[str], rows: list[list[str]]) -> bytes:
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(cols)
    w.writerows(rows)
    return b.getvalue().encode()


def files() -> dict[str, bytes]:
    return {"ledger.csv": to_csv(COLS, ledger_rows()), "vendors.csv": to_csv(*VENDORS), "staff_directory.csv": to_csv(*STAFF),
            "calls.csv": to_csv(CALL_COLS, call_rows()), "policy.txt": POLICY.encode(), "invoice_elm.txt": INVOICE.encode(),
            "mail_1.txt": MAIL_1.encode(), "mail_2.txt": MAIL_2.encode()}


# Fictional message exports in the two layouts phone-extraction tools commonly produce. Not from any real device.
CHAT_COLS = ["#", "Chat #", "Start Time: Date", "From", "To", "Body", "Status", "Platform", "Timestamp: Date", "Timestamp: Time", "Deleted - Instant Message"]
SMS_COLS = ["Date", "Direction", "Number", "Message"]


def chat_rows() -> list[list[str]]:
    a, o = "+15550142 Dana Whitlock", "+15550700 Owner"
    return [["1", "1", "3/1/2026", a, o, "are you home", "Read", "WhatsApp", "3/3/2026", "9:02:11 PM(UTC-5)", ""],
            ["2", "1", "3/1/2026", o, a, "yes why", "Sent", "WhatsApp", "3/3/2026", "9:03:40 PM(UTC-5)", ""],
            ["3", "1", "3/1/2026", a, o, "bring the Elm contract tomorrow", "Read", "WhatsApp", "3/3/2026", "9:01:00 PM(UTC-5)", "Yes"],
            ["4", "1", "3/1/2026", o, a, "ok", "Sent", "WhatsApp", "3/4/2026", "7:15:00 AM(UTC-5)", ""],
            ["5", "2", "3/2/2026", "+15550999", o, "Your parcel is ready", "Read", "SMS", "3/4/2026", "10:00:00 AM(UTC-5)", ""]]


def sms_rows() -> list[list[str]]:
    return [["2026-03-03 21:02", "Incoming", "555-0142", "call me"], ["2026-03-03 21:05", "Outgoing", "555-0142", "in a minute"],
            ["2026-03-03 21:09", "Incoming", "555-0999", "Parcel ready"]]


def message_files() -> dict[str, bytes]:
    return {"chats.csv": to_csv(CHAT_COLS, chat_rows()), "sms.csv": to_csv(SMS_COLS, sms_rows())}
