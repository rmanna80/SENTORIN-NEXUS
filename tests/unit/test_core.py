import hashlib
import io

import numpy as np
import pytest

from engines.anomalies import stats
from engines.metadata.filetype import sniff
from nexus_core.storage import Vault, VaultError
from security.encryption import generate_key_b64, load_vault_key
from security.envelope import KeyRing
from tests import helpers as H


def test_sniff_by_content_not_name(tmp_path):
    cases = {"a.jpg": (H.jpeg(H.scene()), "jpeg"), "b.png": (H.png(H.scene(size=(200, 160))), "png"), "c.pdf": (H.pdf(["x"]), "pdf"),
             "d.docx": (H.docx(["x"]), "docx"), "e.txt": (b"hello world", "txt"), "f.csv": (b"a,b\n1,2\n", "csv"),
             "g.json": (b'{"a": 1}', "json"), "h.wav": (H.speech_wav("test"), "wav")}
    for name, (data, expected) in cases.items():
        p = tmp_path / name
        p.write_bytes(data)
        assert sniff(p, name).type == expected, name
    disguised = tmp_path / "photo.jpg"
    disguised.write_bytes(H.pdf(["x"]))
    assert sniff(disguised, "photo.jpg").type == "pdf"
    exe = tmp_path / "x.jpg"
    exe.write_bytes(b"MZ\x90\x00" + b"\x00" * 200)
    assert sniff(exe, "x.jpg") is None
    bad_json = tmp_path / "x.json"
    bad_json.write_bytes(b"{not json")
    assert sniff(bad_json, "x.json") is None


@pytest.mark.parametrize("encrypted", [False, True])
def test_vault_write_once_hash_and_encryption(tmp_path, encrypted):
    v = Vault(tmp_path / "v", KeyRing(load_vault_key(generate_key_b64()))) if encrypted else Vault(tmp_path / "v", configured=False)
    data = b"original evidence " * 100
    tmp, sha, size = v.spool(io.BytesIO(data), 10_000_000)
    assert sha == hashlib.sha256(data).hexdigest() and size == len(data)
    key = v.put_original(tmp, sha)
    on_disk = (v.root / key).read_bytes()
    assert (on_disk != data) == encrypted
    assert (on_disk[:4] == b"NXV2") == encrypted
    assert (sha not in key) == encrypted  # encrypted vaults name files by an HMAC, not the content hash
    assert v.get(key) == data and v.verify_original(key, sha) == (True, sha)
    # write-once: a second put of different bytes under the same key does not replace the object
    other = tmp_path / "other"
    other.write_bytes(b"tampered")
    v.put_original(other, sha)
    assert v.get(key) == data
    assert oct((v.root / key).stat().st_mode)[-3:] == "440"
    # tampering on disk is detected
    p = v.root / key
    p.chmod(0o640)
    raw = bytearray(p.read_bytes())
    raw[-1] ^= 1
    p.write_bytes(bytes(raw))
    assert v.verify_original(key, sha)[0] is False


def test_vault_limits_and_path_escape(tmp_path):
    v = Vault(tmp_path / "v", configured=False)
    with pytest.raises(VaultError):
        v.spool(io.BytesIO(b"x" * 2000), 1000)
    assert list((v.root / "incoming").iterdir()) == []
    with pytest.raises(VaultError):
        v.get("../../etc/passwd")


def test_robust_outliers_require_both_tests():
    vals = [(i, float(v)) for i, v in enumerate([100, 102, 98, 101, 99, 103, 97, 100, 101, 5000])]
    out = stats.robust_outliers(vals)
    assert [o["row"] for o in out] == [9] and out[0]["far_out"]
    assert stats.robust_outliers([(i, 5.0) for i in range(10)]) == []
    assert stats.robust_outliers([(i, float(v)) for i, v in enumerate([10, 11, 12, 13, 14, 15, 16, 17, 18, 19])]) == []


def test_numeric_columns_skip_identifiers():
    cols = ["invoice_id", "amount", "note"]
    rows = [[str(1000 + i), f"${100 + i}.00", "ok"] for i in range(10)]
    assert list(stats.numeric_columns(cols, rows)) == ["amount"]


def test_isolation_forest_is_deterministic():
    rng = np.random.default_rng(0)
    m = rng.normal(0, 1, (200, 4))
    m[17] = [9, 9, 9, 9]
    a, b = stats.isolation_forest_rows(m), stats.isolation_forest_rows(m)
    assert a == b and a[0][0] == 17
    assert stats.isolation_forest_rows(m[:10]) == []
