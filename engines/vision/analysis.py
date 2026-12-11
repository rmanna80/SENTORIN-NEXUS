"""Image examination primitives. Deterministic, local, CPU-capable.

All coordinates returned are in ORIGINAL pixel space of the stored image (EXIF
orientation is reported but never applied, so coordinates always index the file's pixels).
Nothing here generates pixels to "recover" detail: enhancement functions are classical,
parameterised, reversible-by-recomputation transforms and their output is stored as a
separate derived artifact.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import imagehash
import numpy as np
from PIL import Image, ImageChops, ImageOps

EMBED_MODEL = "nexus-classical-visual-v1"

_COLOR_NAMES = {
    "black": (20, 20, 20), "white": (240, 240, 240), "gray": (128, 128, 128), "red": (200, 30, 30),
    "orange": (230, 130, 30), "yellow": (230, 220, 50), "green": (40, 160, 60), "blue": (40, 80, 200),
    "purple": (130, 50, 170), "brown": (120, 75, 40), "pink": (240, 150, 180), "cyan": (60, 200, 210),
    "beige": (220, 200, 160), "navy": (20, 30, 90),
}


def load_rgb(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    return im.convert("RGB")


def quality(im: Image.Image) -> dict:
    g = np.asarray(im.convert("L"), dtype=np.float32)
    small = cv2.resize(g, (min(1024, g.shape[1]), max(1, int(g.shape[0] * min(1024, g.shape[1]) / g.shape[1]))))
    lap_var = float(cv2.Laplacian(small, cv2.CV_32F).var())
    mean = float(g.mean())
    under = float((g < 8).mean())
    over = float((g > 247).mean())
    issues = []
    if lap_var < 60:
        issues.append("blurry (low Laplacian variance)")
    if mean < 45 or under > 0.5:
        issues.append("underexposed")
    if mean > 215 or over > 0.5:
        issues.append("overexposed")
    if min(im.size) < 320:
        issues.append("low resolution")
    return {"laplacian_variance": round(lap_var, 2), "mean_luma": round(mean, 2),
            "clipped_shadow_fraction": round(under, 4), "clipped_highlight_fraction": round(over, 4),
            "contrast_std": round(float(g.std()), 2), "issues": issues,
            "thresholds": {"blur_laplacian_var": 60, "under_mean": 45, "over_mean": 215}}


def _name_color(rgb) -> str:
    return min(_COLOR_NAMES, key=lambda n: sum((a - b) ** 2 for a, b in zip(_COLOR_NAMES[n], rgb, strict=True)))


def dominant_colors(im: Image.Image, k: int = 5) -> list[dict]:
    px = np.asarray(im.resize((64, 64))).reshape(-1, 3).astype(np.float32)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    cv2.setRNGSeed(7)
    _, labels, centers = cv2.kmeans(px, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k) / len(px)
    out = []
    for i in np.argsort(-counts):
        r, g, b = (int(round(c)) for c in centers[i])
        out.append({"rgb": [r, g, b], "hex": f"#{r:02x}{g:02x}{b:02x}", "fraction": round(float(counts[i]), 3),
                    "name": _name_color((r, g, b))})
    return out


def perceptual_hashes(im: Image.Image) -> dict:
    return {"phash": str(imagehash.phash(im)), "dhash": str(imagehash.dhash(im))}


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def descriptor(im: Image.Image) -> np.ndarray:
    """Classical global descriptor (HSV histogram + coarse gradient-orientation grid).
    It captures global colour/layout similarity only. It is NOT a semantic embedding."""
    arr = np.asarray(im.resize((256, 256)))
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256]).ravel()
    hist = hist / (hist.sum() + 1e-9)
    g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    mag, ang = cv2.cartToPolar(gx, gy)
    bins = (ang / (2 * np.pi) * 8).astype(int) % 8
    hog = np.zeros((4, 4, 8), dtype=np.float32)
    for cy in range(4):
        for cx in range(4):
            sl = (slice(cy * 64, cy * 64 + 64), slice(cx * 64, cx * 64 + 64))
            hog[cy, cx] = np.bincount(bins[sl].ravel(), weights=mag[sl].ravel(), minlength=8)
    hog = hog.ravel()
    hog = hog / (np.linalg.norm(hog) + 1e-9)
    v = np.concatenate([np.sqrt(hist), hog]).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


# ----------------------------------------------------------------------------- integrity

def error_level_analysis(im: Image.Image, quality_: int = 90) -> tuple[bytes, dict]:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality_)
    diff = ImageChops.difference(im, Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    arr = np.asarray(diff).astype(np.float32).max(axis=2)
    # block-level statistics: locally inconsistent error levels are a *candidate* signal only
    h, w = arr.shape
    bs = 32
    blocks = arr[: h // bs * bs, : w // bs * bs].reshape(h // bs, bs, w // bs, bs).mean(axis=(1, 3)) if h >= bs and w >= bs else arr
    med = float(np.median(blocks))
    mad = float(np.median(np.abs(blocks - med))) + 1e-6
    outlier_fraction = float(((blocks - med) / (1.4826 * mad) > 6).mean())
    scale = 255.0 / max(1.0, float(arr.max()))
    vis = Image.fromarray(np.clip(arr * scale, 0, 255).astype(np.uint8))
    out = io.BytesIO()
    vis.save(out, "PNG")
    return out.getvalue(), {"recompress_quality": quality_, "mean_error": round(float(arr.mean()), 3),
                            "max_error": round(float(arr.max()), 1), "block_outlier_fraction": round(outlier_fraction, 4)}


_EDITORS = ("photoshop", "gimp", "lightroom", "affinity", "pixelmator", "snapseed", "paint.net", "picsart", "canva")


def integrity_checks(raw: bytes, meta: dict, detected_type: str, filename: str) -> list[dict]:
    """Preliminary, non-conclusive checks. Each item: {check, flagged, detail}."""
    exif = meta.get("exif", {})
    out = []
    sw = str(exif.get("Software", ""))
    out.append({"check": "editing_software_tag", "flagged": any(e in sw.lower() for e in _EDITORS),
                "detail": f"EXIF Software = {sw!r}" if sw else "no Software tag"})
    ew, eh = exif.get("ExifImageWidth"), exif.get("ExifImageHeight")
    dims_bad = bool(ew and eh and {int(ew), int(eh)} != {meta.get("width"), meta.get("height")})
    out.append({"check": "exif_dimensions_match", "flagged": dims_bad,
                "detail": f"EXIF {ew}x{eh} vs pixel data {meta.get('width')}x{meta.get('height')}"})
    if detected_type == "jpeg":
        eoi = raw.rfind(b"\xff\xd9")
        trailing = len(raw) - (eoi + 2) if eoi >= 0 else 0
        out.append({"check": "jpeg_trailing_data", "flagged": trailing > 16 or eoi < 0,
                    "detail": f"{trailing} bytes after end-of-image marker" if eoi >= 0 else "no end-of-image marker"})
    out.append({"check": "metadata_present", "flagged": False,
                "detail": "EXIF present" if meta.get("has_exif") else
                "no EXIF metadata (common for screenshots, messaging-app copies and re-encoded files)"})
    return out


# ----------------------------------------------------------------------------- enhancement (derived artifacts)

ENHANCEMENTS = ("brightness_contrast", "grayscale", "channel", "edges", "equalize", "invert", "crop")


def enhance(im: Image.Image, op: str, params: dict) -> Image.Image:
    arr = np.asarray(im)
    if op == "brightness_contrast":
        alpha = float(np.clip(params.get("contrast", 1.0), 0.1, 4.0))
        beta = float(np.clip(params.get("brightness", 0.0), -255, 255))
        return Image.fromarray(cv2.convertScaleAbs(arr, alpha=alpha, beta=beta))
    if op == "grayscale":
        return im.convert("L")
    if op == "channel":
        idx = {"r": 0, "g": 1, "b": 2}[str(params.get("channel", "r")).lower()]
        return Image.fromarray(arr[:, :, idx])
    if op == "edges":
        lo, hi = int(params.get("low", 60)), int(params.get("high", 160))
        return Image.fromarray(cv2.Canny(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY), lo, hi))
    if op == "equalize":
        # CLAHE on luminance: contrast redistribution only; no new detail is synthesised
        lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
        lab[:, :, 0] = cv2.createCLAHE(clipLimit=float(params.get("clip", 2.0)), tileGridSize=(8, 8)).apply(lab[:, :, 0])
        return Image.fromarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB))
    if op == "invert":
        return ImageOps.invert(im)
    if op == "crop":
        x, y, w, h = (int(params[k]) for k in ("x", "y", "w", "h"))
        x, y = max(0, x), max(0, y)
        return im.crop((x, y, min(im.width, x + w), min(im.height, y + h)))
    raise ValueError(f"unsupported enhancement: {op}")


def histogram(im: Image.Image) -> dict:
    arr = np.asarray(im)
    return {c: np.bincount(arr[:, :, i].ravel(), minlength=256).tolist() for i, c in enumerate("rgb")}


def preview_jpeg(im: Image.Image, max_side: int = 1600) -> bytes:
    p = im.copy()
    p.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    p.save(buf, "JPEG", quality=85)  # re-encoding also strips metadata and any active content
    return buf.getvalue()


# ----------------------------------------------------------------------------- cross-image comparison

@dataclass
class PairComparison:
    phash_distance: int
    descriptor_cosine: float
    orb_inliers: int
    orb_inlier_ratio: float
    relation: str  # exact_pixels|near_duplicate|same_scene_candidate|none
    changed_regions: list[dict]
    notes: list[str]


def _orb(gray: np.ndarray, text_boxes: list[tuple[int, int, int, int]] | None = None, scale: float = 1.0):
    """Keypoints and descriptors. Areas where text was read are excluded: printed characters match each other
    wherever they appear (a caption, a camera's burned-in date, a label format), which says nothing about the scene.
    Shared text is reported separately, as shared text."""
    mask = None
    if text_boxes:
        mask = np.full(gray.shape, 255, np.uint8)
        for x, y, w, h in text_boxes:
            pad = int(0.35 * h) + 6
            cv2.rectangle(mask, (int((x - pad) * scale), int((y - pad) * scale)), (int((x + w + pad) * scale), int((y + h + pad) * scale)), 0, -1)
        if cv2.countNonZero(mask) < 0.4 * mask.size:
            mask = None      # mostly text (a photographed page): masking would leave nothing to compare
    orb = cv2.ORB_create(nfeatures=1500)
    return orb.detectAndCompute(gray, mask)


def _gray(im: Image.Image, side: int = 900) -> tuple[np.ndarray, float]:
    scale = min(1.0, side / max(im.size))
    g = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
    if scale < 1.0:
        g = cv2.resize(g, (int(im.width * scale), int(im.height * scale)), interpolation=cv2.INTER_AREA)
    return g, scale


def compare_pair(a: Image.Image, b: Image.Image, ha: str, hb: str, da: np.ndarray, db: np.ndarray,
                 want_diff: bool = True, text_a: list | None = None, text_b: list | None = None) -> PairComparison:
    dist = hamming(ha, hb)
    cos = float(np.dot(da, db))
    notes: list[str] = []
    inliers, ratio, H = 0, 0.0, None
    inliers_spread_ok = True
    ga, sa = _gray(a)
    gb, sb = _gray(b)
    ka, fa = _orb(ga, text_a, sa)
    kb, fb = _orb(gb, text_b, sb)
    if fa is not None and fb is not None and len(ka) >= 12 and len(kb) >= 12:
        matches = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(fa, fb, k=2)
        good = [m for m, n in (p for p in matches if len(p) == 2) if m.distance < 0.75 * n.distance]
        if len(good) >= 12:
            src = np.float32([ka[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
            dst = np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
            H, mask = cv2.findHomography(dst, src, cv2.RANSAC, 4.0)
            if mask is not None:
                inliers = int(mask.sum())
                ratio = inliers / len(good)
                # Matches confined to one small area (a caption, a watermark, a timestamp overlay, one identical
                # label) do not show the same scene. Require the consistent matches to be spread over the frame.
                pts = src[mask.ravel() == 1].reshape(-1, 2)
                cells = {(int(3 * x / ga.shape[1]), int(3 * y / ga.shape[0])) for x, y in pts}
                spread = len(cells)
                if spread < 4:
                    notes.append(f"{inliers} consistent feature matches were confined to {spread} of 9 image areas (e.g. a shared label or overlay); not treated as a scene match")
                    inliers_spread_ok = False
    else:
        notes.append("too few local features for geometric matching (low texture or low quality)")
    if dist <= 2 and a.size == b.size and np.array_equal(np.asarray(a), np.asarray(b)):
        relation = "exact_pixels"
    elif dist <= 8 and ((inliers >= 25 and inliers_spread_ok) or cos > 0.97):
        relation = "near_duplicate"
    elif inliers >= 30 and ratio >= 0.35 and inliers_spread_ok:
        relation = "same_scene_candidate"
    else:
        relation = "none"
    regions: list[dict] = []
    if want_diff and relation in ("near_duplicate", "same_scene_candidate") and H is not None:
        warped = cv2.warpPerspective(gb, H, (ga.shape[1], ga.shape[0]))
        valid = cv2.warpPerspective(np.full_like(gb, 255), H, (ga.shape[1], ga.shape[0])) > 0
        diff = cv2.absdiff(cv2.GaussianBlur(ga, (7, 7), 0), cv2.GaussianBlur(warped, (7, 7), 0))
        diff[~valid] = 0
        _, th = cv2.threshold(diff, 45, 255, cv2.THRESH_BINARY)
        th = cv2.morphologyEx(th, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        th = cv2.dilate(th, np.ones((9, 9), np.uint8))
        contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_area = 0.0015 * ga.shape[0] * ga.shape[1]
        for c in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
            if cv2.contourArea(c) < min_area:
                continue
            x, y, w, h = cv2.boundingRect(c)
            regions.append({"x": int(x / sa), "y": int(y / sa), "w": int(w / sa), "h": int(h / sa),
                            "mean_abs_diff": round(float(diff[y:y + h, x:x + w].mean()), 1)})
        if regions:
            notes.append("changed regions are in image A pixel coordinates after aligning B to A; "
                         "lighting, viewpoint and compression differences also produce changes")
    return PairComparison(dist, round(cos, 4), inliers, round(ratio, 3), relation, regions, notes)
