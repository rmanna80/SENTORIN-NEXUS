"""Report renderers: one content structure -> PDF / DOCX / CSV / JSON."""
from __future__ import annotations

import csv
import io
import json
from xml.sax.saxutils import escape


def _status_line(content: dict) -> str:
    h = content["header"]
    if h["status"] == "approved":
        return f"APPROVED by {h.get('approved_by_name', h.get('approved_by'))} at {h.get('approved_at')}"
    return "DRAFT - AI-ASSISTED OUTPUT - NOT REVIEWED OR APPROVED BY AN INVESTIGATOR"


def to_json(content: dict) -> bytes:
    return json.dumps(content, indent=2, ensure_ascii=False, default=str).encode()


def to_csv(content: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    h = content["header"]
    w.writerow(["report", h["title"]])
    w.writerow(["case", h["case_number"], h["case_id"]])
    w.writerow(["generated_at", h["generated_at"]])
    w.writerow(["author", h["author"]])
    w.writerow(["status", _status_line(content)])
    if h.get("synthetic"):
        w.writerow(["notice", "FICTIONAL DEMONSTRATION DATA"])
    for s in content["sections"]:
        w.writerow([])
        w.writerow([f"## {s['title']}"])
        for p in s.get("paragraphs", []):
            w.writerow([_csv_safe(p)])
        t = s.get("table")
        if t:
            w.writerow(t["columns"])
            for r in t["rows"]:
                w.writerow([_csv_safe(c) for c in r])
    return buf.getvalue().encode("utf-8-sig")


def _csv_safe(v) -> str:
    """Neutralise spreadsheet formula injection from evidence-derived text."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def to_docx(content: dict) -> bytes:
    import docx
    from docx.shared import Pt, RGBColor

    d = docx.Document()
    h = content["header"]
    d.add_heading(h["title"], 0)
    p = d.add_paragraph()
    run = p.add_run(_status_line(content))
    run.bold = True
    run.font.color.rgb = RGBColor(0xB4, 0x53, 0x09) if h["status"] != "approved" else RGBColor(0x15, 0x80, 0x3D)
    if h.get("synthetic"):
        r = d.add_paragraph().add_run("FICTIONAL DEMONSTRATION DATA - not a real case")
        r.bold = True
    for k in ("case_number", "case_title", "case_id", "author", "generated_at", "verification_summary", "models"):
        if h.get(k):
            d.add_paragraph(f"{k.replace('_', ' ').title()}: {h[k] if not isinstance(h[k], (dict, list)) else json.dumps(h[k])}")
    for s in content["sections"]:
        d.add_heading(s["title"], 1)
        for para in s.get("paragraphs", []):
            d.add_paragraph(str(para))
        t = s.get("table")
        if t and t["rows"]:
            tbl = d.add_table(rows=1, cols=len(t["columns"]))
            tbl.style = "Light Grid Accent 1"
            for i, c in enumerate(t["columns"]):
                tbl.rows[0].cells[i].text = str(c)
            for r in t["rows"][:2000]:
                cells = tbl.add_row().cells
                for i, c in enumerate(r[: len(t["columns"])]):
                    cells[i].text = "" if c is None else str(c)[:1500]
                    for par in cells[i].paragraphs:
                        for rr in par.runs:
                            rr.font.size = Pt(8)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def to_pdf(content: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    h = content["header"]
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=7.5, leading=9)
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9.5, leading=12)
    banner = ParagraphStyle("banner", parent=styles["BodyText"], fontSize=10, leading=13, textColor=colors.white,
                            backColor=colors.HexColor("#15803d" if h["status"] == "approved" else "#b45309"), borderPadding=5)
    status = _status_line(content)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(12 * mm, 8 * mm, f"SENTORIN NEXUS | {h['case_number']} | {h['generated_at']} | {status[:90]}")
        canvas.drawRightString(doc.pagesize[0] - 12 * mm, 8 * mm, f"page {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=14 * mm, title=h["title"], author=h["author"])
    flow = [Paragraph(escape(h["title"]), styles["Title"]), Paragraph(escape(status), banner), Spacer(1, 6)]
    if h.get("synthetic"):
        flow.append(Paragraph("<b>FICTIONAL DEMONSTRATION DATA - not a real case</b>", body))
    for k in ("case_number", "case_title", "case_id", "author", "generated_at", "verification_summary", "models"):
        if h.get(k):
            v = h[k] if not isinstance(h[k], (dict, list)) else json.dumps(h[k])
            flow.append(Paragraph(f"<b>{escape(k.replace('_', ' ').title())}:</b> {escape(str(v))}", body))
    width = landscape(A4)[0] - 24 * mm
    for s in content["sections"]:
        flow += [Spacer(1, 8), Paragraph(escape(s["title"]), styles["Heading2"])]
        for para in s.get("paragraphs", []):
            flow.append(Paragraph(escape(str(para)), body))
        t = s.get("table")
        if t and t["rows"]:
            n = len(t["columns"])
            data = [[Paragraph(f"<b>{escape(str(c))}</b>", small) for c in t["columns"]]]
            for r in t["rows"][:1500]:
                data.append([Paragraph(escape("" if c is None else str(c)[:700]), small) for c in (list(r) + [""] * n)[:n]])
            tbl = Table(data, colWidths=[width / n] * n, repeatRows=1)
            tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
                                     ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow.append(tbl)
    doc.build(flow, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


RENDERERS = {"json": (to_json, "application/json"), "csv": (to_csv, "text/csv"),
             "docx": (to_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
             "pdf": (to_pdf, "application/pdf")}
