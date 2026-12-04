"""Phase 4: audio transcription, video frame analysis, multimedia search, geospatial data."""
import pytest

from engines.audio import transcribe as stt
from engines.video import frames as vf
from tests import helpers as H
from tests.conftest import drain, new_case, upload

API = "/api/v1"
SPOKEN = "the delivery truck arrived at the north gate. the driver opened the cargo door."


@pytest.fixture(scope="module")
def case(client, alice):
    c = new_case(client, alice, "MEDIA-1", "Media case")
    wav = H.speech_wav(SPOKEN)
    a, b = H.scene(51, texts=[((60, 60), "GATE 7 NORTH", 70)]), H.scene(52, texts=[((60, 300), "LOADING BAY 3", 70)])
    video = H.video_mp4([a, a, b, b, a, a], seconds_each=2.0, audio_wav=wav, creation_time="2026-03-14T22:10:00Z")
    silent = H.video_mp4([H.scene(53)], seconds_each=2.0)
    items = upload(client, alice, c["id"], [("interview.wav", wav), ("cctv.mp4", video), ("silent.mp4", silent),
                                            ("photo_gps.jpg", H.jpeg(H.scene(54), gps=(35.2271, -80.8431))),
                                            ("note.txt", b"SURVEY NOTE (FICTIONAL)\n\nMarker placed at 35.227300, -80.843500 near 1200 Harbor Road.\n")])
    c["items"] = {i["original_filename"]: i for i in items}
    c["wav"] = wav
    drain()
    return c


def detail(client, h, item):
    return client.get(f"{API}/evidence/{item['id']}", headers=h).json()


def test_audio_is_transcribed_locally_with_timestamps_and_marked_unverified(client, alice, case):
    d = detail(client, alice, case["items"]["interview.wav"])
    assert d["status"] == "requires_review" and "verify against original audio" in d["status_detail"]
    tr = client.get(f"{API}/evidence/{d['id']}/transcript", headers=alice).json()
    assert tr["items"] and "unverified machine transcription" in tr["note"]
    words = " ".join(s["machine_text"] for s in tr["items"]).lower().split()
    expected = set(SPOKEN.replace(".", "").split())
    recall = len(expected & set(words)) / len(expected)
    words = [w.strip(".,").lower() for w in words]
    recall = len(expected & set(words)) / len(expected)
    assert recall >= 0.8, f"word recall {recall:.2f}: {words}"     # real local model on synthetic speech
    assert all(s["t_end"] > s["t_start"] >= 0 and s["corrected_text"] is None and "whisper tiny.en" in s["method"] for s in tr["items"])
    kinds = {o["kind"] for o in d["observations"]}
    assert {"audio_quality", "processing_limitation"} <= kinds
    q = next(o for o in d["observations"] if o["kind"] == "audio_quality")["data"]
    assert q["duration_s"] > 2 and q["sample_rate"] == 16000
    assert {v["kind"] for v in d["versions"]} == {"audio_extract"}
    assert client.get(f"{API}/evidence/{d['id']}/view", headers=alice).content == case["wav"]


def test_no_voice_stress_or_emotion_analysis_exists(client, alice, case):
    d = detail(client, alice, case["items"]["interview.wav"])
    # no observation kind, data field or method relates to affect, stress or veracity
    names = {o["kind"] for o in d["observations"]} | {k for o in d["observations"] for k in o["data"]} | {o["method"] for o in d["observations"]}
    assert not any(w in n.lower() for n in names for w in ("decept", "stress", "emotion", "hesitat", "truth", "lie", "sentiment", "affect"))


def test_transcript_correction_keeps_machine_text_and_updates_search(client, alice, case):
    ev = case["items"]["interview.wav"]
    seg = client.get(f"{API}/evidence/{ev['id']}/transcript", headers=alice).json()["items"][0]
    fixed = "The delivery truck arrived at the north gate (corrected against audio)."
    r = client.patch(f"{API}/evidence/{ev['id']}/transcript/{seg['id']}", json={"corrected_text": fixed}, headers=alice).json()
    assert r["corrected_text"] == fixed and r["machine_text"] == seg["machine_text"] and r["corrected_by"]
    s = client.get(f"{API}/search", params={"q": "corrected against audio", "case_id": case["id"]}, headers=alice).json()["passages"]
    assert s and s[0]["source_kind"] == "transcript" and s[0]["locator"]["machine_transcribed"] is False and s[0]["locator"]["t_start"] >= 0
    custody = client.get(f"{API}/chain-of-custody", params={"evidence_id": ev["id"]}, headers=alice).json()["items"]
    assert any(c["action"] == "annotation" and c["context"]["type"] == "transcript_correction" for c in custody)


