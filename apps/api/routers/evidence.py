from __future__ import annotations

import io
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from agents import coordinator, vision_analyst
from agents.common import add_derived
from apps.api.deps import client_ip, current_user, page, ser
from engines.metadata.filetype import T
from engines.vision import analysis as va
from nexus_core.db import get_db
from nexus_core.models import (
    AudioSegment,
    DetectedObject,
    Document,
    DocumentPage,
    DocumentPassage,
    Evidence,
    EvidenceHash,
    EvidenceMetadata,
    EvidenceVersion,
    ExtractedEntity,
    ImageRegion,
    Observation,
    User,
    VideoFrame,
)
from nexus_core.storage import Vault, VaultError
from security.audit import audit, custody, verify_custody_chain
from security.authorization import case_for

router = APIRouter(tags=["evidence"])


def _ev_out(e: Evidence) -> dict:
    return ser(e, "id", "case_id", "evidence_number", "original_filename", "detected_type", "kind", "size_bytes", "sha256", "status",
               "status_detail", "duplicate_of_id", "description", "acquisition", "is_synthetic", "uploaded_by", "uploaded_at", "processed_at")


def _get(db: Session, user: User, evidence_id: str, permission: str = "evidence.read") -> Evidence:
    ev = db.get(Evidence, evidence_id)
    if ev is None or ev.org_id != user.org_id:
        raise HTTPException(404, "evidence not found")
    case_for(db, user, ev.case_id, permission)  # 404 when the caller is not a member of the case
    return ev


def _readable(ev: Evidence) -> None:
    if ev.status == "quarantined":
        raise HTTPException(409, "evidence is quarantined; content is not served")


@router.post("/evidence/upload", status_code=201)
def upload(request: Request, case_id: str = Form(...), files: list[UploadFile] = File(...), description: str = Form(""),
           acquired_by: str = Form(""), acquired_at: str = Form(""), acquired_from: str = Form(""), acquisition_method: str = Form(""),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.upload")
    if case.status == "archived":
        raise HTTPException(409, "case is archived")
    if len(files) > 200:
        raise HTTPException(400, "at most 200 files per request")
    acq = {k: v for k, v in {"acquired_by": acquired_by, "acquired_at": acquired_at, "acquired_from": acquired_from,
                             "method": acquisition_method}.items() if v.strip()}
    vault, out = Vault(), []
    for f in files:
        for attempt in range(6):
            try:
                ev = coordinator.ingest(db, vault, case=case, user=user, stream=f.file, filename=f.filename or "unnamed",
                                        declared_mime=f.content_type or "", description=description, acquisition=acq, ip=client_ip(request))
                db.commit()
                out.append({**_ev_out(ev), "accepted": ev.status != "quarantined"})
            except coordinator.IngestRejected as e:
                db.rollback()
                out.append({"original_filename": f.filename, "accepted": False, "status": "rejected", "status_detail": str(e)})
            except OperationalError as e:
                # SQLite only: the worker committed while this request held an older view of the database, so the
                # write is refused at once ("database is locked"); the busy timeout does not cover that case.
                # Nothing of this file was kept: start it again from its first byte.
                db.rollback()
                if "locked" not in str(e).lower() or attempt == 5:
                    raise
                time.sleep(0.15 * (attempt + 1))
                f.file.seek(0)
                continue
            break
    return {"items": out, "accepted": sum(1 for o in out if o["accepted"]), "rejected": sum(1 for o in out if not o["accepted"])}


@router.get("/evidence")
def list_evidence(case_id: str, kind: str = "", status: str = "", q: str = "", limit: int = 100, offset: int = 0,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = case_for(db, user, case_id, "evidence.read")
    query = select(Evidence).where(Evidence.case_id == case.id).order_by(Evidence.evidence_number)
    if kind:
        query = query.where(Evidence.kind == kind)
    if status:
        query = query.where(Evidence.status == status)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Evidence.original_filename.ilike(like), Evidence.evidence_number.ilike(like), Evidence.description.ilike(like)))
    return page(db, query, limit, offset, _ev_out)


