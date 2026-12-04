"""Evidence upload validation. Everything uploaded is untrusted input.

Checks performed (each failure quarantines the upload with a recorded reason):
  * content-based type identification; unsupported or unidentifiable content is rejected
  * declared extension vs. detected type mismatch is *recorded* (it is itself an observation
    about the evidence) but not, on its own, grounds for rejection
  * image decompression-bomb guard (pixel budget, checked from the header before decoding);
    structurally invalid images are rejected, truncated-but-valid ones are kept and flagged
  * OOXML (docx/xlsx) archive guards: member count, total uncompressed size, compression
    ratio, path traversal in member names, and macro/OLE payloads flagged
  * PDF page-count limit and active-content markers (/JavaScript, /Launch, /EmbeddedFile) flagged
  * optional malware scan through a local ClamAV binary; when no scanner is installed the
    result is recorded as "not_scanned" - it is never reported as clean.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from engines.metadata.filetype import FileType, sniff
from nexus_core.config import get_settings

_SAFE = re.compile(r"[^A-Za-z0-9._ ()\-]+")


def safe_filename(name: str) -> str:
    """Display/record name only. Storage paths never derive from user-supplied names."""
    name = name.replace("\\", "/").split("/")[-1].replace("\x00", "")
    name = _SAFE.sub("_", name).strip(" .") or "unnamed"
    return name[:255]


@dataclass
class ValidationResult:
    ok: bool
    filetype: FileType | None
    reasons: list[str] = field(default_factory=list)  # blocking problems
    warnings: list[str] = field(default_factory=list)  # recorded, non-blocking
    malware_scan: str = "not_scanned"  # clean | infected | not_scanned | error
    scanner: str = ""


def _check_image(path: Path, res: ValidationResult) -> None:
    from PIL import Image

    s = get_settings()
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w * h > s.max_image_pixels:
                res.reasons.append(f"image has {w * h} pixels, above the {s.max_image_pixels} pixel processing limit")
                return
            im.verify()
        try:
            with Image.open(path) as im2:
                im2.load()
        except Exception as e:
            # Incomplete files are legitimate evidence (e.g. carved or interrupted transfers): keep, flag, do not guess pixels.
            res.warnings.append(f"image data is truncated or corrupt and cannot be fully decoded ({type(e).__name__})")
    except Exception as e:
        if res.filetype and res.filetype.type == "heic":
            res.warnings.append("HEIC container accepted but no local decoder is installed; preview/analysis unavailable")
        else:
            res.reasons.append(f"image failed structural verification: {type(e).__name__}: {e}")


def _check_ooxml(path: Path, res: ValidationResult) -> None:
    s = get_settings()
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > 10_000:
                res.reasons.append("archive has an excessive number of members")
            total = sum(i.file_size for i in infos)
            comp = sum(i.compress_size for i in infos) or 1
            if total > s.max_archive_uncompressed_mb * 1024 * 1024:
                res.reasons.append("archive uncompressed size exceeds limit (possible decompression bomb)")
            if total / comp > s.max_archive_ratio:
                res.reasons.append(f"archive compression ratio {total / comp:.0f}:1 exceeds limit (possible decompression bomb)")
            for i in infos:
                if i.filename.startswith("/") or ".." in Path(i.filename).parts:
                    res.reasons.append(f"archive member path traversal: {i.filename!r}")
                low = i.filename.lower()
                if low.endswith("vbaproject.bin") or "/embeddings/" in low or low.endswith(".exe"):
                    res.warnings.append(f"active or embedded content present: {i.filename} (never executed)")
    except zipfile.BadZipFile:
        res.reasons.append("corrupt OOXML container")


def _check_pdf(path: Path, res: ValidationResult) -> None:
    import pymupdf

    s = get_settings()
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                res.warnings.append("PDF is password protected; text extraction unavailable")
            elif doc.page_count > s.max_pdf_pages:
                res.reasons.append(f"PDF has {doc.page_count} pages, above the {s.max_pdf_pages} page limit")
    except Exception as e:
        res.reasons.append(f"PDF failed to parse: {type(e).__name__}")
        return
    raw = path.read_bytes()
    for marker in (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/OpenAction"):
        if marker in raw:
            res.warnings.append(f"PDF contains {marker.decode()} (active content is never executed)")


def _scan(path: Path, res: ValidationResult) -> None:
    s = get_settings()
    if s.malware_scanner == "none":
        return
    binary = shutil.which("clamdscan") or shutil.which("clamscan")
    if not binary:
        if s.require_malware_scan:
            res.reasons.append("malware scan is required by policy but no scanner is installed")
        return
    res.scanner = Path(binary).name
    try:
        p = subprocess.run([binary, "--no-summary", str(path)], capture_output=True, text=True, timeout=300)
    except Exception as e:  # pragma: no cover - depends on host scanner
        res.malware_scan = "error"
        res.warnings.append(f"malware scanner error: {e}")
        return
    if p.returncode == 0:
        res.malware_scan = "clean"
    elif p.returncode == 1:
        res.malware_scan = "infected"
        res.reasons.append(f"malware scanner detection: {p.stdout.strip()[-200:]}")
    else:  # pragma: no cover
        res.malware_scan = "error"
        res.warnings.append(f"malware scanner returned {p.returncode}")


def validate_upload(path: Path, filename: str) -> ValidationResult:
    ft = sniff(path, filename)
    res = ValidationResult(ok=False, filetype=ft)
    if ft is None:
        res.reasons.append("unsupported or unidentifiable file content")
        return res
    ext = Path(filename).suffix.lower()
    if ext and ext not in ft.extensions:
        res.warnings.append(f"file extension '{ext}' does not match detected content type '{ft.type}'")
    if ft.kind == "image":
        _check_image(path, res)
    elif ft.type in ("docx", "xlsx"):
        _check_ooxml(path, res)
    elif ft.type == "pdf":
        _check_pdf(path, res)
    _scan(path, res)
    res.ok = not res.reasons
    return res
