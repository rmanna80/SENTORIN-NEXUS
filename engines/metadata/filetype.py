"""Content-based file type identification (never trusts filename or declared MIME)."""
from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileType:
    type: str  # canonical short name
    kind: str  # image|document|video|audio|data|other
    mime: str
    extensions: tuple[str, ...]


T = {
    "jpeg": FileType("jpeg", "image", "image/jpeg", (".jpg", ".jpeg")),
    "png": FileType("png", "image", "image/png", (".png",)),
    "tiff": FileType("tiff", "image", "image/tiff", (".tif", ".tiff", ".dng", ".nef", ".cr2", ".arw")),
    "webp": FileType("webp", "image", "image/webp", (".webp",)),
    "heic": FileType("heic", "image", "image/heic", (".heic", ".heif")),
    "pdf": FileType("pdf", "document", "application/pdf", (".pdf",)),
    "docx": FileType("docx", "document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", (".docx",)),
    "xlsx": FileType("xlsx", "data", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", (".xlsx",)),
    "txt": FileType("txt", "document", "text/plain", (".txt", ".md", ".log")),
    "csv": FileType("csv", "data", "text/csv", (".csv",)),
    "json": FileType("json", "data", "application/json", (".json",)),
    "mp4": FileType("mp4", "video", "video/mp4", (".mp4", ".m4v")),
    "mov": FileType("mov", "video", "video/quicktime", (".mov",)),
    "avi": FileType("avi", "video", "video/x-msvideo", (".avi",)),
    "mkv": FileType("mkv", "video", "video/x-matroska", (".mkv", ".webm")),
    "wav": FileType("wav", "audio", "audio/wav", (".wav",)),
    "mp3": FileType("mp3", "audio", "audio/mpeg", (".mp3",)),
    "m4a": FileType("m4a", "audio", "audio/mp4", (".m4a",)),
}
SUPPORTED_EXTENSIONS = sorted({e for t in T.values() for e in t.extensions})


def _zip_kind(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        return None
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return "zip"


def _looks_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError as e:
        # allow a multi-byte sequence cut off at the end of the sample
        if e.start >= len(head) - 4:
            return True
    try:
        head.decode("cp1252")
    except UnicodeDecodeError:
        return False
    printable = sum(1 for b in head if b >= 32 or b in (9, 10, 13))
    return printable / max(1, len(head)) > 0.97


def sniff(path: Path, filename: str = "") -> FileType | None:
    """Identify by magic bytes. Returns None for unsupported / unidentifiable content."""
    with open(path, "rb") as f:
        head = f.read(8192)
    if not head:
        return None
    ext = Path(filename).suffix.lower()
    if head[:3] == b"\xff\xd8\xff":
        return T["jpeg"]
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return T["png"]
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return T["tiff"]
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return T["webp"]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return T["wav"]
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return T["avi"]
    if head[:5] == b"%PDF-":
        return T["pdf"]
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return T["mkv"]
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"heim", b"heis"):
            return T["heic"]
        if brand in (b"M4A ", b"M4B "):
            return T["m4a"]
        if brand == b"qt  ":
            return T["mov"]
        return T["mp4"]
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0 and ext == ".mp3"):
        return T["mp3"]
    if head[:4] == b"PK\x03\x04":
        z = _zip_kind(path)
        return T.get(z) if z in ("docx", "xlsx") else None
    if _looks_text(head):
        stripped = head.lstrip()
        if ext == ".json" or (stripped[:1] in (b"{", b"[") and ext not in (".txt", ".csv", ".md", ".log")):
            try:
                json.loads(path.read_text(encoding="utf-8", errors="strict"))
                return T["json"]
            except Exception:
                if ext == ".json":
                    return None  # claims JSON, is not JSON
        if ext == ".csv":
            return T["csv"]
        return T["txt"]
    return None
