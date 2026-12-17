"""Structured-record checks, e-mail parsing and identifier extraction: pure engines, no database."""
from datetime import datetime, timedelta

from datasets.synthetic.small_records import COLS, ledger_rows
from engines.documents import email as em
from engines.documents import people
from engines.documents.extract import extract_entities
from engines.records import tables as rt


def _ledger():
    return rt.profile("ledger#1", "ledger.csv", COLS, ledger_rows())


def test_profile_reads_column_roles_and_kind():
    t = _ledger()
    assert t.kind == "payments"
    assert t.roles["payment_date"] == "datetime" and t.roles["amount"] == "amount" and t.roles["payee"] == "party"
    assert t.roles["payee_account"] == "account" and t.roles["approved_by"] == "approver" and t.roles["invoice_no"] == "identifier"
    calls = rt.profile("c#1", "calls.csv", ["start_time", "caller", "callee", "duration_seconds"], [["2026-01-05 09:00:00", "555-0101", "555-0102", "60"]] * 3)
    assert calls.kind == "calls" and rt.row_title(calls, calls.rows[0]) == "Call 555-0101 to 555-0102, 60 s"
    assert rt.row_title(t, t.rows[0]).startswith("Payment P0000: Alder Ltd, 300.00 (approved by Ann Lee)")


def test_checks_find_planted_patterns_and_nothing_in_ordinary_rows():
    t = _ledger()
    vendors = rt.profile("vm#1", "vendors.csv", ["vendor", "phone", "created_by", "created_on"],
                         [["Alder Ltd", "555-0001", "Raj Patel", "2024-01-01"], ["Elm Services", "555-0002", "Sam Roe", "2026-01-02"], ["Birch Co", "555-0003", "Kim Yu", "2023-05-05"]])
    staff = rt.profile("dir#1", "directory.csv", ["employee", "desk_phone"], [["Sam Roe", "555-0002"], ["Ann Lee", "555-0009"], ["Raj Patel", "555-0010"]])
    checks = rt.run_checks([t, vendors, staff], stated_limits=[5000])
    by = {}
    for c in checks:
        by.setdefault(c.category, []).append(c)
    assert set(by) == {"amounts_just_below_limit", "duplicate_record_identifier", "shared_account", "shared_phone", "creator_also_approver"}
    lim = by["amounts_just_below_limit"]
    assert len(lim) == 1 and "'Elm Services'" in lim[0].description and "6 of 6" in lim[0].description and "stated in the case documents" in lim[0].description
    assert len(lim[0].rows) == 6 and lim[0].benign and lim[0].verify
    assert len(by["duplicate_record_identifier"]) == 1 and "INV-5001" in by["duplicate_record_identifier"][0].description
    assert "Alder Ltd" in by["shared_account"][0].description and "Fir Trading" in by["shared_account"][0].description
    assert "Elm Services" in by["shared_phone"][0].description and "Sam Roe" in by["shared_phone"][0].description
    # Raj Patel created Alder and approved about half its payments: routine overlap, not reported. Sam Roe approved all of Elm's.
    assert len(by["creator_also_approver"]) == 1 and "'Sam Roe'" in by["creator_also_approver"][0].description
    # the wording describes records; it never characterises a person
    text = " ".join(c.description + c.reason for c in checks).lower()
    assert not any(w in text for w in ("fraud", "suspicious", "guilty", "suspect", "criminal", "launder"))


def test_calls_before_entries_needs_a_real_excess_over_chance():
    t = _ledger()
    elm_times = [rt.parse_dt(r[0]) for r in t.rows if r[2] == "Elm Services"]
    rows = [[(d - timedelta(minutes=25)).strftime("%Y-%m-%d %H:%M:%S"), "555-0002", "555-0777", "120"] for d in elm_times]
    for i in range(200):                                      # background calls between other numbers, all day
        rows.append([(datetime(2026, 1, 5, 8) + timedelta(hours=3 * i, minutes=11 * i % 60)).strftime("%Y-%m-%d %H:%M:%S"), f"555-01{i % 20:02d}", f"555-02{i % 17:02d}", "90"])
    calls = rt.profile("calls#1", "calls.csv", ["start_time", "caller", "callee", "duration_seconds"], rows)
    out = rt.calls_before_entries(calls, t)
    assert len(out) == 1 and "6 of 6 calls between 555-0002 and 555-0777" in out[0].description and "'Elm Services'" in out[0].description
    assert "Fewer than one would be expected" in out[0].description


def test_email_headers_body_and_quoted_text_are_separated():
    text = ("From: Priya Raman <priya@northgate.example>\nTo: Samir Haddad <samir@northgate.example>\nDate: Mon, 16 Feb 2026 10:00:00 -0500\nSubject: RE: Voss contract\n\n"
            "I do not have it either.\n\n> Priya, purchasing has no contract on file.\n> Can you check?\n")
    e = em.parse(text)
    assert e.sender == ("Priya Raman", "priya@northgate.example") and e.recipients[0][0] == "Samir Haddad"
    assert e.subject == "RE: Voss contract" and e.date_iso == "2026-02-16T10:00:00-05:00"
    body_at, quote_at = text.index("I do not"), text.index("> Priya")
    assert em.part_of(e, 0, 40) == "header" and em.part_of(e, body_at, body_at + 20) == "body" and em.part_of(e, quote_at, quote_at + 30) == "quoted"
    assert em.parse("INCIDENT REPORT\n\nOn 2026-03-14 the officer arrived.\nFrom: the north gate.") is None


