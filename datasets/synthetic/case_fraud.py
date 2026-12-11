"""Second fictional case: "Northgate Supply" - a procurement-fraud style file.

Deliberately different from Lantern Quay: mostly communications and structured records (payment ledger, vendor
master, call log, message export, e-mail threads with quoted replies), written to stress the parts of the system
the first case barely touches. Everything is invented: people, companies, numbers, accounts (555 numbers,
.example domains). Deterministic for a given seed.

    python -m datasets.synthetic.case_fraud            # writes datasets/synthetic/generated_fraud/
"""
from __future__ import annotations

import csv
import io
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from datasets.synthetic import builders as B

OUT = Path(__file__).resolve().parent / "generated_fraud"
NOTICE = "FICTIONAL DEMONSTRATION RECORD - NOT A REAL PERSON, COMPANY OR ACCOUNT"

STAFF = {  # name: (role, phone, email)
    "Dana Whitlock": ("accounts payable clerk", "555-0114", "dana.whitlock@northgate.example"),
    "Marcus Ilves": ("operations manager", "555-0127", "marcus.ilves@northgate.example"),
    "Priya Raman": ("financial controller", "555-0131", "priya.raman@northgate.example"),
    "Tom Okafor": ("warehouse lead", "555-0142", "tom.okafor@northgate.example"),
    "Samir Haddad": ("internal auditor", "555-0155", "samir.haddad@northgate.example"),
    "Grace Lindqvist": ("purchasing officer", "555-0163", "grace.lindqvist@northgate.example"),
    "Owen Batista": ("receiving clerk", "555-0178", "owen.batista@northgate.example"),
    "Helen Achterberg": ("payroll administrator", "555-0186", "helen.achterberg@northgate.example"),
}
VENDORS = {  # name: (account, phone, contact, email)
    "Voss Industrial Services": ("ACCT 4471-0092-18", "555-0199", "Elena Voss", "elena@vossindustrial.example"),
    "Kestrel Logistics": ("ACCT 7730-4418-02", "555-0203", "Ravi Menon", "billing@kestrel-logistics.example"),
    "Brightline Packaging": ("ACCT 2204-9917-45", "555-0211", "Joan Feld", "accounts@brightline.example"),
    "Harrow Pallet Co": ("ACCT 6619-2030-77", "555-0224", "Luis Ortega", "luis@harrowpallet.example"),
    "Meridian Forklift Repair": ("ACCT 8052-1146-31", "555-0238", "Anna Kowal", "service@meridianforklift.example"),
    "Calder Cleaning Supply": ("ACCT 3390-7781-06", "555-0245", "Ben Sutter", "orders@caldercleaning.example"),
    "Pinecrest Electrical": ("ACCT 5127-6604-93", "555-0259", "Mei Tanaka", "mei@pinecrest-electrical.example"),
    "Tallow & Finch Safety": ("ACCT 9408-3325-50", "555-0262", "Karl Finch", "karl@tallowfinch.example"),
    "Rookwood Fuel": ("ACCT 1876-5540-29", "555-0277", "Sana Qureshi", "invoices@rookwoodfuel.example"),
    "Aldgate Office Goods": ("ACCT 6045-8812-64", "555-0284", "Petra Novak", "petra@aldgateoffice.example"),
}
THRESHOLD = 5000  # payments at or above this need the controller's approval (stated in the policy memo)
THEORY = ("Voss Industrial Services was set up by Dana Whitlock. Payments to Voss Industrial Services were kept under 5000 dollars "
          "so the controller would not review them. Marcus Ilves did not know about the Voss payments.")


