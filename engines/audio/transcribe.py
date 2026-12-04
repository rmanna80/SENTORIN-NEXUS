"""Local speech-to-text and audio quality assessment.

Providers (all local, no network):
  * faster-whisper  - used when the package is installed AND NEXUS_WHISPER_MODEL_PATH points to
                      a model directory already on disk. Recommended for real use.
  * pocketsphinx    - small bundled US-English acoustic model. Works offline out of the box
                      but has a high word error rate; transcripts are marked accordingly.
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


# ----------------------------------------------------------------------------- providers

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
    if name == "faster-whisper":
        return _whisper(wav), name, version  # pragma: no cover
    if name == "pocketsphinx":
        return _sphinx(wav), name, version
    return [], "none", ""