def test_video_frames_scenes_keyframes_ocr_and_audio(client, alice, case):
    d = detail(client, alice, case["items"]["cctv.mp4"])
    prof = next(o for o in d["observations"] if o["kind"] == "video_profile")["data"]
    assert 11 <= prof["frames"] <= 13 and prof["scenes"] == 3 and prof["keyframes"] >= 3 and abs(prof["duration_s"] - 12) < 1.5
    fr = client.get(f"{API}/evidence/{d['id']}/frames", headers=alice).json()["items"]
    assert [f["frame_index"] for f in fr] == list(range(len(fr))) and fr[0]["is_keyframe"] and fr[0]["timestamp_s"] == 0
    changes = [f["timestamp_s"] for f in fr if f["is_keyframe"] and f["frame_index"] > 0]
    assert any(3 <= t <= 5 for t in changes) and any(7 <= t <= 9 for t in changes)          # scene cuts near 4 s and 8 s
    img = client.get(f"{API}/evidence/{d['id']}/frames/{fr[0]['id']}/image", headers=alice)
    assert img.status_code == 200 and img.content[:3] == b"\xff\xd8\xff"
    texts = {r["text"] for r in d["regions"]}
    assert any("GATE 7 NORTH" in t for t in texts) and any("LOADING BAY 3" in t for t in texts)
    assert all(r["frame_id"] for r in d["regions"])                                         # every reading points at its original frame
    # the first scene returns at the end: reported as a candidate repeated segment, not a conclusion
    assert prof["duplicate_segments"] and prof["duplicate_segments"][0]["second_start_s"] >= 7
    tr = client.get(f"{API}/evidence/{d['id']}/transcript", headers=alice).json()["items"]
    assert tr, "audio track of the video was transcribed"
    meta = next(m for m in d["metadata"] if m["source"] == "ffprobe")["data"]
    assert meta["tags"]["creation_time"].startswith("2026-03-14T22:10:00") and {s["type"] for s in meta["streams"]} == {"video", "audio"}
    assert any(o["kind"] == "container_time" and "not necessarily the time of the events" in o["text"] for o in d["observations"])


def test_multimedia_search_reaches_frames_and_citations_open_them(client, alice, case):
    s = client.get(f"{API}/search", params={"q": "LOADING BAY 3", "case_id": case["id"]}, headers=alice).json()["passages"]
    hit = next(p for p in s if p["filename"] == "cctv.mp4" and p["source_kind"] == "image_ocr")
    assert hit["locator"]["frame_id"] and hit["locator"]["t_start"] >= 3 and "bbox" in hit["locator"]
    a = client.post(f"{API}/chat", json={"case_id": case["id"], "question": "Where does the text LOADING BAY 3 appear?"}, headers=alice).json()
    cit = [c for st in a["statements"] for c in st["citations"] if c["evidence_kind"] == "video"]
    assert cit and cit[0]["locator"]["frame_id"]


def test_silent_video_and_no_tracking_or_identification(client, alice, case):
    d = detail(client, alice, case["items"]["silent.mp4"])
    assert any(o["kind"] == "video_audio" for o in d["observations"])
    assert client.get(f"{API}/evidence/{d['id']}/transcript", headers=alice).json()["items"] == []
    full = str(detail(client, alice, case["items"]["cctv.mp4"])).lower()
    assert not any(w in full for w in ("track_id", "face", "identity", "biometric"))


def test_geo_returns_only_documented_positions(client, alice, case):
    g = client.get(f"{API}/geo", params={"case_id": case["id"]}, headers=alice).json()
    by = {p["source"]: p for p in g["points"]}
    assert set(by) == {"exif-gps", "document-text"} and len(g["points"]) == 2
    assert abs(by["exif-gps"]["lat"] - 35.2271) < 1e-3 and by["exif-gps"]["classification"] == "extracted_metadata"
    assert by["document-text"]["lon"] == -80.8435 and by["document-text"]["passage_id"] and by["document-text"]["classification"] == "reported_statement"
    assert all(p["uncertainty"] for p in g["points"])
    assert g["addresses"] and "not geocoded" in g["addresses"][0]["uncertainty"]


def test_engine_units():
    assert stt.audio_quality(__import__("numpy").zeros(16000, dtype="int16"), 16000)["issues"]
    f = [vf.Frame(i, float(i), None, h) for i, h in enumerate(["ff00ff00ff00ff00"] * 2 + ["00ff00ff00ff00ff"] * 2 + ["ff00ff00ff00ff00"] * 2)]
    assert vf.duplicate_segments(f, min_run=2) and not vf.duplicate_segments([vf.Frame(i, float(i), None, "ff00ff00ff00ff00") for i in range(8)])
