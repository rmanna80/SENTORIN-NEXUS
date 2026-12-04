"""Local speech-to-text and audio quality assessment.

Providers, in order of preference (all local, no network at run time):
  * whisper-onnx    - OpenAI Whisper tiny.en (MIT) as int8 ONNX, run with sherpa-onnx (Apache-2.0).
                      Files are pinned by SHA-256 and fetched by scripts/fetch_models.py. English only.
                      Whisper returns no timestamps in this runtime, so audio is first split at
                      pauses by an energy-based voice-activity detector and each span is decoded
                      separately; segment times are therefore span boundaries.
  * faster-whisper  - used when the package is installed AND NEXUS_WHISPER_MODEL_PATH points to a
                      model directory already on disk (larger / multilingual models). Not exercised in CI.
  * pocketsphinx    - bundled small acoustic model; very high word error rate. Last resort only.
  * none            - transcription is skipped and the evidence is marked "requires review".

Nothing here analyses tone, emotion, stress or hesitation, by design.
"""
from __future__ import annotations

import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from nexus_core.config import get_settings


@dataclass
class Segment:
    t_start: float
    t_end: float
    text: str
    confidence: float | None  # raw engine value; meaning documented per provider


def to_wav16k(src: Path, dst: Path) -> None:
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                        "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True, timeout=3600)
    if p.returncode != 0 or not dst.exists():
        raise RuntimeError(f"ffmpeg audio extraction failed: {p.stderr[-300:]}")


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return data, sr


def audio_quality(samples: np.ndarray, sr: int) -> dict:
    if samples.size == 0:
        return {"duration_s": 0.0, "issues": ["empty audio stream"]}
    x = samples.astype(np.float32) / 32768.0
    frame = max(1, int(0.03 * sr))
    n = len(x) // frame
    rms = np.sqrt((x[: n * frame].reshape(n, frame) ** 2).mean(axis=1) + 1e-12) if n else np.array([float(np.sqrt((x ** 2).mean()))])
    db = 20 * np.log10(rms + 1e-9)
    noise, speech = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    clipped = float((np.abs(samples.astype(np.int32)) >= 32700).mean())
    silence = float((db < -50).mean())
    issues = []
    if speech - noise < 12:
        issues.append("low dynamic range between quiet and loud frames (noisy or very quiet recording)")
    if clipped > 0.001:
        issues.append("clipping detected")
    if speech < -40:
        issues.append("very low signal level")
    if silence > 0.9:
        issues.append("mostly silence")
    return {"duration_s": round(len(x) / sr, 2), "sample_rate": sr, "rms_dbfs": round(float(20 * np.log10(np.sqrt((x ** 2).mean()) + 1e-9)), 1),
            "p10_dbfs": round(noise, 1), "p90_dbfs": round(speech, 1), "estimated_snr_db": round(speech - noise, 1),
            "clipped_fraction": round(clipped, 5), "silence_fraction": round(silence, 3), "issues": issues}


# ----------------------------------------------------------------------------- voice activity segmentation

def speech_spans(samples: np.ndarray, sr: int, min_pause_s: float = 0.35, max_span_s: float = 24.0, pad_s: float = 0.15) -> list[tuple[float, float]]:
    """Energy-based spans of speech: (start_s, end_s). Deterministic; no model involved."""
    if samples.size == 0:
        return []
    x = samples.astype(np.float32) / 32768.0
    frame = int(0.03 * sr)
    n = len(x) // frame
    if n == 0:
        return [(0.0, len(x) / sr)]
    db = 20 * np.log10(np.sqrt((x[: n * frame].reshape(n, frame) ** 2).mean(axis=1) + 1e-12) + 1e-9)
    thr = max(float(np.percentile(db, 10)) + 9.0, -50.0)
    voiced = db > thr
    spans: list[list[int]] = []
    gap = int(min_pause_s / 0.03)
    start, last = None, None
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            last = i
        elif start is not None and i - last > gap:
            spans.append([start, last])
            start = None
    if start is not None:
        spans.append([start, last])
    out: list[tuple[float, float]] = []
    max_frames = int(max_span_s / 0.03)
    for a, b in spans:
        while b - a > max_frames:  # very long uninterrupted speech: cut at the quietest frame in the back half of the window
            window = db[a + max_frames // 2: a + max_frames]
            cut = a + max_frames // 2 + int(np.argmin(window))
            out.append((a * 0.03, cut * 0.03))
            a = cut
        out.append((a * 0.03, (b + 1) * 0.03))
    dur = len(x) / sr
    return [(round(max(0.0, s - pad_s), 2), round(min(dur, e + pad_s), 2)) for s, e in out if e - s >= 0.2]


# ----------------------------------------------------------------------------- providers

WHISPER_DIR = "whisper-tiny.en"
WHISPER_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-tiny.en.tar.bz2"
WHISPER_FILES = {
    "tiny.en-encoder.int8.onnx": "0ce578b827c94a961aacb8fa14b02f096504b337e5c94be37c36238cbe3e8bc6",
    "tiny.en-decoder.int8.onnx": "06c0e6ff6348d427e51839219d1c886c18cfdf411e629e33f5e1679bff9c1527",
    "tiny.en-tokens.txt": "306cd27f03c1a714eca7108e03d66b7dc042abe8c258b44c199a7ed9838dd930",
}
WHISPER_LICENSE = "MIT (model), Apache-2.0 (sherpa-onnx runtime)"
_whisper_checked: dict[str, bool] = {}
_whisper_rec = None


def _whisper_onnx_available() -> tuple[bool, str]:
    import hashlib

    try:
        import sherpa_onnx  # noqa: F401
    except Exception:
        return False, "sherpa-onnx package not installed"
    d = get_settings().models_dir / WHISPER_DIR
    for name, sha in WHISPER_FILES.items():
        f = d / name
        if not f.exists():
            return False, f"model file missing: {f} (run scripts/fetch_models.py)"
        key = str(f)
        if key not in _whisper_checked:
            _whisper_checked[key] = hashlib.sha256(f.read_bytes()).hexdigest() == sha
        if not _whisper_checked[key]:
            return False, f"checksum mismatch: {name}"
    return True, f"{d.name} (pinned SHA-256 verified)"


def _whisper_onnx(wav: Path) -> list[Segment]:
    global _whisper_rec
    import sherpa_onnx

    if _whisper_rec is None:
        d = get_settings().models_dir / WHISPER_DIR
        _whisper_rec = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(d / "tiny.en-encoder.int8.onnx"), decoder=str(d / "tiny.en-decoder.int8.onnx"),
            tokens=str(d / "tiny.en-tokens.txt"), num_threads=2, language="en", task="transcribe")
    samples, sr = read_wav(wav)
    x = samples.astype(np.float32) / 32768.0
    out = []
    for start, end in speech_spans(samples, sr):
        stream = _whisper_rec.create_stream()
        stream.accept_waveform(sr, x[int(start * sr): int(end * sr)])
        _whisper_rec.decode_stream(stream)
        text = " ".join(stream.result.text.split())
        if text and any(c.isalnum() for c in text):
            out.append(Segment(start, end, text, None))
    return out


