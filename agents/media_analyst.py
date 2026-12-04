"""Audio and video intelligence pipelines (local)."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from agents.common import add_derived, add_passage, model_run, observe
from agents.vision_analyst import _examine_pixels
from engines.audio import transcribe as stt
from engines.metadata.extract import media_metadata
from engines.metadata.filetype import T
from engines.video import frames as vf
from engines.vision import analysis as va
from nexus_core.config import get_settings
from nexus_core.models import AudioSegment, Evidence, EvidenceMetadata, VideoFrame
from nexus_core.storage import Vault


def _transcribe_into(db: Session, vault: Vault, ev: Evidence, src: Path, job_id: str | None, review: list[str],
                     has_audio: bool = True) -> dict:
    if not has_audio:
        return {"segments": 0}
    work = Path(tempfile.mkdtemp(dir=vault.root / "incoming"))
    try:
        wav = work / "audio16k.wav"
        try:
            stt.to_wav16k(src, wav)
        except RuntimeError as e:
            observe(db, ev, kind="processing_limitation", classification="unknown", method="ffmpeg", text=str(e))
            review.append("audio stream could not be decoded")
            return {"segments": 0}
        add_derived(db, vault, ev, kind="audio_extract", name="audio16k.wav", data=wav.read_bytes(),
                    media_type="audio/wav", params={"sample_rate": 16000, "channels": 1, "codec": "pcm_s16le"})
        samples, sr = stt.read_wav(wav)
        q = stt.audio_quality(samples, sr)
        observe(db, ev, kind="audio_quality", method="rms/percentile-analysis", data=q,
                text="Audio quality: " + (", ".join(q["issues"]) if q.get("issues") else "no level/clipping issues at configured thresholds")
                + f" (duration {q.get('duration_s')} s, estimated SNR {q.get('estimated_snr_db')} dB)")
        name, version, detail = stt.provider()
        if name == "none":
            observe(db, ev, kind="processing_limitation", classification="unknown", method="stt",
                    text=f"No local speech-to-text engine is available ({detail}); no transcript was produced.")
            review.append("no transcript: speech-to-text engine unavailable")
            return {"segments": 0, "quality": q}
        with model_run(db, ev, model=name, version=version, task="speech_to_text", job_id=job_id):
            segs, name, version = stt.transcribe(wav)
        for i, s in enumerate(segs):
            p = add_passage(db, ev, s.text, source_kind="transcript", method=f"machine-transcript/{version}", ordinal=i,
                            locator={"t_start": s.t_start, "t_end": s.t_end, "machine_transcribed": True})
            db.add(AudioSegment(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, ordinal=i, t_start=s.t_start,
                                t_end=s.t_end, machine_text=s.text, engine_confidence=s.confidence,
                                method=f"machine-transcript/{version}", passage_id=p.id))
        if name == "pocketsphinx":
            observe(db, ev, kind="processing_limitation", classification="unknown", method=version,
                    text="Transcript produced by the bundled small acoustic model, which has a high word error rate. "
                         "Treat every segment as unverified until an investigator has corrected it against the audio.")
            review.append("machine transcript from low-accuracy engine: investigator correction required")
        elif segs:
            observe(db, ev, kind="processing_limitation", classification="unknown", method=version,
                    text="Machine transcript. Names, numbers and unclear speech are frequently mis-transcribed; segment times are pause-to-pause "
                         "span boundaries. Verify against the original audio before relying on any quotation.")
            review.append("machine transcript: verify against original audio before relying on quotations")
        if not segs:
            observe(db, ev, kind="inconclusive", classification="unknown", method=version,
                    text="No speech was recognised in this recording.")
        return {"segments": len(segs), "stt": version, "quality": q}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def process_audio(db: Session, vault: Vault, ev: Evidence, job_id: str | None = None) -> dict:
    review: list[str] = []
    src = vault.materialize(ev.storage_key, suffix=T[ev.detected_type].extensions[0])
    try:
        meta = media_metadata(src)
        db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="ffprobe", data=meta))
        _container_observations(db, ev, meta)
        res = _transcribe_into(db, vault, ev, src, job_id, review)
    finally:
        src.unlink(missing_ok=True)
    return {"review": review, **res}


def _container_observations(db: Session, ev: Evidence, meta: dict) -> None:
    ct = (meta.get("tags") or {}).get("creation_time")
    if ct:
        observe(db, ev, kind="container_time", classification="extracted_metadata", method="ffprobe",
                text=f"Container creation_time = {ct} (set by the recording or exporting device/software; not necessarily the time of the events recorded)",
                data={"value": ct})


def process_video(db: Session, vault: Vault, ev: Evidence, job_id: str | None = None, heartbeat=None) -> dict:
    s = get_settings()
    review: list[str] = []
    src = vault.materialize(ev.storage_key, suffix=T[ev.detected_type].extensions[0])
    work = Path(tempfile.mkdtemp(dir=vault.root / "incoming"))
    try:
        meta = media_metadata(src)
        db.add(EvidenceMetadata(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source="ffprobe", data=meta))
        _container_observations(db, ev, meta)
        streams = meta.get("streams", [])
        if not any(st.get("type") == "video" for st in streams):
            observe(db, ev, kind="processing_limitation", classification="unknown", method="ffprobe",
                    text="No decodable video stream was found in this file.")
            return {"review": ["no decodable video stream"], "frames": 0}
        frames, fps = vf.sample_frames(src, work, meta.get("duration_s"), s.max_video_frames)
        n_scenes = vf.segment_scenes(frames)
        key_count = 0
        scene_summ: dict[int, dict] = {}
        for f in frames:
            if heartbeat:
                heartbeat()
            data = f.path.read_bytes()
            key, _ = vault.put_derived(ev.id, f"frame_{f.index:06d}.jpg", data)
            row = VideoFrame(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, frame_index=f.index,
                             timestamp_s=f.timestamp_s, is_keyframe=f.keyframe, scene_index=f.scene, storage_key=key, phash=f.phash)
            db.add(row)
            db.flush()
            if f.keyframe:
                key_count += 1
                im = va.load_rgb(data)
                summ = _examine_pixels(db, ev, im, job_id=job_id, frame_id=row.id, light=True, ordinal_base=f.index * 1000,
                                       locator_extra={"frame_id": row.id, "frame_index": f.index, "t_start": f.timestamp_s})
                agg = scene_summ.setdefault(f.scene, {"t": f.timestamp_s, "objects": {}, "texts": [], "frame_id": row.id})
                for lab, n in summ.get("objects", {}).items():
                    agg["objects"][lab] = max(agg["objects"].get(lab, 0), n)
                agg["texts"] += [t for t in summ.get("texts", []) if t not in agg["texts"]]
        for scene, agg in sorted(scene_summ.items()):
            objs = ", ".join(f"up to {n} x {lab} in a single keyframe" for lab, n in sorted(agg["objects"].items())) or "no objects above threshold"
            txt = ("; readable text: " + "; ".join(agg["texts"][:8])) if agg["texts"] else ""
            add_passage(db, ev, f"Automated description of {ev.evidence_number} scene {scene + 1} (from {agg['t']} s): {objs}{txt}.",
                        source_kind="description", method="template-composition-of-keyframe-detector-outputs",
                        ordinal=900_000 + scene, locator={"t_start": agg["t"], "frame_id": agg["frame_id"], "scene": scene})
        dups = vf.duplicate_segments(frames)
        observe(db, ev, kind="video_profile", method="ffmpeg-sampling+hsv-histogram-scene-detection",
                text=f"Sampled {len(frames)} frame(s) at {fps:.3f} fps; {n_scenes} scene(s); {key_count} keyframe(s) analysed; "
                     f"{len(dups)} candidate repeated segment(s).",
                data={"sample_fps": fps, "frames": len(frames), "scenes": n_scenes, "keyframes": key_count,
                      "duplicate_segments": dups, "duration_s": meta.get("duration_s")})
        if meta.get("duration_s") and len(frames) >= s.max_video_frames:
            review.append("video sampled below 1 fps because of the frame budget; short events between samples may be missed")
        has_audio = any(st.get("type") == "audio" for st in streams)
        res = _transcribe_into(db, vault, ev, src, job_id, review, has_audio=has_audio)
        if not has_audio:
            observe(db, ev, kind="video_audio", method="ffprobe", text="This video has no audio stream.")
    finally:
        src.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
    return {"review": review, "frames": len(frames), "scenes": n_scenes, "keyframes": key_count, "duplicate_segments": len(dups),
            "transcript_segments": res.get("segments", 0)}