def _csv(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode()


def _txt(*paras: str) -> bytes:
    return ("\n\n".join((NOTICE, *paras)) + "\n").encode()


def build(seed: int = 7) -> tuple[dict[str, bytes], dict]:
    r = random.Random(seed)
    files: dict[str, bytes] = {}
    gt: dict = {"case": {"case_number": "DEMO-NG-0002", "title": "Northgate Supply - payment irregularities (fictional)",
                         "description": "Fictional procurement-records case for testing. Every person, company, number and account is invented.",
                         "category": "payment irregularities (fictional)",
                         "context": "Fictional scenario: payments to a newly created vendor at a supply company, January to March 2026. All evidence is synthetic."},
                "theory": THEORY, "notice": NOTICE, "seed": seed}
    day0 = datetime(2026, 1, 5, 8, 0)
    others = [v for v in VENDORS if v != "Voss Industrial Services"]

    # ---- payment ledger -------------------------------------------------------------------------------
    pay, pid = [], 1000
    for i in range(560):
        d = day0 + timedelta(days=r.randrange(0, 84), hours=r.randrange(0, 9), minutes=r.randrange(0, 60))
        v = r.choice(others)
        amt = round(r.choice([r.uniform(120, 900), r.uniform(900, 3800), r.uniform(5200, 9800)]), 2)
        appr = "Priya Raman" if amt >= THRESHOLD else r.choice(["Dana Whitlock", "Grace Lindqvist"])
        pay.append([d, f"P{pid + i}", v, VENDORS[v][0], amt, appr, f"INV-{r.randrange(20000, 29999)}", r.choice(["supplies", "service call", "monthly", "repair", "delivery"])])
    voss_days = [22, 24, 25, 29, 31, 32, 36, 38, 39]          # nine payments in under three weeks, each just under the threshold
    voss = []
    for k, dd in enumerate(voss_days):
        d = day0 + timedelta(days=dd, hours=7 + k % 3, minutes=15)
        amt = round(4900 + r.uniform(5, 95), 2)
        row = [d, f"P{3000 + k}", "Voss Industrial Services", VENDORS["Voss Industrial Services"][0], amt, "Dana Whitlock", f"INV-4{k:04d}", "facility service"]
        pay.append(row)
        voss.append(row)
    dup = [day0 + timedelta(days=47, hours=3), "P3100", "Harrow Pallet Co", VENDORS["Harrow Pallet Co"][0], 1840.00, "Grace Lindqvist", "INV-27731", "pallets"]
    pay += [dup, [dup[0] + timedelta(days=6), "P3101", *dup[2:]]]   # same invoice paid twice
    pay.append([day0 + timedelta(days=60, hours=2), "P3200", "Pinecrest Electrical", VENDORS["Pinecrest Electrical"][0], 48500.00, "Priya Raman", "INV-28810", "switchboard replacement"])
    # an employee reimbursement paid into the same account as a vendor
    pay.append([day0 + timedelta(days=52, hours=4), "P3300", "Dana Whitlock (expense claim)", VENDORS["Kestrel Logistics"][0], 612.40, "Grace Lindqvist", "EXP-0092", "expense reimbursement"])
    pay.sort(key=lambda x: x[0])
    files["ledger_payments_2026Q1.csv"] = _csv(["payment_date", "payment_id", "payee", "payee_account", "amount", "approved_by", "invoice_no", "memo"],
                                               [[p[0].strftime("%Y-%m-%d %H:%M"), *p[1:]] for p in pay])

    # ---- vendor master --------------------------------------------------------------------------------
    vm = []
    for v, (acct, phone, contact, email) in VENDORS.items():
        made = day0 - timedelta(days=r.randrange(200, 900))
        by = r.choice(["Grace Lindqvist", "Priya Raman"])
        if v == "Voss Industrial Services":
            made, by, phone = day0 + timedelta(days=7), "Dana Whitlock", STAFF["Marcus Ilves"][1]   # vendor phone = an employee's number
        vm.append([v, acct, phone, contact, email, by, made.strftime("%Y-%m-%d")])
    files["vendor_master.csv"] = _csv(["vendor", "bank_account", "phone", "contact", "email", "created_by", "created_on"], vm)

    # An ordinary record an investigator would ask for: who sits at which desk telephone.
    files["staff_directory.csv"] = _csv(["employee", "role", "desk_phone", "email"], [[n, role, ph, em] for n, (role, ph, em) in STAFF.items()])

    # ---- call log -------------------------------------------------------------------------------------
    nums = [s[1] for s in STAFF.values()] + [v[1] for v in VENDORS.values()] + [f"555-03{n:02d}" for n in range(40)]
    calls = []
    for _ in range(860):
        d = day0 + timedelta(days=r.randrange(0, 84), hours=r.randrange(0, 10), minutes=r.randrange(0, 60), seconds=r.randrange(0, 60))
        a, b = r.sample(nums, 2)
        calls.append([d, a, b, r.randrange(8, 900)])
    for row in voss:    # a short call between the operations manager's number and the Voss contact number before each Voss payment
        d = row[0] - timedelta(minutes=r.randrange(20, 55))
        calls.append([d, STAFF["Marcus Ilves"][1], VENDORS["Voss Industrial Services"][1], r.randrange(60, 240)])
    calls.sort(key=lambda x: x[0])
    files["call_log_desk_phones.csv"] = _csv(["start_time", "caller", "callee", "duration_seconds"], [[c[0].strftime("%Y-%m-%d %H:%M:%S"), *c[1:]] for c in calls])

    # ---- message export -------------------------------------------------------------------------------
    chatter = ["Running late, start without me.", "Can you send the dock schedule?", "Truck 4 is back.", "Lunch at noon?", "Forklift 2 needs charging.",
               "Inventory count moved to Thursday.", "Who has the gate key?", "Signed for the pallets.", "Printer on floor 2 is jammed again.", "Thanks, got it."]
    msgs = []
    names = list(STAFF)
    for _ in range(230):
        d = day0 + timedelta(days=r.randrange(0, 84), hours=r.randrange(0, 11), minutes=r.randrange(0, 60))
        a, b = r.sample(names, 2)
        msgs.append([d, a, b, r.choice(chatter)])
    planted = [(21, "Marcus Ilves", "Dana Whitlock", "Keep each Voss invoice under five thousand so it does not go to Priya."),
               (21, "Dana Whitlock", "Marcus Ilves", "Understood. I will split the facility service into separate invoices."),
               (33, "Marcus Ilves", "Dana Whitlock", "Elena says the next three are ready. Same as before."),
               (40, "Dana Whitlock", "Marcus Ilves", "Samir asked for the Voss contract. I do not have one."),
               (41, "Marcus Ilves", "Dana Whitlock", "Tell him purchasing has it.")]
    for dd, a, b, t in planted:
        msgs.append([day0 + timedelta(days=dd, hours=2, minutes=5 + len(t) % 40), a, b, t])
    msgs.sort(key=lambda x: x[0])
    files["messages_export.csv"] = _csv(["timestamp", "sender", "recipient", "text"], [[m[0].strftime("%Y-%m-%d %H:%M"), *m[1:]] for m in msgs])

    # ---- e-mail threads with quoted replies -----------------------------------------------------------
    def email(n: int, when: datetime, frm: str, to: str, subject: str, body: str, quoted: str = "") -> None:
        fe = STAFF[frm][2] if frm in STAFF else frm
        te = STAFF[to][2] if to in STAFF else to
        q = ("\n\n" + "\n".join("> " + ln for ln in quoted.splitlines())) if quoted else ""
        files[f"email_{n:03d}.txt"] = (f"{NOTICE}\nFrom: {frm} <{fe}>\nTo: {to} <{te}>\nDate: {when.strftime('%a, %d %b %Y %H:%M:%S')} -0500\n"
                                       f"Subject: {subject}\n\n{body}{q}\n").encode()

    n = 1
    b1 = "Samir, the Voss Industrial Services contract is held by purchasing. Dana set the vendor up in January after Marcus asked for a facility service provider."
    email(n, day0 + timedelta(days=41, hours=3), "Priya Raman", "Samir Haddad", "Voss contract", b1)
    n += 1
    b2 = "Priya, purchasing has no Voss Industrial Services contract on file. Grace confirms she never raised a purchase order for them."
    email(n, day0 + timedelta(days=42, hours=1), "Samir Haddad", "Priya Raman", "RE: Voss contract", b2, b1)
    n += 1
    b3 = "Then who approved nine payments? None of them came to me. Every one is under the 5000 dollar approval limit."
    email(n, day0 + timedelta(days=42, hours=2), "Priya Raman", "Samir Haddad", "RE: RE: Voss contract", b3, b2 + "\n" + "\n".join("> " + x for x in b1.splitlines()))
    n += 1
    email(n, day0 + timedelta(days=43, hours=4), "Marcus Ilves", "Samir Haddad", "Voss", "Samir, I have never dealt with Voss Industrial Services directly and I have not spoken with anyone there. Dana handles the vendors.")
    n += 1
    email(n, day0 + timedelta(days=44, hours=1), "Dana Whitlock", "Samir Haddad", "Voss invoices", "Samir, Marcus asked me to add Voss Industrial Services as a vendor on 12 January. He gave me the bank details himself.")
    n += 1
    email(n, day0 + timedelta(days=46, hours=5), "Grace Lindqvist", "Samir Haddad", "Harrow invoice", "Samir, invoice INV-27731 from Harrow Pallet Co was paid on 21 February and again on 27 February. The second payment looks like a duplicate.")
    n += 1
    routine = ["Please confirm the delivery window for next week.", "The quarterly stock count is scheduled for the last Friday of the month.",
               "Reminder: timesheets are due by noon on Monday.", "The loading dock door 3 sensor has been repaired.", "Fuel cards must be returned to the office each evening.",
               "Updated safety signage arrives on Wednesday.", "Please route all new vendor requests through purchasing."]
    while n <= 46:
        a, b = r.sample(names, 2)
        body = r.choice(routine)
        prev = r.choice(routine) if r.random() < 0.5 else ""
        email(n, day0 + timedelta(days=r.randrange(0, 84), hours=r.randrange(0, 9), minutes=r.randrange(0, 60)), a, b, r.choice(["Schedule", "Reminder", "Dock", "RE: Schedule", "Stock count"]), body, prev)
        n += 1

    # ---- invoices -------------------------------------------------------------------------------------
    for k, row in enumerate(voss):
        amount = row[4] if k != 4 else round(row[4] - 900, 2)       # one invoice total differs from the amount paid
        inv_date = (row[0] - timedelta(days=1)).strftime("%Y-%m-%d") if k != 6 else (row[0] + timedelta(days=3)).strftime("%Y-%m-%d")  # one invoice dated after payment
        files[f"{row[6]}_voss.txt"] = _txt(f"INVOICE {row[6]}", f"Vendor: Voss Industrial Services. Contact: Elena Voss, telephone {VENDORS['Voss Industrial Services'][1]}.",
                                           f"Invoice date: {inv_date}.", f"Bill to: Northgate Supply. Description: facility service, visit {k + 1}.",
                                           f"Total due: ${amount:,.2f}. Remit to {VENDORS['Voss Industrial Services'][0]}.")
    for k in range(14):
        v = r.choice(others)
        files[f"INV-2{6000 + k}_{v.split()[0].lower()}.txt"] = _txt(f"INVOICE INV-2{6000 + k}", f"Vendor: {v}. Contact: {VENDORS[v][2]}, telephone {VENDORS[v][1]}.",
                                                                     f"Invoice date: {(day0 + timedelta(days=r.randrange(0, 80))).strftime('%Y-%m-%d')}.",
                                                                     f"Total due: ${r.uniform(200, 4200):,.2f}. Remit to {VENDORS[v][0]}.")

    # ---- interviews, memos, policy --------------------------------------------------------------------
    files["policy_payment_approval.pdf"] = B.pdf([f"{NOTICE}\n\nPAYMENT APPROVAL POLICY\n\nAny single payment of 5000 dollars or more requires approval by the financial controller.\n\n"
                                                  "A new vendor must be requested through purchasing and supported by a signed contract or purchase order.\n\n"
                                                  "The person who creates a vendor record must not approve payments to that vendor."], title="Payment approval policy")
    files["interview_ilves.txt"] = _txt("INTERVIEW NOTES - Marcus Ilves, operations manager", "Interview held on 2026-03-02 at 10:00.",
                                        "Mr Ilves stated that he has never spoken with Elena Voss by telephone.", "He stated that Dana Whitlock chose Voss Industrial Services without consulting him.",
                                        "He stated that he was on leave from 2026-01-26 to 2026-01-30.")
    files["interview_whitlock.txt"] = _txt("INTERVIEW NOTES - Dana Whitlock, accounts payable clerk", "Interview held on 2026-03-02 at 14:00.",
                                           "Ms Whitlock stated that Marcus Ilves asked her to add Voss Industrial Services as a vendor on 2026-01-12.",
                                           "She stated that Marcus Ilves told her to keep each invoice below the approval limit.",
                                           "She stated that she approved nine payments to Voss Industrial Services.")
    files["interview_raman.txt"] = _txt("INTERVIEW NOTES - Priya Raman, financial controller", "Interview held on 2026-03-03 at 09:30.",
                                        "Ms Raman stated that she approved no payment to Voss Industrial Services.", "She stated that eight payments to Voss Industrial Services were made.",
                                        "She stated that the approval limit is 5000 dollars.")
    files["interview_okafor.txt"] = _txt("INTERVIEW NOTES - Tom Okafor, warehouse lead", "Interview held on 2026-03-03 at 11:15.",
                                         "Mr Okafor stated that he never saw anyone from Voss Industrial Services on site.", "He stated that no facility service visit was logged at the gate in February.")
    files["interview_lindqvist.docx"] = B.docx([NOTICE, "INTERVIEW NOTES - Grace Lindqvist, purchasing officer", "Interview held on 2026-03-04 at 13:00.",
                                                "Ms Lindqvist stated that purchasing holds no contract for Voss Industrial Services.",
                                                "She stated that invoice INV-27731 from Harrow Pallet Co was paid twice."], title="Interview notes")
    files["audit_memo_haddad.txt"] = _txt("INTERNAL AUDIT MEMO - Samir Haddad", "Date: 2026-03-05.",
                                          "Nine payments were made to Voss Industrial Services between 2026-01-27 and 2026-02-13.",
                                          "Each payment was below the 5000 dollar approval limit and each was approved by Dana Whitlock, who also created the vendor record.",
                                          "The vendor master lists the Voss Industrial Services telephone number as 555-0127.",
                                          "A copy of the gate log is attached as Attachment B.")   # Attachment B is not in the file set
    files["gate_log_february.csv"] = _csv(["date", "time_in", "visitor", "company", "host"],
                                          [[(day0 + timedelta(days=27 + i)).strftime("%Y-%m-%d"), f"{8 + i % 8:02d}:{(i * 7) % 60:02d}", r.choice(["R. Menon", "L. Ortega", "A. Kowal", "B. Sutter", "K. Finch"]),
                                            r.choice(others), r.choice(names)] for i in range(40)])

    # ---- photographs and audio ------------------------------------------------------------------------
    labels = ["NORTHGATE SUPPLY DOCK 3", "INV-40004 PAID", "GATE LOG FEB", "VOSS INDUSTRIAL", "ACCT 4471-0092-18", "PALLET HP-2291", "RECEIVED 12 JAN", "CABINET B-17"]
    for i in range(14):
        im = B.scene(seed=100 + i, texts=[((120 + 40 * (i % 5), 140 + 30 * (i % 4)), labels[i % len(labels)], 44), ((700, 620), f"PHOTO NG-{i + 1:02d}", 30)])
        files[f"photo_ng_{i + 1:02d}.jpg"] = B.jpeg(im, exif_dt=(day0 + timedelta(days=58, minutes=7 * i)).strftime("%Y:%m:%d %H:%M:%S"))
    files["voicemail_ilves.wav"] = B.speech_wav("This is Marcus. Tell Elena the next three invoices are fine. Keep them small. Call me after two.")
    files["voicemail_haddad.wav"] = B.speech_wav("Samir Haddad, internal audit. I need the Voss contract and the purchase order by Friday.")

    gt["files"] = sorted(files)
    gt["planted"] = {
        "structuring": {"payee": "Voss Industrial Services", "payments": len(voss), "each_below": THRESHOLD, "ids": [v[1] for v in voss]},
        "duplicate_invoice": {"invoice_no": "INV-27731", "payment_ids": ["P3100", "P3101"]},
        "outlier_payment": {"payment_id": "P3200", "amount": 48500.00},
        "shared_account": {"account": VENDORS["Kestrel Logistics"][0], "payees": ["Kestrel Logistics", "Dana Whitlock (expense claim)"]},
        "vendor_phone_is_employee_phone": {"vendor": "Voss Industrial Services", "phone": STAFF["Marcus Ilves"][1], "employee": "Marcus Ilves"},
        "self_approval": {"vendor": "Voss Industrial Services", "created_by": "Dana Whitlock", "approved_by": "Dana Whitlock"},
        "calls_before_payments": {"a": STAFF["Marcus Ilves"][1], "b": VENDORS["Voss Industrial Services"][1], "count": len(voss)},
        "statement_vs_records": ["Ilves: never spoke with Elena Voss by telephone (call log shows 9 calls between 555-0127 and 555-0199)",
                                 "Raman: eight payments (ledger and Whitlock: nine)"],
        "missing": ["Attachment B (gate log copy) referenced in audit_memo_haddad.txt", "Voss contract / purchase order"],
        "invoice_vs_ledger_amount": voss[4][6], "invoice_dated_after_payment": voss[6][6],
        "names": sorted(list(STAFF) + [v[2] for v in VENDORS.values()]),
    }
    return files, gt


def generate(out: Path = OUT, seed: int = 7) -> dict:
    files, gt = build(seed)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    (out / "ground_truth.json").write_text(json.dumps(gt, indent=1), encoding="utf-8")
    return gt


if __name__ == "__main__":
    g = generate(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
    print(f"{len(g['files'])} fictional files written")
