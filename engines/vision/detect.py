"""Local object detection: YOLOX (Apache-2.0) ONNX weights run with ONNX Runtime on CPU or GPU.

The detector is run on the whole image and on overlapping tiles, so small background
objects get a second look at higher effective resolution. Scores are raw detector
scores (uncalibrated) and are stored as such. Classes are the 80 COCO categories; "person"
means "a person is visible in this region" and is never linked to an identity.
"""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from engines.vision.ocr import tiles
from nexus_core.config import get_settings

COCO = ("person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,"
        "parking meter,bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,"
        "tie,suitcase,frisbee,skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,"
        "tennis racket,bottle,wine glass,cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,"
        "hot dog,pizza,donut,cake,chair,couch,potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,"
        "cell phone,microwave,oven,toaster,sink,refrigerator,book,clock,vase,scissors,teddy bear,hair drier,"
        "toothbrush").split(",")

MODEL_FILE = "yolox_tiny.onnx"
MODEL_SHA256 = "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7"
MODEL_URL = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.onnx"
MODEL_NAME = "yolox-tiny-coco"
MODEL_VERSION = f"YOLOX 0.1.1rc0 tiny / sha256:{MODEL_SHA256[:12]}"
MODEL_LICENSE = "Apache-2.0"
INPUT = 416

_lock = threading.Lock()
_session = None
_status = ""


@dataclass
class Detection:
    label: str
    score: float
    x: int
    y: int
    w: int
    h: int
    source: str  # full | tile


def model_path() -> Path:
    return get_settings().models_dir / MODEL_FILE


def status() -> tuple[bool, str]:
    """(available, detail). Verifies the pinned SHA-256 before the model is ever loaded."""
    global _status
    p = model_path()
    if not p.exists():
        return False, f"model file missing: {p} (run scripts/fetch_models.py)"
    if not _status:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        _status = "ok" if digest == MODEL_SHA256 else f"checksum mismatch: {digest}"
    return _status == "ok", _status


def _get_session():
    global _session
    with _lock:
        if _session is None:
            ok, detail = status()
            if not ok:
                raise RuntimeError(detail)
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
            _session = ort.InferenceSession(str(model_path()), sess_options=opts, providers=providers)
        return _session


def execution_provider() -> str:
    try:
        return _get_session().get_providers()[0]
    except Exception:
        return "unavailable"


def _infer(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    r = min(INPUT / h, INPUT / w)
    canvas = np.full((INPUT, INPUT, 3), 114, dtype=np.uint8)
    resized = cv2.resize(bgr, (max(1, int(w * r)), max(1, int(h * r))), interpolation=cv2.INTER_LINEAR)
    canvas[: resized.shape[0], : resized.shape[1]] = resized
    blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
    sess = _get_session()
    out = sess.run(None, {sess.get_inputs()[0].name: blob})[0][0]
    grids, strides = [], []
    for s in (8, 16, 32):
        n = INPUT // s
        xv, yv = np.meshgrid(np.arange(n), np.arange(n))
        grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
        strides.append(np.full((n * n, 1), s))
    grid, stride = np.concatenate(grids), np.concatenate(strides)
    out = out.copy()
    out[:, :2] = (out[:, :2] + grid) * stride
    out[:, 2:4] = np.exp(out[:, 2:4]) * stride
    out[:, :4] /= r
    return out


def _decode(out: np.ndarray, min_score: float, ox: int, oy: int, source: str) -> list[Detection]:
    scores = out[:, 4:5] * out[:, 5:]
    cls = scores.argmax(1)
    best = scores.max(1)
    keep = best >= min_score
    dets = []
    for (cx, cy, bw, bh), c, s in zip(out[keep, :4], cls[keep], best[keep], strict=True):
        dets.append(Detection(COCO[int(c)], float(s), int(ox + cx - bw / 2), int(oy + cy - bh / 2), int(bw), int(bh), source))
    return dets


def _nms(dets: list[Detection], iou_thr: float = 0.5) -> list[Detection]:
    out: list[Detection] = []
    for label in {d.label for d in dets}:
        group = [d for d in dets if d.label == label]
        boxes = [[d.x, d.y, d.w, d.h] for d in group]
        idx = cv2.dnn.NMSBoxes(boxes, [d.score for d in group], 0.0, iou_thr)
        out.extend(group[int(i)] for i in np.array(idx).reshape(-1))
    return sorted(out, key=lambda d: -d.score)


def detect(im: Image.Image, min_score: float = 0.45, tile_size: int = 640, overlap: float = 0.25,
           max_tiles: int = 24) -> tuple[list[Detection], dict]:
    bgr = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    dets = _decode(_infer(bgr), min_score, 0, 0, "full")
    stats = {"full_detections": len(dets), "tiles_examined": 0, "min_score": min_score, "tile_size": tile_size,
             "overlap": overlap}
    if max(im.size) > tile_size * 1.5:
        for x, y, w, h in tiles(im.width, im.height, tile_size, overlap)[:max_tiles]:
            stats["tiles_examined"] += 1
            # tile detections need a slightly higher score: truncated objects at tile edges are less reliable
            dets.extend(_decode(_infer(bgr[y:y + h, x:x + w]), min_score + 0.1, x, y, "tile"))
    final = _nms(dets)
    for d in final:
        d.x, d.y = max(0, d.x), max(0, d.y)
        d.w, d.h = min(d.w, im.width - d.x), min(d.h, im.height - d.y)
    stats["final_detections"] = len(final)
    return [d for d in final if d.w > 2 and d.h > 2], stats
