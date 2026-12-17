"""Behaviour changed after testing on real public data (docs/REAL_DATA.md). Each test reproduces, with small
made-up rows, a failure first seen on a real ledger, mailbox or scan."""
from PIL import Image

from engines.documents import email as em
from engines.records import tables as rt


def test_budget_categories_are_not_parties_or_bank_accounts_and_the_payee_is_the_vendor():
    cols = ["ID NUMBER", "FISCAL YEAR", "DEPARTMENT NAME", "VENDOR NAME", "TRANSACTION DATE", "DOLLAR AMOUNT", "FUND NAME", "ACCOUNT NAME", "ACCOUNT CODE",
            "TRANSACTION ID", "FISCAL MONTH NUMBER", "DATA SOURCE", "CONTRACT NAME"]
    rows = [[str(i), "2012", ["AGING", "FIRE", "POLICE"][i % 3], f"VENDOR {i % 40}", f"{1 + i % 12:02d}/{1 + i % 27:02d}/2011", f"${100 + (i * 37) % 5000}.00", "GENERAL FUND",
             "OFFICE AND ADMINISTRATIVE", ["6010", "2130", "3040"][i % 3], f"AD{i:08d}", str(1 + i % 12), "FMS", ""] for i in range(300)]
    t = rt.profile("x#1", "ledger.csv", cols, rows)
    assert t.kind == "payments" and t.columns[t.party_index] == "VENDOR NAME"
    for c in ("FISCAL YEAR", "DEPARTMENT NAME", "FUND NAME", "ACCOUNT NAME", "ACCOUNT CODE", "FISCAL MONTH NUMBER"):
        assert t.roles[c] == "category", c
    assert "DATA SOURCE" not in t.roles and t.roles["TRANSACTION ID"] == "identifier"
    # every department uses the same three budget codes: that is how the column works, not three "shared accounts"
    assert not [c for c in rt.run_checks([t], []) if c.category.startswith("shared_")]


def test_a_heading_whose_values_do_not_fit_falls_through_to_the_next_reading():
    t = rt.profile("x#1", "p.csv", ["payment_id", "payment_date", "Expenditure", "Date"],
                   [[f"P{i:04d}", "2026-01-05 09:00", f"${10 + i}.50", "07/22/2013 12:00:00 AM"] for i in range(30)])
    assert t.roles == {"payment_id": "identifier", "payment_date": "datetime", "Expenditure": "amount", "Date": "datetime"}
    assert rt.parse_dt("07/22/2013 12:00:00 AM").year == 2013 and rt.parse_dt("14-Mar-2026").month == 3 and rt.parse_dt("March 14, 2026").day == 14


def _ledger(elm_amounts):
    rows = [[f"2026-01-{1 + i % 27:02d}", ["Alder", "Birch", "Cedar"][i % 3], f"{200 + (i * 53) % 3000:.2f}"] for i in range(150)]
    rows += [[f"2026-{1 + j:02d}-03", "Elm Rentals", a] for j, a in enumerate(elm_amounts)]
    return rt.profile("x#1", "l.csv", ["date", "payee", "amount"], rows)


def test_a_standing_charge_is_not_reported_as_amounts_under_a_limit_unless_a_document_states_the_limit():
    rent = ["4967.00"] * 9                                   # the same figure every month: a lease
    assert not rt.amounts_below_threshold(_ledger(rent))
    stated = rt.amounts_below_threshold(_ledger(rent), stated=[5000])
    assert len(stated) == 1 and "take 1 different value." in stated[0].description and stated[0].severity == "high"
    varied = [f"{4800 + 21 * j:.2f}" for j in range(9)]      # nine different figures, all just under 5,000
    out = rt.amounts_below_threshold(_ledger(varied))
    assert len(out) == 1 and "9 of 9 amounts for 'Elm Rentals'" in out[0].description and "take 9 different values" in out[0].description


