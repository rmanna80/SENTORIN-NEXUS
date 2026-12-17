"""Renders the world into evidence files, applying the noise model and recording every instance.

Every file carries the synthetic label in visible text (header and footer, or first and last
lines) and in its metadata. Output is byte-for-byte reproducible for a given seed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime
from pathlib import Path
from typing import Any

from datasets.synthetic.corpus import GENERATOR_VERSION, LABEL
from datasets.synthetic.corpus import vocab as v
from datasets.synthetic.corpus.world import Case, GroundTruth, Noise, Person, build_world

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)
ZIP_TIME = (2026, 1, 1, 0, 0, 0)
AUTHOR = "Panopticon synthetic generator"


# ================================================================== writers
def _docx(title: str, paragraphs: list[str]) -> bytes:
    from docx import Document  # noqa: PLC0415

    document = Document()
    section = document.sections[0]
    section.header.paragraphs[0].text = LABEL
    section.footer.paragraphs[0].text = LABEL
    document.add_heading(title, level=1)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    props = document.core_properties
    props.title, props.subject, props.author = title, LABEL, AUTHOR
    props.keywords, props.comments = "synthetic; fictional", LABEL
    props.created = props.modified = FIXED_TIME.replace(tzinfo=None)
    props.last_modified_by, props.revision = AUTHOR, 1
    raw = io.BytesIO()
    document.save(raw)
    return _normalize_zip(raw.getvalue())


def _normalize_zip(data: bytes) -> bytes:
    """Rewrite a ZIP with fixed timestamps so identical content gives identical bytes."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for info in source.infolist():
            fixed = zipfile.ZipInfo(info.filename, date_time=ZIP_TIME)
            fixed.compress_type, fixed.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
            target.writestr(fixed, source.read(info.filename))
    return out.getvalue()