@router.get("/evidence/{evidence_id}")
def get_evidence(evidence_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    src = db.get(Evidence, ev.duplicate_of_id) if ev.duplicate_of_id else ev  # analysis of an exact duplicate lives on the original
    doc = db.execute(select(Document).where(Document.evidence_id == src.id)).scalar_one_or_none()
    out = {
        **_ev_out(ev),
        "analysis_source": None if src.id == ev.id else {"id": src.id, "evidence_number": src.evidence_number},
        "metadata": [ser(m, "source", "data", "extracted_at") for m in db.execute(select(EvidenceMetadata).where(EvidenceMetadata.evidence_id == src.id)).scalars()],
        "hashes": [ser(h, "algorithm", "value") for h in db.execute(select(EvidenceHash).where(EvidenceHash.evidence_id.in_({ev.id, src.id}))).scalars()],
        "observations": [ser(o, "id", "kind", "classification", "text", "data", "locator", "method", "created_at")
                         for o in db.execute(select(Observation).where(Observation.evidence_id.in_({ev.id, src.id})).order_by(Observation.created_at)).scalars()],
        "versions": [ser(v, "id", "kind", "sha256", "media_type", "params", "created_by", "created_at")
                     for v in db.execute(select(EvidenceVersion).where(EvidenceVersion.evidence_id == src.id).order_by(EvidenceVersion.created_at)).scalars()],
        "objects": [ser(o, "id", "label", "score", "x", "y", "w", "h", "method", "frame_id")
                    for o in db.execute(select(DetectedObject).where(DetectedObject.evidence_id == src.id)).scalars()],
        "regions": [ser(r, "id", "kind", "x", "y", "w", "h", "text", "score", "method", "frame_id")
                    for r in db.execute(select(ImageRegion).where(ImageRegion.evidence_id == src.id)).scalars()],
        "document": ser(doc, "id", "title", "doc_type", "page_count", "summary", "summary_method") if doc else None,
        "entities": [ser(e, "type", "value", "normalized", "passage_id") for e in db.execute(
            select(ExtractedEntity).where(ExtractedEntity.evidence_id == src.id).limit(500)).scalars()],
        "custody_chain": verify_custody_chain(db, ev.id),
    }
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="access", evidence_sha256=ev.sha256,
            context={"via": "api.evidence.detail", "ip": client_ip(request)})
    db.commit()
    return out


@router.get("/evidence/{evidence_id}/file")
def download_original(evidence_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id, "evidence.download")
    _readable(ev)
    # Streamed chunk by chunk (constant memory). Each chunk is authenticated before it is sent; the first is read
    # before the response starts, so a missing, moved or re-keyed file fails cleanly instead of mid-transfer.
    chunks = Vault().open(ev.storage_key)
    try:
        first = next(chunks, b"")
    except VaultError as e:
        raise HTTPException(409, f"stored original cannot be read: {e}") from e
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="download", evidence_sha256=ev.sha256,
            context={"ip": client_ip(request), "bytes": ev.size_bytes})
    audit(db, actor=user.id, action="evidence.download", org_id=ev.org_id, case_id=ev.case_id, target_type="evidence", target_id=ev.id, ip=client_ip(request))
    db.commit()

    def body():
        yield first
        yield from chunks

    return StreamingResponse(body(), media_type="application/octet-stream",
                             headers={"Content-Disposition": f'attachment; filename="{ev.original_filename}"', "X-Evidence-SHA256": ev.sha256,
                                      "Content-Length": str(ev.size_bytes)})


