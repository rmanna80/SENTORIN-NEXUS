"""The second-source multi-case corpus (datasets/synthetic/corpus) and its scoring."""
import hashlib
import json

from datasets.synthetic.corpus import LABEL
from datasets.synthetic.corpus.render import generate
from evaluations.run_corpus import score


def test_the_corpus_is_reproducible_and_labelled(tmp_path):
    a = generate(5, 2, tmp_path / "a")
    b = generate(5, 2, tmp_path / "b")
    assert [f["sha256"] for f in a["files"]] == [f["sha256"] for f in b["files"]]
    assert [f["sha256"] for f in generate(6, 2, tmp_path / "c")["files"]] != [f["sha256"] for f in a["files"]]
    for f in a["files"]:
        data = (tmp_path / "a" / f["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == f["sha256"]
    gt = json.loads((tmp_path / "a" / "ground_truth.json").read_text())
    assert gt["label"] == LABEL and len(gt["cases"]) == 2
    for p in gt["people"]:  # fictional by construction: reserved 555-01xx numbers and reserved e-mail domains
        assert p["phone"] is None or "555-01" in p["phone"]
        assert p["email"] is None or p["email"].endswith((".example.com", "@example.com", "@example.org", ".test"))


def test_scoring_counts_only_what_the_text_shows():
    gt = {"people": [{"ref": "P1", "first": "Ada", "last": "Quill", "phone": "(202) 555-0101", "email": "ada@example.org"},
                     {"ref": "P2", "first": "Bo", "last": "Reyes", "phone": "(202) 555-0102", "email": None}],
          "cases": [{"ref": "C1", "officer": "Ofc. Lin", "detective": "Det. Moss", "participants": [{"person_ref": "P1"}, {"person_ref": "P2"}]}]}
    texts = {"C1": "Statement of Ada Quill, (202) 555-0101. Reyes was not present."}
    index = {"C1": [{"kind": "person", "key": "ada quill"}, {"kind": "phone", "key": "+12025550101"},
                    {"kind": "phone", "key": "+12025559999"}, {"kind": "person", "key": "main street"}]}
    r = score(gt, index, texts)
    assert r["recall"]["person_full_name"] == {"found": 1, "expected": 1, "recall": 1.0}  # Bo Reyes's full name is not in the text
    assert r["recall"]["person_surname"]["expected"] == 2 and r["recall"]["person_surname"]["found"] == 1
    assert r["recall"]["phone"] == {"found": 1, "expected": 1, "recall": 1.0}  # P2's phone is not in the text
    assert r["recall"]["email_address"]["expected"] == 0
    assert r["precision"]["phone_listed"] == {"listed": 2, "in_ground_truth": 1, "precision": 0.5}
    assert r["precision"]["person_listed"]["precision"] == 0.5
