"""Source-dependency detection: repetition is not corroboration."""
from engines.reasoning import dependencies as D

A = "The night supervisor saw the dock floodlights flicker repeatedly before the shift handover. Nobody else was in the yard during the perimeter walk."
NOTICE = "FICTIONAL DEMONSTRATION DOCUMENT prepared for testing the software and for no other purpose."


def test_shared_sentences_group_documents_and_independent_wording_does_not():
    r = D.analyse([("p1", "e1", A), ("p2", "e2", "Supplemental report. " + A), ("p3", "e3", "The floodlights at the dock were faulty, the supervisor said.")])
    assert r.groups == [["e1", "e2"]]
    assert r.independent_count(["e1", "e2", "e3"]) == 2 and r.independent_count(["e1", "e2"]) == 1
    link = r.links[0]
    assert link.kind == "shared_text" and len(link.shared) == 2 and "floodlights flicker" in link.shared[0]["sentence"]


def test_letterhead_present_in_most_documents_is_not_copying():
    docs = [(f"p{i}", f"e{i}", NOTICE + f" Entry {i}: an unrelated routine matter was recorded by clerk number {i} today.") for i in range(6)]
    assert D.analyse(docs).groups == []


def test_stated_derivation_has_direction_and_changed_values_never_link_alone():
    names = {"e1": ("EV-0001", "statement.txt"), "e2": ("EV-0002", "memo.txt")}
    r = D.analyse([("p1", "e1", "I locked the gate."), ("p2", "e2", "As recorded in statement.txt, the gate had been locked.")], names)
    assert [(ln.kind, ln.a, ln.b) for ln in r.links] == [("derived_from", "e2", "e1")] and r.groups == [["e1", "e2"]]
    s1 = "The contractor invoiced the sum of 1250 dollars for the camera repair at the warehouse on the quay."
    s2 = "The repair was requested by the facilities office after the storm damaged the housing of the camera."
    # same wording with a different number is not, alone, evidence of copying ...
    assert D.analyse([("p1", "e1", s1), ("p2", "e2", s1.replace("1250", "2150"))]).groups == []
    # ... but next to a word-for-word sentence it is reported as a copy whose value changed
    r = D.analyse([("p1", "e1", s1 + " " + s2), ("p2", "e2", s1.replace("1250", "2150") + " " + s2)])
    assert r.groups == [["e1", "e2"]] and [x["values_differ"] for x in r.links[0].shared] == [False, True]


def test_short_generic_sentence_alone_is_not_a_link():
    r = D.analyse([("p1", "e1", "The officer arrived at the scene at night."), ("p2", "e2", "The officer arrived at the scene at night.")])
    assert r.groups == []


def test_timeline_interval_end_reflects_source_precision():
    from datetime import UTC, datetime

    from agents.timeline_analyst import interval_end

    d = datetime(2026, 3, 14, tzinfo=UTC)
    assert interval_end(d, "day") == datetime(2026, 3, 15, tzinfo=UTC) and interval_end(d, "hour") == datetime(2026, 3, 14, 1, tzinfo=UTC)
    assert interval_end(datetime(2026, 12, 1, tzinfo=UTC), "month") == datetime(2027, 1, 1, tzinfo=UTC)
    assert interval_end(d, "minute") is None and interval_end(None, "day") is None
