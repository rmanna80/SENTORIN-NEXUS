"""SQLAlchemy schema for SENTORIN NEXUS.

Conventions
-----------
* Every case-scoped row carries ``org_id`` and ``case_id`` so isolation can be enforced
  in a single WHERE clause (and by Postgres row-level security later, if required).
* Primary keys are opaque UUID strings.
* ``classification`` on observations / events uses the fact-vs-inference vocabulary
  required by the product principles (see CLASSIFICATIONS).
* Types are portable (SQLite for development and tests, PostgreSQL in deployment).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .db import Base

CLASSIFICATIONS = (
    "verified_observation",
    "reported_statement",
    "extracted_metadata",
    "computed_result",
    "possible_connection",
    "ai_hypothesis",
    "contradicted_claim",
    "unknown",
    "investigator_verified",
)
EVIDENCE_STATES = (
    "uploaded", "validating", "processing", "analyzing", "completed",
    "requires_review", "failed", "quarantined",
)
REVIEW_STATUSES = (
    "new", "under_review", "verified", "partially_verified", "rejected", "inconclusive", "superseded",
)
CASE_STATUSES = ("open", "active", "suspended", "closed", "archived")


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes on every backend (SQLite drops tzinfo; this restores it on load)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC) if value is not None else None

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(UTC)


def pk() -> Mapped[str]:
    return mapped_column(String(36), primary_key=True, default=uid)


def ts(**kw) -> Mapped[datetime]:
    return mapped_column(UTCDateTime, default=now, **kw)


def fk(target: str, **kw) -> Mapped[str]:
    return mapped_column(String(36), ForeignKey(target, ondelete=kw.pop("ondelete", "RESTRICT")), index=True, **kw)


class CaseScoped:
    org_id: Mapped[str] = mapped_column(String(36), ForeignKey("organizations.id"), index=True)
    case_id: Mapped[str] = mapped_column(String(36), ForeignKey("cases.id"), index=True)


# --------------------------------------------------------------------------- identity

class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = ts()


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = fk("organizations.id")
    name: Mapped[str] = mapped_column(String(200))
    __table_args__ = (UniqueConstraint("org_id", "name"),)


role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", String(36), ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[str] = pk()
    code: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str] = mapped_column(String(300), default="")


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    permissions: Mapped[list[Permission]] = relationship(secondary=role_permissions, lazy="selectin")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = fk("organizations.id")
    department_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("departments.id"), nullable=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    role_id: Mapped[str] = fk("roles.id")
    role: Mapped[Role] = relationship(lazy="joined")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_secret: Mapped[str | None] = mapped_column(String(200), nullable=True)  # sealed under the vault key ("enc1:...")
    totp_last_step: Mapped[int] = mapped_column(Integer, default=0)  # each code is accepted once
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # bump to revoke all sessions
    created_at: Mapped[datetime] = ts()
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


# --------------------------------------------------------------------------- cases

class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = fk("organizations.id")
    case_number: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80), default="general")
    status: Mapped[str] = mapped_column(String(20), default="open")
    context: Mapped[str] = mapped_column(Text, default="")  # investigator-supplied case context
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_seq: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()
    updated_at: Mapped[datetime] = ts(onupdate=now)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "case_number"),)


class CaseMembership(Base):
    __tablename__ = "case_memberships"
    id: Mapped[str] = pk()
    case_id: Mapped[str] = fk("cases.id", ondelete="CASCADE")
    user_id: Mapped[str] = fk("users.id", ondelete="CASCADE")
    access: Mapped[str] = mapped_column(String(20), default="investigator")  # lead|investigator|collaborator|viewer
    added_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("case_id", "user_id"),)


class InvestigatorNote(Base, CaseScoped):
    __tablename__ = "investigator_notes"
    id: Mapped[str] = pk()
    author_id: Mapped[str] = fk("users.id")
    kind: Mapped[str] = mapped_column(String(20), default="note")  # note | question
    text: Mapped[str] = mapped_column(Text)
    evidence_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = ts()


ACTION_STATUSES = ("open", "in_progress", "done", "not_pursued")
ACTION_KINDS = ("lead", "task", "request")


class ActionItem(Base, CaseScoped):
    """Something a person has decided needs doing in a case: a lead to follow, a record to obtain, a check to make.
    Always created by a person (never by analysis) and never closed without a written outcome."""
    __tablename__ = "action_items"
    id: Mapped[str] = pk()
    number: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(20), default="task")
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    outcome: Mapped[str] = mapped_column(Text, default="")
    finding_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    evidence_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    assigned_to_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    due_date: Mapped[str] = mapped_column(String(10), default="")  # YYYY-MM-DD or empty
    created_by_id: Mapped[str] = fk("users.id")
    history: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = ts()
    updated_at: Mapped[datetime] = ts(onupdate=now)
    __table_args__ = (UniqueConstraint("case_id", "number"),)


class ProtectedDetail(Base, CaseScoped):
    """A piece of text a person has said must not appear in copies released outside the case team (a child's name,
    a witness's address). Entered by a person, never by analysis. Removing one keeps the row, so the record shows
    what was protected at the time each redacted package was produced."""
    __tablename__ = "protected_details"
    id: Mapped[str] = pk()
    text: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(30), default="other")
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by_id: Mapped[str] = fk("users.id")
    created_at: Mapped[datetime] = ts()
    removed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    removed_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


# --------------------------------------------------------------------------- evidence

class Evidence(Base, CaseScoped):
    __tablename__ = "evidence"
    id: Mapped[str] = pk()
    evidence_number: Mapped[str] = mapped_column(String(40))  # human identifier, unique per case
    original_filename: Mapped[str] = mapped_column(String(500))
    declared_mime: Mapped[str] = mapped_column(String(120), default="")
    detected_type: Mapped[str] = mapped_column(String(40), default="")  # jpeg, pdf, mp4 ...
    kind: Mapped[str] = mapped_column(String(20), default="other")  # image|document|video|audio|data|other
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="uploaded", index=True)
    status_detail: Mapped[str] = mapped_column(Text, default="")
    duplicate_of_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    acquisition: Mapped[dict] = mapped_column(JSON, default=dict)  # who/when/how acquired, as reported
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_by: Mapped[str] = fk("users.id")
    uploaded_at: Mapped[datetime] = ts()
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    __table_args__ = (UniqueConstraint("case_id", "evidence_number"), Index("ix_evidence_case_sha", "case_id", "sha256"))


class EvidenceVersion(Base, CaseScoped):
    """A derived artifact (preview, enhancement, extracted frame, extracted audio...).
    Originals are never modified; every transformation lands here with its parameters."""
    __tablename__ = "evidence_versions"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(40))  # preview|enhancement|frame|audio_extract|ela
    storage_key: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    media_type: Mapped[str] = mapped_column(String(80), default="application/octet-stream")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(80))  # user id or service name
    created_at: Mapped[datetime] = ts()


class EvidenceMetadata(Base, CaseScoped):
    __tablename__ = "evidence_metadata"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    source: Mapped[str] = mapped_column(String(40))  # exif|container|pdf|filesystem|ffprobe
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    extracted_at: Mapped[datetime] = ts()


class EvidenceHash(Base, CaseScoped):
    __tablename__ = "evidence_hashes"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    algorithm: Mapped[str] = mapped_column(String(20))  # sha256|phash|dhash
    value: Mapped[str] = mapped_column(String(128), index=True)
    computed_at: Mapped[datetime] = ts()


class Observation(Base, CaseScoped):
    """Atomic, source-located statement produced by a pipeline."""
    __tablename__ = "observations"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(40), index=True)  # object|ocr_text|quality|scene|color|integrity|...
    classification: Mapped[str] = mapped_column(String(30), default="computed_result")
    text: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    locator: Mapped[dict] = mapped_column(JSON, default=dict)  # {page|bbox|frame|t_start|t_end|passage_id}
    method: Mapped[str] = mapped_column(String(200))
    model_execution_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = ts()


class ImageRegion(Base, CaseScoped):
    __tablename__ = "image_regions"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(20))  # ocr|tile|manual
    x: Mapped[int] = mapped_column(Integer)
    y: Mapped[int] = mapped_column(Integer)
    w: Mapped[int] = mapped_column(Integer)
    h: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # raw engine score, not a probability of truth
    method: Mapped[str] = mapped_column(String(200), default="")
    frame_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class DetectedObject(Base, CaseScoped):
    __tablename__ = "detected_objects"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    label: Mapped[str] = mapped_column(String(80), index=True)
    score: Mapped[float] = mapped_column(Float)  # raw detector score (uncalibrated)
    x: Mapped[int] = mapped_column(Integer)
    y: Mapped[int] = mapped_column(Integer)
    w: Mapped[int] = mapped_column(Integer)
    h: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(200))
    frame_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Document(Base, CaseScoped):
    __tablename__ = "documents"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE", unique=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    doc_type: Mapped[str] = mapped_column(String(60), default="unclassified")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")  # extractive summary (verbatim sentences)
    summary_method: Mapped[str] = mapped_column(String(200), default="")


class DocumentPage(Base, CaseScoped):
    __tablename__ = "document_pages"
    id: Mapped[str] = pk()
    document_id: Mapped[str] = fk("documents.id", ondelete="CASCADE")
    evidence_id: Mapped[str] = mapped_column(String(36), index=True)
    page_number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    extraction_method: Mapped[str] = mapped_column(String(200), default="")  # native-text | ocr | transcript
    tables: Mapped[list] = mapped_column(JSON, default=list)


class DocumentPassage(Base, CaseScoped):
    """Citable unit of text: a paragraph of a document page, an OCR block of an image,
    or a transcript segment of audio/video."""
    __tablename__ = "document_passages"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    source_kind: Mapped[str] = mapped_column(String(20), default="document")  # document|image_ocr|transcript|description
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    locator: Mapped[dict] = mapped_column(JSON, default=dict)
    text: Mapped[str] = mapped_column(Text)
    extraction_method: Mapped[str] = mapped_column(String(200), default="")


class VideoFrame(Base, CaseScoped):
    __tablename__ = "video_frames"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    frame_index: Mapped[int] = mapped_column(Integer)
    timestamp_s: Mapped[float] = mapped_column(Float)
    is_keyframe: Mapped[bool] = mapped_column(Boolean, default=False)
    scene_index: Mapped[int] = mapped_column(Integer, default=0)
    storage_key: Mapped[str] = mapped_column(String(200))
    phash: Mapped[str] = mapped_column(String(32), default="")


class AudioSegment(Base, CaseScoped):
    __tablename__ = "audio_segments"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    ordinal: Mapped[int] = mapped_column(Integer)
    t_start: Mapped[float] = mapped_column(Float)
    t_end: Mapped[float] = mapped_column(Float)
    machine_text: Mapped[str] = mapped_column(Text)
    engine_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)  # raw engine value
    corrected_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    corrected_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    method: Mapped[str] = mapped_column(String(200), default="")
    passage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ExtractedEntity(Base, CaseScoped):
    __tablename__ = "extracted_entities"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    passage_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    type: Mapped[str] = mapped_column(String(30), index=True)  # date|time|datetime|money|evidence_ref|attachment_ref|location|organization|identifier|coordinate
    value: Mapped[str] = mapped_column(String(500))
    normalized: Mapped[str] = mapped_column(String(500), default="", index=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method: Mapped[str] = mapped_column(String(200), default="")


class Embedding(Base, CaseScoped):
    __tablename__ = "embeddings"
    id: Mapped[str] = pk()
    owner_type: Mapped[str] = mapped_column(String(20))  # passage|image|frame
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    model: Mapped[str] = mapped_column(String(120))
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32 little-endian
    __table_args__ = (Index("ix_embeddings_case_owner", "case_id", "owner_type", "model"),)


# --------------------------------------------------------------------------- intelligence

class GraphNode(Base, CaseScoped):
    __tablename__ = "graph_nodes"
    id: Mapped[str] = pk()
    type: Mapped[str] = mapped_column(String(30), index=True)
    key: Mapped[str] = mapped_column(String(300))  # stable natural key within the case
    label: Mapped[str] = mapped_column(String(500))
    ref_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("case_id", "type", "key"),)


class GraphEdge(Base, CaseScoped):
    __tablename__ = "graph_edges"
    id: Mapped[str] = pk()
    source_id: Mapped[str] = fk("graph_nodes.id", ondelete="CASCADE")
    target_id: Mapped[str] = fk("graph_nodes.id", ondelete="CASCADE")
    relation: Mapped[str] = mapped_column(String(40), index=True)
    hypothetical: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(200))
    verification_status: Mapped[str] = mapped_column(String(30), default="unverified")
    explanation: Mapped[str] = mapped_column(Text, default="")
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("case_id", "source_id", "target_id", "relation"),)


class Event(Base, CaseScoped):
    """Timeline entry. ``original_value`` is preserved verbatim; normalization is additive."""
    __tablename__ = "events"
    id: Mapped[str] = pk()
    evidence_id: Mapped[str] = fk("evidence.id", ondelete="CASCADE")
    kind: Mapped[str] = mapped_column(String(40))  # reported_event|capture_time|file_time|acquisition|upload|recording_time
    classification: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(Text)
    original_value: Mapped[str] = mapped_column(String(300))
    start_utc: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    end_utc: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    precision: Mapped[str] = mapped_column(String(20), default="unknown")  # second|minute|hour|day|month|relative|unknown
    timezone_assumed: Mapped[str] = mapped_column(String(60), default="")
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    locator: Mapped[dict] = mapped_column(JSON, default=dict)
    method: Mapped[str] = mapped_column(String(200))
    build_id: Mapped[str] = mapped_column(String(36), index=True, default="")


class Timeline(Base, CaseScoped):
    """One reconstruction run: conflicts and unaccounted intervals computed from events."""
    __tablename__ = "timelines"
    id: Mapped[str] = pk()
    created_at: Mapped[datetime] = ts()
    event_count: Mapped[int] = mapped_column(Integer, default=0)
    conflicts: Mapped[list] = mapped_column(JSON, default=list)
    gaps: Mapped[list] = mapped_column(JSON, default=list)
    unplaced: Mapped[list] = mapped_column(JSON, default=list)
    params: Mapped[dict] = mapped_column(JSON, default=dict)


class Contradiction(Base, CaseScoped):
    __tablename__ = "contradictions"
    id: Mapped[str] = pk()
    kind: Mapped[str] = mapped_column(String(40))  # value_conflict|time_conflict|...
    passage_a_id: Mapped[str] = mapped_column(String(36), index=True)
    passage_b_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_a_id: Mapped[str] = mapped_column(String(36))
    evidence_b_id: Mapped[str] = mapped_column(String(36))
    quote_a: Mapped[str] = mapped_column(Text)
    quote_b: Mapped[str] = mapped_column(Text)
    differing: Mapped[list] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("case_id", "fingerprint"),)


class Anomaly(Base, CaseScoped):
    __tablename__ = "anomalies"
    id: Mapped[str] = pk()
    category: Mapped[str] = mapped_column(String(60), index=True)
    description: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    locators: Mapped[list] = mapped_column(JSON, default=list)
    benign_explanations: Mapped[list] = mapped_column(JSON, default=list)
    data_quality_severity: Mapped[str] = mapped_column(String(10), default="low")  # low|medium|high — about the data, never a person
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    verification_procedure: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(200))
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (UniqueConstraint("case_id", "fingerprint"),)


class Hypothesis(Base, CaseScoped):
    __tablename__ = "hypotheses"
    id: Mapped[str] = pk()
    origin: Mapped[str] = mapped_column(String(20), default="investigator")  # investigator|system
    statement: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    author_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)  # latest hypothesis+skeptic analysis
    analysis_history: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = ts()
    updated_at: Mapped[datetime] = ts(onupdate=now)


class Finding(Base, CaseScoped):
    __tablename__ = "findings"
    id: Mapped[str] = pk()
    number: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60), index=True)
    classification: Mapped[str] = mapped_column(String(30), default="computed_result")
    source_type: Mapped[str] = mapped_column(String(30), default="")  # contradiction|anomaly|cross_image|missing|hypothesis|manual
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    extraction_method: Mapped[str] = mapped_column(String(200), default="")
    model_version: Mapped[str] = mapped_column(String(200), default="")
    alternative_explanations: Mapped[list] = mapped_column(JSON, default=list)
    uncertainty: Mapped[str] = mapped_column(Text, default="")
    verification_procedure: Mapped[str] = mapped_column(Text, default="")
    review_status: Mapped[str] = mapped_column(String(24), default="new", index=True)
    assigned_reviewer_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewer_notes: Mapped[str] = mapped_column(Text, default="")
    verification_report: Mapped[dict] = mapped_column(JSON, default=dict)  # Verification Analyst output
    revision: Mapped[int] = mapped_column(Integer, default=1)
    revision_history: Mapped[list] = mapped_column(JSON, default=list)
    affected_by_evidence: Mapped[list] = mapped_column(JSON, default=list)  # new evidence that may affect this
    created_at: Mapped[datetime] = ts()
    updated_at: Mapped[datetime] = ts(onupdate=now)
    citations: Mapped[list[Citation]] = relationship(
        primaryjoin="and_(Citation.owner_id==Finding.id, Citation.owner_type=='finding')",
        foreign_keys="Citation.owner_id", lazy="selectin", viewonly=True,
    )
    __table_args__ = (UniqueConstraint("case_id", "fingerprint"),)


class Citation(Base, CaseScoped):
    __tablename__ = "citations"
    id: Mapped[str] = pk()
    owner_type: Mapped[str] = mapped_column(String(20))  # finding|chat|hypothesis|report
    owner_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_id: Mapped[str] = fk("evidence.id")
    stance: Mapped[str] = mapped_column(String(20), default="supports")  # supports|contradicts|context
    passage_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    locator: Mapped[dict] = mapped_column(JSON, default=dict)
    quote: Mapped[str] = mapped_column(Text, default="")
    extraction_method: Mapped[str] = mapped_column(String(200), default="")
    validated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = ts()


class ReviewRecord(Base, CaseScoped):
    __tablename__ = "review_records"
    id: Mapped[str] = pk()
    finding_id: Mapped[str] = fk("findings.id", ondelete="CASCADE")
    reviewer_id: Mapped[str] = fk("users.id")
    from_status: Mapped[str] = mapped_column(String(24))
    to_status: Mapped[str] = mapped_column(String(24))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = ts()


class ChatMessage(Base, CaseScoped):
    __tablename__ = "chat_messages"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = fk("users.id")
    role: Mapped[str] = mapped_column(String(12))  # user|assistant
    content: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = ts()


# --------------------------------------------------------------------------- operations

class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = mapped_column(String(36), index=True)
    case_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    parent_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    type: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|succeeded|failed|canceled|paused
    priority: Mapped[int] = mapped_column(Integer, default=100)
    depends_on: Mapped[list] = mapped_column(JSON, default=list)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    requested_by: Mapped[str] = mapped_column(String(80), default="system")
    worker: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = ts()
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ModelConfiguration(Base):
    __tablename__ = "model_configurations"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(120), unique=True)
    task: Mapped[str] = mapped_column(String(40))  # object_detection|ocr|stt|text_embedding|image_embedding|llm
    provider: Mapped[str] = mapped_column(String(60))
    version: Mapped[str] = mapped_column(String(120), default="")
    license: Mapped[str] = mapped_column(String(120), default="")
    file_sha256: Mapped[str] = mapped_column(String(64), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    available: Mapped[bool] = mapped_column(Boolean, default=False)
    status_detail: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = ts(onupdate=now)


class ModelExecution(Base):
    __tablename__ = "model_executions"
    id: Mapped[str] = pk()
    org_id: Mapped[str] = mapped_column(String(36), index=True)
    case_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    model_name: Mapped[str] = mapped_column(String(120), index=True)
    model_version: Mapped[str] = mapped_column(String(200), default="")
    task: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = ts()


class Report(Base, CaseScoped):
    __tablename__ = "reports"
    id: Mapped[str] = pk()
    type: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    author_id: Mapped[str] = fk("users.id")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved
    approved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    content_sha256: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = ts()


class AuditEvent(Base):
    """Hash-chained (tamper-evident) audit log. Rows are append-only by convention and
    by trigger where the database supports it (see database/migrations)."""
    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=uid)
    org_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    case_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    actor: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(80), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str] = mapped_column(String(64), default="")
    at: Mapped[str] = mapped_column(String(40))  # ISO-8601 string: hashed exactly as stored
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class AuditCheckpoint(Base):
    """A signed statement of the audit log's head and every chain of custody's head at one moment
    (``security.checkpoints``). Append-only, like the logs it covers."""
    __tablename__ = "audit_checkpoints"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=uid)
    audit_seq: Mapped[int] = mapped_column(Integer)
    audit_head: Mapped[str] = mapped_column(String(64))
    custody_seq: Mapped[int] = mapped_column(Integer)
    custody_root: Mapped[str] = mapped_column(String(64))
    custody_chains: Mapped[int] = mapped_column(Integer)
    prev_checkpoint_digest: Mapped[str] = mapped_column(String(64))
    signed_at: Mapped[str] = mapped_column(String(40))  # ISO-8601 string: signed exactly as stored
    key_id: Mapped[str] = mapped_column(String(16))
    signature: Mapped[str] = mapped_column(String(200))


class CustodyEvent(Base):
    __tablename__ = "chain_of_custody_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=uid)
    org_id: Mapped[str] = mapped_column(String(36), index=True)
    case_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence_id: Mapped[str] = mapped_column(String(36), index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(40))
    evidence_sha256: Mapped[str] = mapped_column(String(64))
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    at: Mapped[str] = mapped_column(String(40))
    prev_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class SecurityEvent(Base):
    __tablename__ = "security_events"
    id: Mapped[str] = pk()
    org_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)
    severity: Mapped[str] = mapped_column(String(10), default="info")
    actor: Mapped[str] = mapped_column(String(254), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = ts()


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[str] = pk()
    suite: Mapped[str] = mapped_column(String(80))
    pipeline_config: Mapped[dict] = mapped_column(JSON, default=dict)
    model_versions: Mapped[dict] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = ts()
