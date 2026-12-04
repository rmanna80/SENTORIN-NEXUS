"""Video frame sampling, scene-change detection, keyframe selection, duplicate-segment detection.

No tracking of any kind is implemented: frames are analysed independently and nothing
associates a detection in one frame with a detection in another."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import imagehash
import numpy as np
from PIL import Image


@dataclass
class Frame:
    index: int
    timestamp_s: float
    path: Path
    phash: str
    scene: int = 0
    keyframe: bool = False
    scene_change_score: float = 0.0


def sample_frames(video: Path, out_dir: Path, duration_s: float | None, max_frames: int) -> tuple[list[Frame], float]:
    """Sample at 1 fps, or slower so that at most ``max_frames`` frames are extracted."""
    fps = 1.0
    if duration_s and duration_s * fps > max_frames:
        fps = max_frames / duration_s
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-an", "-vf", f"fps={fps:.6f}",
                        "-frames:v", str(max_frames), "-q:v", "2", str(out_dir / "f_%06d.jpg")],
                       capture_output=True, text=True, timeout=7200)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg frame extraction failed: {p.stderr[-300:]}")
    frames = []
    for i, f in enumerate(sorted(out_dir.glob("f_*.jpg"))):
        with Image.open(f) as im:
            frames.append(Frame(i, round(i / fps, 3), f, str(imagehash.phash(im))))
    return frames, fps


def _hist(path: Path) -> np.ndarray:
    img = cv2.imread(str(path))
    hsv = cv2.cvtColor(cv2.resize(img, (160, 90)), cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1], None, [24, 8], [0, 180, 0, 256])
    return cv2.normalize(h, None).flatten()


def segment_scenes(frames: list[Frame], threshold: float = 0.45, periodic_every: int = 30) -> int:
    """Marks scene indices and keyframes in place. A scene change is declared when the
    histogram correlation distance to the previous sampled frame exceeds ``threshold``."""
    scene, prev, since_key = 0, None, 0
    for f in frames:
        h = _hist(f.path)
        if prev is None:
            f.keyframe = True
        else:
            dist = 1.0 - float(cv2.compareHist(prev, h, cv2.HISTCMP_CORREL))
            f.scene_change_score = round(dist, 3)
            if dist > threshold:
                scene += 1
                f.keyframe = True
                since_key = 0
        since_key += 1
        if since_key >= periodic_every:
            f.keyframe = True
            since_key = 0
        f.scene = scene
        prev = h
    return scene + 1


def duplicate_segments(frames: list[Frame], min_run: int = 3, max_dist: int = 4) -> list[dict]:
    """Find non-adjacent runs of sampled frames that repeat earlier content (looped or re-inserted footage).
    Static scenes also repeat, so results are candidates and say so."""
    def same(a: Frame, b: Frame) -> bool:
        return bin(int(a.phash, 16) ^ int(b.phash, 16)).count("1") <= max_dist

    out, n, used = [], len(frames), set()
    for i in range(n):
        for j in range(i + min_run + 1, n):
            if (i, j) in used or not same(frames[i], frames[j]):
                continue
            k = 0
            while i + k < j and j + k < n and same(frames[i + k], frames[j + k]):
                used.add((i + k, j + k))
                k += 1
            # ignore runs explained by an unchanging scene (all frames between i and j identical too)
            static = all(same(frames[i], frames[m]) for m in range(i, j))
            if k >= min_run and not static:
                out.append({"first_start_s": frames[i].timestamp_s, "second_start_s": frames[j].timestamp_s,
                            "sampled_frames": k, "length_s": round(frames[i + k - 1].timestamp_s - frames[i].timestamp_s, 2)})
    return out
