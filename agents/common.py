"""Shared helpers for analytical components ("agents").

An agent here is an orchestrated analytical component. Most are deterministic software;
a language model is used only where configured, and never for anything a conventional
algorithm does more reliably."""
from __future__ import annotations

import time
from contextlib import contextmanager

from sqlalchemy.orm import Session

from engines.documents.extract import extract_entities, injection_markers
from engines.retrieval.search import index_passage
from nexus_core.config import get_settings
from nexus_core.models import (
    DocumentPassage,
    Evidence,
    EvidenceVersion,
    ExtractedEntity,
    ModelExecution,
    Observation,
)
from nexus_core.storage import Vault
from security.audit import custody

SERVICE = "service:nexus-worker"


@contextmanager
def model_run(db: Session, ev: Evidence | None, *, model: str, version: str, task: str, params: dict | None = None,
              job_id: str | None = None, org_id: str | None = None, case_id: str | None = None):
    """Record every model invocation (name, version, parameters, duration, outcome)."""
    rec = ModelExecution(org_id=ev.org_id if ev else org_id, case_id=ev.case_id if ev else case_id,
                         evidence_id=ev.id if ev else None, job_id=job_id, model_name=model, model_version=version,
                         task=task, params=params or {})
    t0 = time.perf_counter()
    try:
        yield rec
    except Exception as e:
        rec.ok, rec.detail = False, f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        rec.duration_ms = int((time.perf_counter() - t0) * 1000)
        db.add(rec)
        db.flush()


def observe(db: Session, ev: Evidence, *, kind: str, text: str, method: str, classification: str = "computed_result",
            data: dict | None = None, locator: dict | None = None, model_execution_id: str | None = None) -> Observation:
    ob = Observation(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, kind=kind, classification=classification,
                     text=text, data=data or {}, locator=locator or {}, method=method, model_execution_id=model_execution_id)
    db.add(ob)
    return ob


def add_passage(db: Session, ev: Evidence, text: str, *, source_kind: str, method: str, ordinal: int,
                page_number: int | None = None, char_start: int | None = None, char_end: int | None = None,
                locator: dict | None = None, month_first: bool = True) -> DocumentPassage:
    loc = dict(locator or {})
    markers = injection_markers(text)
    if markers:
        loc["instruction_like_text"] = markers  # data-quality flag; the text is still only ever treated as data
    p = DocumentPassage(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, source_kind=source_kind,
                        page_number=page_number, ordinal=ordinal, char_start=char_start, char_end=char_end,
                        locator=loc, text=text, extraction_method=method)
    db.add(p)
    db.flush()
    index_passage(db, p)
    for e in extract_entities(text, month_first, persons=get_settings().person_index):
        db.add(ExtractedEntity(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, passage_id=p.id, type=e.type,
                               value=e.value[:500], normalized=e.normalized[:500], char_start=e.start, char_end=e.end,
                               method="pattern-rules-v1"))
    if markers:
        observe(db, ev, kind="instruction_like_text", classification="computed_result", method="pattern-rules-v1",
                text=f"Text resembling instructions addressed to an AI system was found in this evidence ({', '.join(markers)}). "
                     "It is handled strictly as evidence content and is never followed.",
                data={"markers": markers}, locator={"passage_id": p.id, "page": page_number, **loc})
    return p


def add_derived(db: Session, vault: Vault, ev: Evidence, *, kind: str, name: str, data: bytes, media_type: str,
                params: dict | None = None, created_by: str = SERVICE) -> EvidenceVersion:
    key, digest = vault.put_derived(ev.id, name, data)
    v = EvidenceVersion(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, kind=kind, storage_key=key,
                        sha256=digest, media_type=media_type, params=params or {}, created_by=created_by)
    db.add(v)
    db.flush()
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=created_by, action="derived_artifact",
            evidence_sha256=ev.sha256, context={"derived_kind": kind, "derived_sha256": digest, "params": params or {},
                                                "version_id": v.id})
    return v


def clear_analysis(db: Session, ev: Evidence) -> None:
    """Remove machine-generated analysis rows for an evidence item before re-processing.
    Originals, custody, audit, findings and investigator corrections are never touched here."""
    from sqlalchemy import delete

    from nexus_core import models as m

    for model in (m.Observation, m.ImageRegion, m.DetectedObject, m.ExtractedEntity, m.Embedding, m.DocumentPassage,
                  m.DocumentPage, m.Document, m.EvidenceMetadata, m.VideoFrame, m.Event):
        db.execute(delete(model).where(model.evidence_id == ev.id))
    db.execute(delete(m.EvidenceHash).where(m.EvidenceHash.evidence_id == ev.id, m.EvidenceHash.algorithm != "sha256"))
    db.execute(delete(m.AudioSegment).where(m.AudioSegment.evidence_id == ev.id, m.AudioSegment.corrected_text.is_(None)))
