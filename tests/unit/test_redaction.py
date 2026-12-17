"""Redaction engine: finds the details it was given however they are spaced, removes them from PDFs for real, and
refuses anything it cannot check."""
import pymupdf

from datasets.synthetic import builders as b
from engines import redaction as rd

M = rd.compile_terms([rd.Term("Maya Ortiz", "protected_person"), rd.Term("555-0142", "contact_detail"), rd.Term("14 Alder Lane", "address"),
                      rd.Term("ab"), rd.Term("José Niño", "protected_person")])


def test_text_is_matched_whatever_the_case_spacing_or_punctuation():
    out, counts = rd.redact_text("MAYA  ORTIZ, of 14 Alder Lane. Call (555) 0142 or 5550142. maya\nortiz; Maya_Ortiz.txt; josé niño", M)
    assert "ortiz" not in out.lower() and "0142" not in out and "alder" not in out.lower() and "niño" not in out
    assert counts == {"protected_person": 4, "contact_detail": 2, "address": 1}
    assert "[REDACTED - protected person]" in out and "[REDACTED - address]" in out


def test_other_words_are_left_alone_and_short_details_are_refused():
    text = "Mayan Ortizes met at 114 Alder Lanes. Ring 15550142 about the cab."
    assert rd.redact_text(text, M) == (text, {})                       # parts of longer words and numbers are not touched
    assert not rd.usable("ab") and not rd.usable("  -  ") and rd.usable("Li Wu") and len(M.patterns) == 4


def test_nested_records_are_redacted_including_keys():
    out = rd.redact_value({"title": "Statement of Maya Ortiz", "c": [{"quote": "at 14 alder lane"}, 3], "Maya Ortiz": None}, M)
    assert out == {"title": "Statement of [REDACTED - protected person]", "c": [{"quote": "at [REDACTED - address]"}, 3], "[REDACTED - protected person]": None}


def test_pdf_text_is_removed_not_covered():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Statement of Maya Ortiz, 14 Alder Lane.")
    page.insert_text((72, 100), "Telephone 555-0142. Seen by Dr Hale.")
    doc.set_metadata({"author": "Maya Ortiz", "title": "Maya Ortiz statement"})
    r = rd.redact_pdf(doc.tobytes(), M)
    assert r.data and r.counts == {"protected_person": 1, "address": 1, "contact_detail": 1}
    back = pymupdf.open(stream=r.data, filetype="pdf")
    text = back[0].get_text()
    assert "Seen by Dr Hale" in text and "Ortiz" not in text and "0142" not in text and "Alder" not in text
    assert not back.metadata.get("author") and b"Ortiz" not in r.data and b"Maya" not in r.data      # nor in the document properties or raw file


def test_a_scanned_pdf_is_withheld_because_it_cannot_be_checked():
    r = rd.redact_pdf(b.scanned_pdf("Statement of Maya Ortiz"), M)
    assert r.data is None and "no readable text layer" in r.reason
    assert rd.redact_pdf(b"not a pdf", M).data is None