def _whisper_available() -> tuple[bool, str]:
    s = get_settings()
    try:
        import faster_whisper  # noqa: F401
    except Exception:
        return False, "faster-whisper package not installed"
    if not s.whisper_model_path or not Path(s.whisper_model_path).exists():
        return False, "NEXUS_WHISPER_MODEL_PATH not set or model directory missing"
    return True, f"model dir {s.whisper_model_path}"


def _sphinx_available() -> tuple[bool, str]:
    try:
        import pocketsphinx  # noqa: F401

        return True, "bundled en-us acoustic model"
    except Exception as e:
        return False, f"pocketsphinx not importable: {e}"


def provider() -> tuple[str, str, str]:
    """(provider, version, detail). provider == 'none' when transcription is unavailable."""
    want = get_settings().stt_provider
    if want in ("auto", "whisper-onnx"):
        ok, detail = _whisper_onnx_available()
        if ok:
            from importlib.metadata import version

            return "whisper-onnx", f"whisper tiny.en int8 ONNX (sherpa-onnx {version('sherpa-onnx')})", detail
        if want == "whisper-onnx":
            return "none", "", detail
    if want in ("auto", "faster-whisper"):
        ok, detail = _whisper_available()
        if ok:
            import faster_whisper

            return "faster-whisper", f"faster-whisper {faster_whisper.__version__} / {Path(get_settings().whisper_model_path).name}", detail
        if want == "faster-whisper":
            return "none", "", detail
    if want in ("auto", "pocketsphinx"):
        ok, detail = _sphinx_available()
        if ok:
            from importlib.metadata import version

            return "pocketsphinx", f"pocketsphinx {version('pocketsphinx')} / en-us", detail
        return "none", "", detail
    return "none", "", "speech-to-text disabled by configuration"


def _whisper(wav: Path) -> list[Segment]:  # pragma: no cover - requires a local model that is not shipped
    from faster_whisper import WhisperModel

    model = WhisperModel(get_settings().whisper_model_path, device="auto", compute_type="auto", local_files_only=True)
    segs, _ = model.transcribe(str(wav), vad_filter=True, beam_size=5)
    return [Segment(round(s.start, 2), round(s.end, 2), s.text.strip(), round(float(s.avg_logprob), 3)) for s in segs if s.text.strip()]


def _sphinx(wav: Path, gap_s: float = 0.7, max_len_s: float = 15.0) -> list[Segment]:
    from pocketsphinx import Decoder

    samples, sr = read_wav(wav)
    dec = Decoder(samprate=float(sr))
    dec.start_utt()
    raw = samples.tobytes()
    for i in range(0, len(raw), 32000):
        dec.process_raw(raw[i:i + 32000], False, False)
    dec.end_utt()
    frate = 100.0
    words = [(s.word, s.start_frame / frate, s.end_frame / frate) for s in dec.seg()
             if not s.word.startswith("<") and not s.word.startswith("[")]
    segs: list[Segment] = []
    cur: list[tuple[str, float, float]] = []
    for w in words:
        if cur and (w[1] - cur[-1][2] > gap_s or w[2] - cur[0][1] > max_len_s):
            segs.append(Segment(round(cur[0][1], 2), round(cur[-1][2], 2), " ".join(x[0].split("(")[0] for x in cur), None))
            cur = []
        cur.append(w)
    if cur:
        segs.append(Segment(round(cur[0][1], 2), round(cur[-1][2], 2), " ".join(x[0].split("(")[0] for x in cur), None))
    return segs


def transcribe(wav: Path) -> tuple[list[Segment], str, str]:
    name, version, _ = provider()
    if name == "whisper-onnx":
        return _whisper_onnx(wav), name, version
    if name == "faster-whisper":
        return _whisper(wav), name, version  # pragma: no cover
    if name == "pocketsphinx":
        return _sphinx(wav), name, version
    return [], "none", ""