def _pdf(title: str, paragraphs: list[str], *, scanned_seed: int | None = None) -> bytes:
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.utils import ImageReader, simpleSplit  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415

    out = io.BytesIO()
    pdf = canvas.Canvas(out, pagesize=letter, invariant=1)
    pdf.setTitle(title)
    pdf.setSubject(LABEL)
    pdf.setAuthor(AUTHOR)
    pdf.setCreator(f"{AUTHOR} {GENERATOR_VERSION}")
    pdf.setKeywords("synthetic, fictional")
    width, height = letter
    lines = [title, ""]
    for paragraph in paragraphs:
        lines += [*simpleSplit(paragraph, "Helvetica", 10, width - 144), ""]

    def frame() -> None:
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawCentredString(width / 2, height - 30, LABEL)
        pdf.drawCentredString(width / 2, 24, LABEL)

    per_page = int((height - 144) // 14)
    for start in range(0, len(lines), per_page):
        page = lines[start : start + per_page]
        frame()
        if scanned_seed is None:
            text = pdf.beginText(72, height - 72)
            text.setFont("Helvetica", 10)
            for line in page:
                text.textLine(line)
            pdf.drawText(text)
        else:
            image = _scan(page, scanned_seed + start)
            pdf.drawImage(ImageReader(image), 54, 54, width=width - 108, height=height - 108)
        pdf.showPage()
    pdf.save()
    return out.getvalue()


def _scan(lines: list[str], seed: int) -> Any:
    """A page as a photocopier might produce it: skewed, blurred, speckled (an OCR target)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: PLC0415

    rng = random.Random(seed)  # noqa: S311  # nosec B311
    image = Image.new("L", (1020, 1320), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=18)
    draw.text((40, 10), LABEL, fill=0, font=font)
    for i, line in enumerate(lines):
        draw.text((40, 50 + i * 24), line, fill=rng.randrange(0, 60), font=font)
    image = image.rotate(rng.uniform(-1.8, 1.8), fillcolor=255, resample=Image.Resampling.BICUBIC)
    image = image.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 0.9)))
    pixels = image.load()
    for _ in range(4000):
        x, y = rng.randrange(image.width), rng.randrange(image.height)
        pixels[x, y] = rng.choice((0, 90, 200))  # type: ignore[index]
    return image


def _txt(title: str, paragraphs: list[str]) -> bytes:
    return "\n".join([LABEL, "", title, "", *paragraphs, "", LABEL, ""]).encode()


def _csv(header: list[str], rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([f"# {LABEL}"])
    writer.writerow(header)
    writer.writerows(rows)
    writer.writerow([f"# {LABEL}"])
    return out.getvalue().encode()


def _eml(sender: str, to: str, subject: str, body: str, sent: datetime, message_id: str) -> bytes:
    message = EmailMessage(policy=SMTP)
    message["From"], message["To"], message["Subject"] = sender, to, f"[SYNTHETIC] {subject}"
    message["Date"] = format_datetime(sent)
    message["Message-ID"] = message_id
    message["X-Synthetic-Data"] = LABEL
    message.set_content(f"{LABEL}\n\n{body}\n\n{LABEL}\n")
    return message.as_bytes()


# ================================================================== noise helpers
def name_variant(rng: random.Random, person: Person) -> tuple[str, str]:
    options = ["initial", "surname_first"]
    if v.FIRST_NAMES.get(person.first):
        options.append("nickname")
    if person.first in v.MISSPELL or person.last in v.MISSPELL:
        options.append("misspelling")
    if person.middle:
        options.append("middle_name")
    kind = rng.choice(options)
    text = {
        "initial": f"{person.first[0]}. {person.last}",
        "surname_first": f"{person.last.upper()}, {person.first}",
        "nickname": f"{rng.choice(v.FIRST_NAMES.get(person.first) or [person.first])} "
        f"{person.last}",
        "misspelling": f"{v.MISSPELL.get(person.first, person.first)} "
        f"{v.MISSPELL.get(person.last, person.last)}",
        "middle_name": f"{person.first} {person.middle} {person.last}",
    }[kind]
    return text, kind


def _clock(at: datetime) -> str:
    return at.strftime("%H:%M")


@dataclass
class Rendered:
    case_ref: str
    path: str
    title: str
    media_type: str
    category: str
    source: str
    collected_at: datetime | None
    data: bytes


class Renderer:
    def __init__(self, truth: GroundTruth) -> None:
        self.truth = truth
        self.rng = random.Random(truth.seed * 7919 + 1)  # noqa: S311  # nosec B311
        self.people = {p.ref: p for p in truth.people}
        self.vehicles = {x.ref: x for x in truth.vehicles}
        self.adversarial_done = False

    def note(self, **fields: Any) -> None:
        self.truth.noise.append(Noise(**fields))

    def render_case(self, case: Case) -> list[Rendered]:  # noqa: PLR0912, PLR0915 - one document set
        rng, files = self.rng, []
        victim = next(self.people[p.person_ref] for p in case.participants if p.role == "victim")
        suspect = next(self.people[p.person_ref] for p in case.participants if p.role == "suspect")
        witnesses = [self.people[p.person_ref] for p in case.participants if p.role == "witness"]
        vehicle = self.vehicles[case.vehicle_refs[0]] if case.vehicle_refs else None
        report_no = f"HP-2026-{int(case.ref[1:]):05d}"
        prefix = f"{case.ref}/"

        def add(
            name: str,
            title: str,
            media: str,
            category: str,
            source: str,
            data: bytes,
            at: datetime | None = None,
        ) -> None:
            files.append(
                Rendered(
                    case.ref,
                    prefix + name,
                    title,
                    media,
                    category,
                    source,
                    at or case.reported_at,
                    data,
                )
            )

        # ---- incident report (accurate), DOCX + PDF, sometimes a scanned copy
        paragraphs = [
            f"Report number: {report_no}. Agency: {v.AGENCY}.",
            f"Offense: {v.OFFENSE_TITLE[case.offense]}. Occurred: "
            f"{case.occurred_at:%Y-%m-%d} at {_clock(case.occurred_at)}. "
            f"Reported: {_clock(case.reported_at)}.",
            f"Location: {case.location}.",
            f"Victim: {victim.full}, DOB {victim.dob:%m/%d/%Y}, "
            f"phone {victim.phone or 'none given'}, "
            f"address {victim.address}.",
            f"Suspect: described as {suspect.height_cm} cm, {suspect.hair} hair, wearing "
            f"{case.suspect_clothing}."
            + (
                f" Named by the victim as {suspect.full}."
                if case.offense in {"assault", "fraud"}
                else ""
            ),
            (
                f"Vehicle: {vehicle.color} {vehicle.year} {vehicle.make} {vehicle.model}, plate "
                f"{vehicle.plate}."
                if vehicle
                else "No vehicle was identified."
            ),
            f"Property: {', '.join(case.property)}.",
            f"Narrative: {case.summary} Responding officer: {case.officer}.",
        ]
        title = f"Incident report {report_no}"
        add(
            "incident_report.docx",
            title,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "document",
            f"Records system export, {case.officer}",
            _docx(title, paragraphs),
        )
        add(
            "incident_report.pdf",
            f"{title} (PDF)",
            "application/pdf",
            "document",
            f"Records system export, {case.officer}",
            _pdf(title, paragraphs),
        )
        if rng.random() < 0.2:
            add(
                "incident_report_scanned.pdf",
                f"{title} (scanned copy)",
                "application/pdf",
                "document",
                "Paper copy scanned at the front desk",
                _pdf(title, paragraphs, scanned_seed=self.truth.seed + int(case.ref[1:])),
            )

        # ---- witness statements, each with that witness's perspective and errors
        for i, witness in enumerate(witnesses, start=1):
            name = f"witness_statement_{i}." + ("docx" if i % 2 else "txt")
            sentences = [f"Statement of {witness.full}, given to {case.officer}."]
            choice = rng.random()
            if choice < 0.2:
                self.note(
                    kind="missing_time",
                    case_ref=case.ref,
                    document=prefix + name,
                    detail="The statement gives no time for the incident.",
                )
                time_text = "I don't remember what time it was."
            elif choice < 0.45:
                rounded = case.occurred_at.replace(
                    minute=0
                    if case.occurred_at.minute < 15
                    else 30
                    if case.occurred_at.minute < 45
                    else 0
                )
                self.note(
                    kind="time_imprecise",
                    case_ref=case.ref,
                    document=prefix + name,
                    detail=f"'around {_clock(rounded)}' for {_clock(case.occurred_at)}",
                    is_conflict=False,
                    explanation="An approximate time is not a contradiction.",
                )
                time_text = f"It was around {_clock(rounded)}."
            elif choice < 0.6:
                wrong = case.occurred_at + timedelta(
                    minutes=rng.choice((-1, 1)) * rng.randrange(60, 150)
                )
                self.note(
                    kind="time_conflict",
                    case_ref=case.ref,
                    document=prefix + name,
                    detail=f"Witness says {_clock(wrong)}; the incident was at "
                    f"{_clock(case.occurred_at)}.",
                    is_conflict=True,
                )
                time_text = f"It happened at {_clock(wrong)}, I'm sure of it."
            else:
                time_text = f"It was {_clock(case.occurred_at)}."
            sentences.append(time_text)
            clothing = case.suspect_clothing
            if rng.random() < 0.15:
                clothing = rng.choice([c for c in v.CLOTHING if c != case.suspect_clothing])
                self.note(
                    kind="description_conflict",
                    case_ref=case.ref,
                    document=prefix + name,
                    detail=f"Clothing: '{clothing}' vs '{case.suspect_clothing}'",
                    is_conflict=True,
                )
            who = "a person"
            if rng.random() < 0.35:
                who, kind = name_variant(rng, suspect)
                self.note(
                    kind="name_variant",
                    case_ref=case.ref,
                    document=prefix + name,
                    detail=f"'{who}' refers to {suspect.ref} ({suspect.full}); {kind}",
                )
            sentences.append(f"I saw {who} wearing {clothing} near {case.location.split(',')[0]}.")
            if vehicle:
                color = vehicle.color
                if i == 1 and rng.random() < 0.5:
                    color = v.CONFUSABLE[vehicle.color]
                    self.note(
                        kind="description_conflict",
                        case_ref=case.ref,
                        document=prefix + name,
                        detail=f"Vehicle color '{color}' vs registered '{vehicle.color}'",
                        is_conflict=True,
                        explanation="Similar colors at night are often "
                        "confused; still a recorded discrepancy.",
                    )
                sentences.append(f"They left in a {color} car, I think a {vehicle.make}.")
            sentences.append("That is everything I remember. (Fictional statement.)")
            title = f"Witness statement {i} — {witness.full}"
            if name.endswith(".docx"):
                add(
                    name,
                    title,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "document",
                    "Signed statement",
                    _docx(title, sentences),
                )
            else:
                add(
                    name, title, "text/plain", "document", "Typed statement", _txt(title, sentences)
                )

        # ---- supplemental report: an explained clock offset and identifier noise
        sup = [f"Supplemental report to {report_no} by {case.detective}."]
        if case.business:
            offset = rng.randrange(8, 25)
            shown = case.occurred_at + timedelta(minutes=offset)
            sup.append(
                f"Video from {case.business} shows the incident at {_clock(shown)}. The "
                f"camera clock was checked against an atomic clock and runs {offset} "
                "minutes fast."
            )
            self.note(
                kind="time_offset_explained",
                case_ref=case.ref,
                document=prefix + "supplemental_report.docx",
                detail=f"Camera shows {_clock(shown)}; true time {_clock(case.occurred_at)}",
                is_conflict=False,
                explanation=f"Camera clock runs {offset} minutes fast.",
            )
        dob = victim.dob
        if dob.day <= 12 and rng.random() < 0.5:
            transposed = dob.replace(month=dob.day, day=dob.month)
            sup.append(f"Victim {victim.full} (DOB {transposed:%m/%d/%Y}) was re-interviewed.")
            self.note(
                kind="identifier_noise",
                case_ref=case.ref,
                document=prefix + "supplemental_report.docx",
                detail=f"DOB day and month transposed for {victim.ref}",
            )
        else:
            sup.append(f"Victim {victim.full} was re-interviewed and confirmed the account.")
        sup.append("Investigation continues. All persons and places in this file are fictional.")
        add(
            "supplemental_report.docx",
            f"Supplemental report — {report_no}",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "document",
            f"Prepared by {case.detective}",
            _docx(f"Supplemental report {report_no}", sup),
        )

        # ---- fictional registration extract and property log (CSV)
        rows = []
        for vref in case.vehicle_refs:
            car = self.vehicles[vref]
            owner = self.people.get(car.owner_ref or "")
            if owner is None:
                self.note(
                    kind="missing_owner",
                    case_ref=case.ref,
                    document=prefix + "vehicle_registration.csv",
                    detail=f"No registered owner found for {car.plate}",
                )
            rows.append(
                [
                    car.plate,
                    str(car.year),
                    car.make,
                    car.model,
                    car.color,
                    owner.full if owner else "NO RECORD FOUND",
                    owner.address if owner else "",
                ]
            )
        add(
            "vehicle_registration.csv",
            "Vehicle registration extract (fictional)",
            "text/csv",
            "structured_data",
            "Fictional registry query",
            _csv(
                ["plate", "year", "make", "model", "color", "registered_owner", "owner_address"],
                rows,
            ),
        )
        add(
            "property_log.csv",
            "Property and evidence log",
            "text/csv",
            "structured_data",
            "Property room log",
            _csv(
                ["item", "description", "status"],
                [
                    [
                        f"{report_no}-P{j}",
                        item,
                        "reported stolen" if case.offense in {"robbery", "burglary"} else "logged",
                    ]
                    for j, item in enumerate(case.property, start=1)
                ],
            ),
        )

        # ---- text messages for some cases (phone formatting noise, rare adversarial text)
        if rng.random() < 0.4:
            other = rng.choice([suspect, *witnesses])
            rows, start = [], case.occurred_at - timedelta(hours=2)
            texts = [
                "are you around tonight?",
                "yeah, after 9",
                "meet near the store",
                "ok, running late",
                "where are you",
            ]
            if not self.adversarial_done or rng.random() < 0.02:
                texts.insert(2, rng.choice(v.ADVERSARIAL))
                self.adversarial_done = True
                self.note(
                    kind="adversarial_text",
                    case_ref=case.ref,
                    document=prefix + "messages.csv",
                    detail="Instruction-like text inside a message (prompt-injection test).",
                )
            for k, body in enumerate(texts):
                sender, recipient = (victim, other) if k % 2 == 0 else (other, victim)
                phone = sender.phone or "unknown"
                if sender is other and other.phone and k == 1:
                    phone = other.phone.replace("(", "").replace(") ", ".").replace("-", ".")
                    self.note(
                        kind="identifier_noise",
                        case_ref=case.ref,
                        document=prefix + "messages.csv",
                        detail=f"Phone written as {phone} for {other.phone}",
                    )
                rows.append(
                    [
                        (start + timedelta(minutes=7 * k)).isoformat(),
                        phone,
                        recipient.phone or "unknown",
                        body,
                    ]
                )
            add(
                "messages.csv",
                "Text message export (fictional)",
                "text/csv",
                "structured_data",
                "Consent download from the victim's phone",
                _csv(["sent_at", "from", "to", "body"], rows),
                at=case.reported_at,
            )

        # ---- emails for fraud cases and some others
        if case.offense == "fraud" or rng.random() < 0.15:
            sent = case.occurred_at - timedelta(days=2)
            from_addr = f"billing@{rng.choice(v.EMAIL_DOMAINS)}"
            to = victim.email or f"{victim.first.lower()}@example.com"
            body = (
                f"Dear {victim.first}, your account with {case.business or 'our company'} is "
                "past due. Pay by prepaid card today to avoid suspension. (Fictional message.)"
            )
            add(
                "email_1.eml",
                "Email received by the victim",
                "message/rfc822",
                "email",
                "Forwarded by the victim",
                _eml(
                    from_addr,
                    to,
                    "Account past due",
                    body,
                    sent,
                    f"<{case.ref.lower()}-1@harrow-point.test>",
                ),
            )
        return files


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def generate(seed: int, n_cases: int, out: Path) -> dict[str, Any]:
    """Write the corpus, ``manifest.json``, and ``ground_truth.json`` under ``out``."""
    truth = build_world(seed, n_cases)
    renderer = Renderer(truth)
    files: list[Rendered] = []
    for case in truth.cases:
        files += renderer.render_case(case)
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "label": LABEL,
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "cases": [
            {
                "ref": c.ref,
                "title": c.title,
                "offense_category": v.OFFENSE_TITLE[c.offense],
                "summary": f"{c.summary} ({LABEL})",
            }
            for c in truth.cases
        ],
        "files": [],
    }
    for item in files:
        path = out / item.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(item.data)
        manifest["files"].append(
            {
                "case_ref": item.case_ref,
                "path": item.path,
                "title": item.title,
                "media_type": item.media_type,
                "category": item.category,
                "source": item.source,
                "collected_at": item.collected_at.isoformat() if item.collected_at else None,
                "size": len(item.data),
                "sha256": sha256(item.data),
            }
        )
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (out / "ground_truth.json").write_text(truth.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return manifest