def test_internet_format_mail_with_folded_and_extra_headers():
    text = ("Message-ID: <1.2.JavaMail.x@thyme>\nDate: Tue, 18 Jul 2000 03:19:00 -0700 (PDT)\nFrom: lorna.b@corp.example\n"
            "To: rockey.s@corp.example, kent.m@corp.example, \n\tjohn.d@corp.example\nSubject: Conference Watch -\n 07-15-00\nMime-Version: 1.0\n"
            "Content-Type: text/plain; charset=us-ascii\nX-From: Lorna B\nX-Folder: \\\\Inbox\n\nSee the attached list.\n\n"
            "-----Original Message-----\nFrom: someone.else@corp.example\nSent: Monday\nSubject: earlier\n\nOlder text here.\n")
    e = em.parse(text)
    assert e.sender == ("Lorna B", "lorna.b@corp.example") and [a for _, a in e.recipients] == ["rockey.s@corp.example", "kent.m@corp.example", "john.d@corp.example"]
    assert e.subject == "Conference Watch - 07-15-00" and e.date_iso == "2000-07-18T03:19:00-07:00"
    body = text.index("See the attached")
    assert text[e.header_end:].startswith("\nSee the attached") or e.header_end == body - 1
    assert em.part_of(e, text.index("X-Folder"), text.index("X-Folder") + 8) == "header"          # extra headers are not body text
    assert em.part_of(e, body, body + 10) == "body" and em.part_of(e, text.index("Older text"), text.index("Older text") + 10) == "quoted"
    # a report that merely starts with a "Word:" line is not mail
    assert em.parse("Subject: theft\n\nThe unit was found open.") is None and em.parse("Note: see below\nRef: 12\nItem: drill\n\ntext") is None


def test_very_large_scans_are_reduced_for_the_whole_image_pass(monkeypatch):
    from engines.vision import ocr

    seen = []
    monkeypatch.setattr(ocr, "scene_engine", lambda: ("pp-ocrv3", "test"))
    monkeypatch.setattr(ocr, "_lines_pp", lambda img, floor, ox, oy, scale, source: seen.append((source, img.size, scale)) or [])
    _, stats = ocr.ocr_image(Image.new("RGB", (4961, 7016), (255, 255, 255)))
    full = [s for s in seen if s[0] == "full"]
    assert len(full) == 1 and max(full[0][1]) == ocr.FULL_PASS_MAX_SIDE and 0.39 < full[0][2] < 0.41 and stats["upscale"] == 1.0
    seen.clear()
    ocr.ocr_image(Image.new("RGB", (900, 600), (255, 255, 255)))
    assert seen[0] == ("full", (900, 600), 1.0)                 # ordinary photographs are read as before


def test_title_rows_above_a_ruled_pdf_table_are_not_the_header(tmp_path):
    import pymupdf

    from engines.documents import parse

    doc = pymupdf.open()
    page = doc.new_page()
    grid = [["FOREST LABS DISCLOSURE REPORT", "", ""], ["Calendar Year - 2012", "", ""], ["Physician", "City", "Amount"], ["A. Smith", "Tulsa", "120.00"], ["B. Jones", "Reno", "75.50"]]
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            page.insert_text((45 + c * 170, 75 + r * 20), cell, fontsize=9)
    for r in range(len(grid) + 1):
        page.draw_line((40, 62 + r * 20), (550, 62 + r * 20), width=0.5)
    for c in range(4):
        page.draw_line((40 + c * 170, 62), (40 + c * 170, 62 + len(grid) * 20), width=0.5)
    p = tmp_path / "t.pdf"
    p.write_bytes(doc.tobytes())
    t = parse.parse_pdf(p).pages[0].tables[0]
    assert t["columns"] == ["Physician", "City", "Amount"] and t["rows"] == [["A. Smith", "Tulsa", "120.00"], ["B. Jones", "Reno", "75.50"]]
