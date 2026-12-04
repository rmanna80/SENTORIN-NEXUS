"""Builders for small, entirely fictional evidence files (used by the demo dataset and by the tests)."""
from __future__ import annotations

import io
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size: int, bold: bool = False):
    try:
        return ImageFont.truetype(BOLD if bold else FONT, size)
    except OSError:
        return ImageFont.load_default(size)


def scene(seed: int = 1, size=(1280, 860), texts: list[tuple[tuple[int, int], str, int]] | None = None,
          extra_box: tuple[int, int, int, int] | None = None) -> Image.Image:
    """A textured synthetic 'scene': random rectangles (stable per seed) plus optional labels."""
    rng = np.random.default_rng(seed)
    im = Image.fromarray((rng.normal(170, 6, (size[1], size[0], 3))).clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    for _ in range(28):
        x, y = int(rng.integers(0, size[0] - 80)), int(rng.integers(0, size[1] - 80))
        w, h = int(rng.integers(30, 220)), int(rng.integers(30, 160))
        d.rectangle([x, y, x + w, y + h], fill=tuple(int(v) for v in rng.integers(30, 230, 3)), outline=(20, 20, 20))
    for (pos, text, px) in texts or []:
        tw = d.textlength(text, font=font(px, True))
        d.rectangle([pos[0] - 8, pos[1] - 6, pos[0] + tw + 8, pos[1] + px + 10], fill=(245, 245, 240), outline=(0, 0, 0))
        d.text(pos, text, font=font(px, True), fill=(10, 10, 10))
    if extra_box:
        d.rectangle(extra_box, fill=(200, 20, 20), outline=(0, 0, 0), width=3)
    return im


def jpeg(im: Image.Image, quality: int = 92, exif_dt: str | None = None, software: str | None = None,
         gps: tuple[float, float] | None = None, exif_modified: str | None = None) -> bytes:
    buf = io.BytesIO()
    exif = Image.Exif()
    if exif_dt:
        exif[0x0132] = exif_modified or exif_dt
        ifd = exif.get_ifd(0x8769)
        ifd[0x9003] = exif_dt
    if software:
        exif[0x0131] = software
    if gps:
        def dms(v):
            v = abs(v)
            d = int(v)
            m = int((v - d) * 60)
            s = round(((v - d) * 60 - m) * 60, 2)
            return (float(d), float(m), float(s))
        g = exif.get_ifd(0x8825)
        g[1], g[2], g[3], g[4] = ("N" if gps[0] >= 0 else "S"), dms(gps[0]), ("E" if gps[1] >= 0 else "W"), dms(gps[1])
    im.save(buf, "JPEG", quality=quality, exif=exif.tobytes() if (exif_dt or software or gps) else b"")
    return buf.getvalue()


def png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def pdf(pages: list[str], title: str = "") -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), text, fontsize=10.5)
    if title:
        doc.set_metadata({"title": title})
    out = doc.tobytes()
    doc.close()
    return out


def scanned_pdf(text: str) -> bytes:
    """A PDF with no text layer (page is a picture of text) to exercise OCR."""
    import pymupdf

    im = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(im)
    y = 120
    for line in text.split("\n"):
        d.text((110, y), line, font=font(30), fill=(0, 0, 0))
        y += 52
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=png(im))
    out = doc.tobytes()
    doc.close()
    return out


def docx(paragraphs: list[str], title: str = "") -> bytes:
    import docx as _docx

    d = _docx.Document()
    if title:
        d.add_heading(title, 0)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def speech_wav(text: str) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / "s.wav"
        subprocess.run(["espeak-ng", "-s", "135", "-w", str(out), text], check=True, capture_output=True)
        return out.read_bytes()


def video_mp4(frames: list[Image.Image], seconds_each: float = 2.0, audio_wav: bytes | None = None, creation_time: str | None = None) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        lines = []
        for i, f in enumerate(frames):
            f.convert("RGB").resize((640, 360)).save(td / f"f{i}.png")
            lines += [f"file 'f{i}.png'", f"duration {seconds_each}"]
        lines.append(f"file 'f{len(frames) - 1}.png'")
        (td / "list.txt").write_text("\n".join(lines))
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(td / "list.txt")]
        if audio_wav:
            (td / "a.wav").write_bytes(audio_wav)
            cmd += ["-i", str(td / "a.wav")]
        cmd += ["-vf", "fps=10,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast"]
        if audio_wav:
            cmd += ["-c:a", "aac"]
        if creation_time:
            cmd += ["-metadata", f"creation_time={creation_time}"]
        cmd.append(str(td / "out.mp4"))
        subprocess.run(cmd, check=True, capture_output=True)
        return (td / "out.mp4").read_bytes()
