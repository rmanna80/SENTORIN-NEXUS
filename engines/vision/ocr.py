"""OCR: full-image pass plus overlapping upscaled tiles ("hidden detail" pass).

Two local engines:
  * PP-OCRv3 (PaddleOCR detection + recognition models, Apache-2.0) run through ONNX Runtime
    via the ``rapidocr-onnxruntime`` package, which ships the model files in its wheel. This is
    a scene-text model and is used for photographs and video frames.
  * Tesseract, used for scanned document pages and as the fallback when PP-OCR is not installed.

Every line carries its bounding box in original pixel coordinates and the engine's own
confidence, rescaled to 0-100 (an engine score, not a calibrated probability). Lines below the
confidence floor are dropped rather than guessed; when nothing legible is found the
result is empty and callers report "inconclusive"."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract
from PIL import Image

os.environ.setdefault("OMP_THREAD_LIMIT", "1")
_ALNUM = re.compile(r"[A-Za-z0-9]")


@dataclass
class OcrLine:
    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float
    source: str  # full | tile

    def box(self):
        return self.x, self.y, self.x + self.w, self.y + self.h


def engine_version() -> str:
    try:
        return "tesseract " + subprocess.run(["tesseract", "--version"], capture_output=True, text=True).stdout.split()[1]
    except Exception:
        return "tesseract unavailable"


def tesseract_available() -> bool:
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


_pp = None
_pp_failed = False


def _ppocr():
    global _pp, _pp_failed
    if _pp is None and not _pp_failed:
        try:
            from rapidocr_onnxruntime import RapidOCR

            _pp = RapidOCR()
        except Exception:
            _pp_failed = True
    return _pp


def scene_engine() -> tuple[str, str]:
    """(name, version) of the engine used for photographs; ("none", "") if no OCR engine is installed."""
    if _ppocr() is not None:
        from importlib.metadata import version

        return "pp-ocrv3", f"PP-OCRv3 det+rec (rapidocr-onnxruntime {version('rapidocr-onnxruntime')})"
    if tesseract_available():
        return "tesseract", engine_version()
    return "none", ""


def available() -> bool:
    return scene_engine()[0] != "none"


def _lines_pp(im: Image.Image, min_conf: float, ox: int, oy: int, scale: float, source: str) -> list[OcrLine]:
    res, _ = _ppocr()(np.asarray(im)[:, :, ::-1])
    out = []
    for box, text, conf in res or []:
        text = " ".join(str(text).split())
        c = float(conf) * 100
        if c < min_conf or len(_ALNUM.findall(text)) < 2:
            continue
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append(OcrLine(text, int(ox + min(xs) / scale), int(oy + min(ys) / scale), int((max(xs) - min(xs)) / scale),
                           int((max(ys) - min(ys)) / scale), round(c, 1), source))
    return out


def _lines(im: Image.Image, lang: str, psm: int, min_conf: float, ox: int, oy: int, scale: float, source: str) -> list[OcrLine]:
    d = pytesseract.image_to_data(im, lang=lang, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
    groups: dict[tuple, list[int]] = {}
    for i, t in enumerate(d["text"]):
        if t.strip() and float(d["conf"][i]) >= min_conf:
            groups.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(i)
    out = []
    for idx in groups.values():
        words = [d["text"][i].strip() for i in idx]
        # drop stray glyph "words" (borders, texture) that carry no alphanumerics
        keep = [j for j, w in enumerate(words) if _ALNUM.search(w)]
        if not keep:
            continue
        idx = [idx[j] for j in keep]
        text = " ".join(d["text"][i].strip() for i in idx)
        compact = text.replace(" ", "")
        if len(_ALNUM.findall(text)) < 2 or len(_ALNUM.findall(text)) / len(compact) < 0.6:
            continue
        x0 = min(d["left"][i] for i in idx)
        y0 = min(d["top"][i] for i in idx)
        x1 = max(d["left"][i] + d["width"][i] for i in idx)
        y1 = max(d["top"][i] + d["height"][i] for i in idx)
        conf = float(np.mean([float(d["conf"][i]) for i in idx]))
        out.append(OcrLine(text, int(ox + x0 / scale), int(oy + y0 / scale), int((x1 - x0) / scale),
                           int((y1 - y0) / scale), round(conf, 1), source))
    return out


def _alnum(text: str) -> int:
    return len(_ALNUM.findall(text))


def _iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if not inter:
        return 0.0
    return inter / min((a[2] - a[0]) * (a[3] - a[1]) or 1, (b[2] - b[0]) * (b[3] - b[1]) or 1)


def _local_detail(edge_tile: np.ndarray, block: int = 48) -> float:
    """Peak edge density over small blocks, so one small label in an otherwise flat tile still counts."""
    h, w = edge_tile.shape
    if h < block or w < block:
        return float(edge_tile.mean())
    b = edge_tile[: h // block * block, : w // block * block].reshape(h // block, block, w // block, block).mean(axis=(1, 3))
    return float(b.max())


def tiles(width: int, height: int, size: int, overlap: float) -> list[tuple[int, int, int, int]]:
    """Overlapping tile grid covering the whole image: (x, y, w, h)."""
    step = max(1, int(size * (1 - overlap)))
    xs = list(range(0, max(1, width - size + 1), step)) or [0]
    ys = list(range(0, max(1, height - size + 1), step)) or [0]
    if xs[-1] + size < width:
        xs.append(max(0, width - size))
    if ys[-1] + size < height:
        ys.append(max(0, height - size))
    return [(x, y, min(size, width - x), min(size, height - y)) for y in ys for x in xs]


FULL_PASS_MAX_SIDE = 2800


def ocr_image(im: Image.Image, lang: str = "eng", min_conf: float = 55.0, tile_size: int = 640,
              overlap: float = 0.25, upscale: float = 2.0, max_tiles: int = 48) -> tuple[list[OcrLine], dict]:
    engine = scene_engine()[0]
    if engine == "none":
        return [], {"engine": "none", "full_lines": 0, "tiles_total": 0, "tiles_examined": 0, "tiles_skipped_low_detail": 0, "tile_lines_added": 0}

    def read(img: Image.Image, psm: int, floor: float, ox: int, oy: int, scale: float, source: str) -> list[OcrLine]:
        if engine == "pp-ocrv3":
            return _lines_pp(img, floor, ox, oy, scale, source)
        return _lines(img, lang, psm, floor, ox, oy, scale, source)

    # A full-page scan at 300 dpi is about 35 megapixels. Read whole, one such page took 30 s and 5.5 GB of memory
    # (measured on real receipt scans), enough to stop a worker; reduced to FULL_PASS_MAX_SIDE it took under 5 s and
    # 1 GB and found the same lines. Small print is still read at original resolution by the region pass below, which
    # no longer enlarges regions of an image that is already this detailed.
    large = max(im.size) > FULL_PASS_MAX_SIDE
    fs = FULL_PASS_MAX_SIDE / max(im.size) if large else 1.0
    whole = im.resize((max(1, int(im.width * fs)), max(1, int(im.height * fs))), Image.LANCZOS) if large else im
    if large:
        upscale = 1.0
    lines = read(whole, 3, min_conf, 0, 0, fs, "full")
    stats = {"engine": engine, "full_lines": len(lines), "tiles_total": 0, "tiles_examined": 0, "tiles_skipped_low_detail": 0,
             "tile_lines_added": 0, "min_conf": min_conf, "tile_size": tile_size, "overlap": overlap, "upscale": upscale,
             "full_pass_scale": round(fs, 3)}
    if max(im.size) > tile_size:
        gray = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(gray, 80, 200)
        grid = tiles(im.width, im.height, tile_size, overlap)
        stats["tiles_total"] = len(grid)
        # most edge-dense tiles first; flat regions cannot contain legible text
        scored = sorted(((_local_detail(edges[y:y + h, x:x + w]), (x, y, w, h)) for x, y, w, h in grid), reverse=True)
        for density, (x, y, w, h) in scored:
            if density < 6.0:
                stats["tiles_skipped_low_detail"] += 1
                continue
            if stats["tiles_examined"] >= max_tiles:
                break
            stats["tiles_examined"] += 1
            crop = im.crop((x, y, x + w, y + h))
            crop = crop.resize((int(w * upscale), int(h * upscale)), Image.LANCZOS)  # interpolation only
            for ln in read(crop, 11, min_conf + 5, x, y, upscale, "tile"):
                dup = next((e for e in lines if _iou(e.box(), ln.box()) > 0.45), None)
                if dup is None:
                    lines.append(ln)
                    stats["tile_lines_added"] += 1
                elif _alnum(ln.text) > _alnum(dup.text) or (_alnum(ln.text) == _alnum(dup.text) and ln.conf > dup.conf + 5):
                    # the upscaled region pass resolved more characters than the earlier read of this spot
                    lines[lines.index(dup)] = ln
                    stats["tile_lines_added"] += 1
    lines.sort(key=lambda ln: (ln.y // 12, ln.x))
    return lines, stats


def ocr_page_text(im: Image.Image, lang: str = "eng") -> str:
    return pytesseract.image_to_string(im, lang=lang, config="--psm 3")
