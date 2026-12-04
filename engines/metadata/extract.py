"""Metadata extraction: EXIF, PDF/DOCX properties, media container info (ffprobe)."""
from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image


def _clean(v: Any) -> Any:
    if isinstance(v, bytes):
        return v[:64].hex() if len(v) > 0 else ""
    if isinstance(v, (tuple, list)):
        return [_clean(x) for x in v][:32]
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (int, str, bool)) or v is None:
        return v.replace("\x00", "").strip() if isinstance(v, str) else v
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except Exception:
        return str(v)


def _dms_to_deg(dms, ref) -> float | None:
    try:
        d, m, s = (float(Fraction(str(x))) if not isinstance(x, (int, float)) else float(x) for x in dms)
        deg = d + m / 60 + s / 3600
        return -deg if str(ref).upper() in ("S", "W") else deg
    except Exception:
        return None


def image_metadata(path: Path) -> dict:
    out: dict[str, Any] = {}
    with Image.open(path) as im:
        out["format"] = im.format
        out["width"], out["height"] = im.size
        out["mode"] = im.mode
        exif = im.getexif()
        tags: dict[str, Any] = {}
        for tag_id, val in exif.items():
            tags[ExifTags.TAGS.get(tag_id, str(tag_id))] = _clean(val)
        try:
            for tag_id, val in exif.get_ifd(ExifTags.IFD.Exif).items():
                tags[ExifTags.TAGS.get(tag_id, str(tag_id))] = _clean(val)
        except Exception:
            pass
        gps = {}
        try:
            raw = exif.get_ifd(ExifTags.IFD.GPSInfo)
            gps = {ExifTags.GPSTAGS.get(k, str(k)): v for k, v in raw.items()}
        except Exception:
            pass
        out["exif"] = tags
        if gps.get("GPSLatitude") and gps.get("GPSLongitude"):
            lat = _dms_to_deg(gps["GPSLatitude"], gps.get("GPSLatitudeRef", "N"))
            lon = _dms_to_deg(gps["GPSLongitude"], gps.get("GPSLongitudeRef", "E"))
            if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                out["gps"] = {"lat": round(lat, 6), "lon": round(lon, 6)}
        out["has_exif"] = bool(tags)
    return out


def pdf_metadata(path: Path) -> dict:
    import pymupdf

    with pymupdf.open(path) as doc:
        meta = {k: v for k, v in (doc.metadata or {}).items() if v}
        return {"page_count": doc.page_count, "encrypted": bool(doc.needs_pass), **meta}


def docx_metadata(path: Path) -> dict:
    import docx

    p = docx.Document(str(path)).core_properties
    out = {}
    for k in ("author", "created", "modified", "last_modified_by", "title", "revision"):
        v = getattr(p, k, None)
        if v not in (None, ""):
            out[k] = v.isoformat() if hasattr(v, "isoformat") else v
    return out


def media_metadata(path: Path) -> dict:
    """ffprobe container/stream info. ffprobe only parses; nothing is executed from the file."""
    try:
        p = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=120)
        raw = json.loads(p.stdout or "{}")
    except Exception as e:
        return {"error": f"ffprobe failed: {type(e).__name__}"}
    fmt = raw.get("format", {})
    out: dict[str, Any] = {
        "container": fmt.get("format_name"),
        "duration_s": float(fmt["duration"]) if fmt.get("duration") else None,
        "bit_rate": int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        "tags": {k.lower(): v for k, v in (fmt.get("tags") or {}).items()},
        "streams": [],
    }
    for s in raw.get("streams", []):
        st = {"type": s.get("codec_type"), "codec": s.get("codec_name")}
        if s.get("codec_type") == "video":
            st.update(width=s.get("width"), height=s.get("height"), frame_rate=s.get("avg_frame_rate"),
                      frames=int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else None)
        if s.get("codec_type") == "audio":
            st.update(sample_rate=int(s["sample_rate"]) if s.get("sample_rate") else None, channels=s.get("channels"))
        out["streams"].append(st)
    return out