def test_identifiers_are_extracted_and_person_names_only_when_switched_on():
    text = "Dana Whitlock said the vendor line is 555-0127; write to elena@voss.example. Paid to ACCT 4471-0092-18."
    off = {(e.type, e.normalized) for e in extract_entities(text)}
    assert ("phone", "5550127") in off and ("email_address", "elena@voss.example") in off and ("account", "4471009218") in off
    assert not any(t == "person" for t, _ in off)
    on = {(e.type, e.normalized) for e in extract_entities(text, persons=True)}
    assert ("person", "dana whitlock") in on
    # organisations, places and headings are not read as people; an account number is not read as a telephone number
    assert not [h for h in people.find("Northgate Supply paid Kestrel Logistics. Internal Audit noted Lantern Quay. ACCT 7730-4418-02.") if h.kind in ("person", "phone")]
    known = people.find_known("Whitlock told me so.", {"dana whitlock": "Dana Whitlock"}, {"whitlock": "dana whitlock"})
    assert [(h.key, h.rule) for h in known] == [("dana whitlock", "unique-surname")]


def test_shared_caption_text_is_not_a_scene_match_but_a_real_repeat_still_is():
    from datasets.synthetic import builders as B
    from engines.vision import analysis as va

    cap = [((120, 140), "NORTHGATE SUPPLY DOCK 3", 44), ((700, 620), "CAMERA 02  2026-03-01", 30)]
    boxes = [(100, 125, 640, 75), (690, 610, 420, 55)]
    a, b = B.scene(seed=101, texts=cap), B.scene(seed=202, texts=cap)       # different scenes, identical overlay text
    args = lambda x, y: (x, y, va.perceptual_hashes(x)["phash"], va.perceptual_hashes(y)["phash"], va.descriptor(x), va.descriptor(y))  # noqa: E731
    assert va.compare_pair(*args(a, b), text_a=boxes, text_b=boxes).relation == "none"
    a2 = a.crop((20, 10, 1260, 850))                                         # the same scene, reframed
    shifted = [(x - 20, y - 10, w, h) for x, y, w, h in boxes]
    assert va.compare_pair(*args(a, a2), text_a=boxes, text_b=shifted).relation in ("near_duplicate", "same_scene_candidate")


def test_role_labels_and_qualified_columns_introduce_people():
    """Report labels ("Victim:", "Suspect", "named by the victim as") and qualified person columns (registered_owner)
    were missed until the second-source corpus showed it; words after such a label that are not a name still are not."""
    def names(text):
        return [(h.text, h.rule) for h in people.find(text) if h.kind == "person"]

    assert names("Victim: Mary Ivanova, DOB 12/12/1978.") == [("Mary Ivanova", "role")]
    assert names("Victim Daniel Hernandez was re-interviewed.") == [("Daniel Hernandez", "role")]
    assert names("wearing a green parka. Named by the victim as Margaret Thompson.") == [("Margaret Thompson", "role")]
    assert names("row 1: plate=SYN-9404; registered_owner=John Perez; owner_address=5097 Marrowgate St") == [("John Perez", "column")]
    assert names("Suspect described as wearing a hoodie. Victim Services Unit notified. Driver Safety Program.") == []
    assert names("Identified as Main Street Bakery. owner_address: Quillon Street") == []


def test_csv_title_and_comment_lines_are_not_read_as_rows(tmp_path):
    """Exports often open with a title or '#' banner; sniffing the delimiter over it used to split every row on spaces."""
    from engines.documents.parse import csv_table_start, parse_csv

    f = tmp_path / "vehicles.csv"
    f.write_text("# SYNTHETIC - FICTIONAL DATA\nplate,make,registered_owner\nSYN-1,Ford,John Perez\nSYN-2,Kia,Ana Lee\n# end of export\n")
    page = parse_csv(f).pages[0]
    assert page.tables[0]["columns"] == ["plate", "make", "registered_owner"]
    assert page.tables[0]["rows"] == [["SYN-1", "Ford", "John Perez"], ["SYN-2", "Kia", "Ana Lee"]]
    assert page.text.startswith("[before the table] # SYNTHETIC") and page.text.endswith("[comment line] # end of export")
    calls = "Call detail records for 555-0100\nExported 2026-01-02\n\ndate;from;to\n2026-01-01;555-0101;555-0102\n2026-01-01;555-0101;555-0103\n"
    start, sep = csv_table_start(calls)
    assert calls[start:].startswith("date;from;to") and sep == ";"
    assert csv_table_start("a,b\n1,2\n") == (0, ",")
    assert csv_table_start('id,desc\n1,"a, b, c"\n2,"d, e"\n') == (0, ",")
    assert csv_table_start("name\nAlice\nBob\n") == (0, None)          # one column: left to the reader, as before
    assert csv_table_start("#,Chat #,From,To\n1,1,a,b\n2,1,b,a\n") == (0, ",")   # extraction exports call column one "#"