@router.get("/evidence/{evidence_id}/view")
def view(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Safe in-browser view: images are served as the re-encoded preview (never the original bytes);
    audio/video are served as media for playback."""
    ev = _get(db, user, evidence_id)
    _readable(ev)
    src = db.get(Evidence, ev.duplicate_of_id) if ev.duplicate_of_id else ev
    vault = Vault()
    if src.kind == "image":
        v = db.execute(select(EvidenceVersion).where(EvidenceVersion.evidence_id == src.id, EvidenceVersion.kind == "preview")).scalars().first()
        if v is None:
            raise HTTPException(409, "preview not available yet")
        return Response(vault.get(v.storage_key), media_type="image/jpeg")
    if src.kind in ("audio", "video"):
        return Response(vault.get(src.storage_key), media_type=T[src.detected_type].mime)
    raise HTTPException(400, "use the pages endpoints for documents")


@router.get("/evidence/{evidence_id}/full")
def full_resolution(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Full-resolution pixels re-encoded as PNG for examination (pixel coordinates match the original)."""
    ev = _get(db, user, evidence_id)
    _readable(ev)
    src = db.get(Evidence, ev.duplicate_of_id) if ev.duplicate_of_id else ev
    if src.kind != "image":
        raise HTTPException(400, "not an image")
    buf = io.BytesIO()
    va.load_rgb(Vault().get(src.storage_key)).save(buf, "PNG", compress_level=3)
    return Response(buf.getvalue(), media_type="image/png")


@router.get("/evidence/{evidence_id}/versions/{version_id}")
def get_version(evidence_id: str, version_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    v = db.get(EvidenceVersion, version_id)
    if v is None or v.case_id != ev.case_id:
        raise HTTPException(404, "derived artifact not found")
    return Response(Vault().get(v.storage_key), media_type=v.media_type, headers={"X-Derived-SHA256": v.sha256})


@router.get("/evidence/{evidence_id}/pages")
def pages(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    src_id = ev.duplicate_of_id or ev.id
    pgs = db.execute(select(DocumentPage).where(DocumentPage.evidence_id == src_id).order_by(DocumentPage.page_number)).scalars().all()
    passages = db.execute(select(DocumentPassage).where(DocumentPassage.evidence_id == src_id).order_by(DocumentPassage.ordinal)).scalars().all()
    by_page: dict = {}
    for p in passages:
        by_page.setdefault(p.page_number, []).append(ser(p, "id", "ordinal", "text", "char_start", "char_end", "locator", "source_kind", "extraction_method"))
    return {"items": [{"page_number": p.page_number, "extraction_method": p.extraction_method, "text": p.text, "tables": p.tables,
                       "passages": by_page.get(p.page_number, [])} for p in pgs],
            "unpaged_passages": by_page.get(None, []), "renderable": ev.detected_type == "pdf"}


@router.get("/evidence/{evidence_id}/pages/{page_number}/image")
def page_image(evidence_id: str, page_number: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Server-side rasterisation of a PDF page. The browser never receives or parses the original PDF."""
    import pymupdf

    ev = _get(db, user, evidence_id)
    _readable(ev)
    src = db.get(Evidence, ev.duplicate_of_id) if ev.duplicate_of_id else ev
    if src.detected_type != "pdf":
        raise HTTPException(400, "page images are available for PDF evidence only")
    with pymupdf.open(stream=Vault().get(src.storage_key), filetype="pdf") as doc:
        if not 1 <= page_number <= doc.page_count:
            raise HTTPException(404, "page out of range")
        png = doc[page_number - 1].get_pixmap(dpi=110).tobytes("png")
    return Response(png, media_type="image/png")


@router.get("/evidence/{evidence_id}/frames")
def frames(evidence_id: str, keyframes_only: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    q = select(VideoFrame).where(VideoFrame.evidence_id == ev.id).order_by(VideoFrame.frame_index)
    if keyframes_only:
        q = q.where(VideoFrame.is_keyframe.is_(True))
    return {"items": [ser(f, "id", "frame_index", "timestamp_s", "is_keyframe", "scene_index", "phash") for f in db.execute(q).scalars()]}


@router.get("/evidence/{evidence_id}/frames/{frame_id}/image")
def frame_image(evidence_id: str, frame_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    f = db.get(VideoFrame, frame_id)
    if f is None or f.evidence_id != ev.id:
        raise HTTPException(404, "frame not found")
    return Response(Vault().get(f.storage_key), media_type="image/jpeg")


@router.get("/evidence/{evidence_id}/transcript")
def transcript(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    segs = db.execute(select(AudioSegment).where(AudioSegment.evidence_id == ev.id).order_by(AudioSegment.t_start)).scalars().all()
    return {"items": [ser(s, "id", "ordinal", "t_start", "t_end", "machine_text", "engine_confidence", "corrected_text", "corrected_by",
                          "corrected_at", "method", "passage_id") for s in segs],
            "note": "machine_text is unverified machine transcription; corrected_text is an investigator's correction. The original audio is authoritative."}


class TranscriptPatch(BaseModel):
    corrected_text: str = Field(max_length=20_000)


@router.patch("/evidence/{evidence_id}/transcript/{segment_id}")
def correct_transcript(evidence_id: str, segment_id: str, body: TranscriptPatch, request: Request,
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    from engines.retrieval.search import EMBED_MODEL, embed_text, to_blob
    from nexus_core.models import Embedding

    ev = _get(db, user, evidence_id, "evidence.annotate")
    seg = db.get(AudioSegment, segment_id)
    if seg is None or seg.evidence_id != ev.id:
        raise HTTPException(404, "segment not found")
    seg.corrected_text, seg.corrected_by, seg.corrected_at = body.corrected_text, user.id, datetime.now(UTC)
    if seg.passage_id:  # the searchable/citable passage follows the investigator's correction; machine text is kept on the segment
        p = db.get(DocumentPassage, seg.passage_id)
        if p is not None:
            p.text = body.corrected_text
            p.extraction_method = "investigator-corrected-transcript"
            p.locator = {**p.locator, "machine_transcribed": False, "corrected_by": user.id}
            emb = db.execute(select(Embedding).where(Embedding.owner_id == p.id, Embedding.model == EMBED_MODEL)).scalars().first()
            if emb:
                emb.vector = to_blob(embed_text(p.text))
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="annotation", evidence_sha256=ev.sha256,
            context={"type": "transcript_correction", "segment_id": seg.id})
    audit(db, actor=user.id, action="evidence.transcript_corrected", org_id=ev.org_id, case_id=ev.case_id, target_type="audio_segment",
          target_id=seg.id, ip=client_ip(request))
    db.commit()
    return ser(seg, "id", "machine_text", "corrected_text", "corrected_by", "corrected_at")


class VerifyIn(BaseModel):
    evidence_id: str


@router.post("/evidence/verify")
def verify(body: VerifyIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Re-hash the stored original on demand and verify its custody chain."""
    ev = _get(db, user, body.evidence_id)
    if ev.status == "quarantined":
        raise HTTPException(409, "quarantined evidence is not verified through this endpoint")
    ok, actual = Vault().verify_original(ev.storage_key, ev.sha256)
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="hash_verification", evidence_sha256=ev.sha256,
            context={"match": ok, "computed": actual, "stage": "on-demand"})
    chain = verify_custody_chain(db, ev.id)
    audit(db, actor=user.id, action="evidence.verify", org_id=ev.org_id, case_id=ev.case_id, target_type="evidence", target_id=ev.id,
          detail={"match": ok}, ip=client_ip(request))
    db.commit()
    return {"evidence_id": ev.id, "evidence_number": ev.evidence_number, "recorded_sha256": ev.sha256, "computed_sha256": actual,
            "match": ok, "custody_chain": chain, "verified_at": datetime.now(UTC).isoformat()}


class EnhanceIn(BaseModel):
    op: str
    params: dict = Field(default_factory=dict)
    save: bool = False


@router.post("/evidence/{evidence_id}/enhance")
def enhance(evidence_id: str, body: EnhanceIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Classical, parameterised enhancement rendered from the original. With save=true the result is
    stored as a separate derived artifact with its parameters; the original is never altered."""
    ev = _get(db, user, evidence_id, "evidence.annotate" if body.save else "evidence.read")
    _readable(ev)
    if ev.kind != "image":
        raise HTTPException(400, "enhancement applies to images")
    if body.op not in va.ENHANCEMENTS:
        raise HTTPException(400, f"op must be one of {va.ENHANCEMENTS}")
    vault = Vault()
    try:
        png = vision_analyst.render_enhancement(vault, ev, body.op, body.params)
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(400, f"invalid enhancement parameters: {e}") from e
    headers = {}
    if body.save:
        v = add_derived(db, vault, ev, kind="enhancement", name=f"{body.op}.png", data=png, media_type="image/png",
                        params={"op": body.op, **body.params}, created_by=user.id)
        custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="examination", evidence_sha256=ev.sha256,
                context={"op": body.op, "params": body.params, "version_id": v.id})
        db.commit()
        headers = {"X-Version-Id": v.id, "X-Derived-SHA256": v.sha256}
    return Response(png, media_type="image/png", headers=headers)


@router.get("/evidence/{evidence_id}/histogram")
def histogram(evidence_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id)
    _readable(ev)
    if ev.kind != "image":
        raise HTTPException(400, "not an image")
    return va.histogram(va.load_rgb(Vault().get(ev.storage_key)))


class CompareIn(BaseModel):
    a: str
    b: str


@router.post("/evidence/compare")
def compare(body: CompareIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a, b = _get(db, user, body.a), _get(db, user, body.b)
    if a.case_id != b.case_id:
        raise HTTPException(400, "evidence items must belong to the same case")
    if a.kind != "image" or b.kind != "image":
        raise HTTPException(400, "comparison applies to two images")
    _readable(a)
    _readable(b)
    return vision_analyst.compare_two(db, Vault(), a, b)


class RegionIn(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    text: str = Field(default="", max_length=2000)


@router.post("/evidence/{evidence_id}/regions", status_code=201)
def annotate(evidence_id: str, body: RegionIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id, "evidence.annotate")
    r = ImageRegion(org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, kind="manual", method=f"investigator:{user.id}", **body.model_dump())
    db.add(r)
    db.flush()
    custody(db, org_id=ev.org_id, case_id=ev.case_id, evidence_id=ev.id, actor=user.id, action="annotation", evidence_sha256=ev.sha256,
            context={"type": "region", "region_id": r.id, "bbox": [body.x, body.y, body.w, body.h]})
    db.commit()
    return ser(r, "id", "kind", "x", "y", "w", "h", "text", "method")


@router.post("/evidence/{evidence_id}/reprocess", status_code=202)
def reprocess(evidence_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = _get(db, user, evidence_id, "analysis.run")
    if ev.status == "quarantined" or ev.duplicate_of_id:
        raise HTTPException(409, "this item cannot be reprocessed")
    job = coordinator.reprocess(db, ev, user.id)
    audit(db, actor=user.id, action="evidence.reprocess", org_id=ev.org_id, case_id=ev.case_id, target_type="evidence", target_id=ev.id, ip=client_ip(request))
    db.commit()
    return {"job_id": job.id, "status": job.status}
