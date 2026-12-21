"""Documents, their versions and original files, and the ingest jobs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from api.deps import identity, services
from api.schemas import DocumentDetail, DocumentOut, JobOut, Uploaded, VersionOut
from services.auth.store import Identity
from services.container import Services
from services.documents.service import DocumentError, NotFound

router = APIRouter()


def _refused(e: DocumentError) -> HTTPException:
    return HTTPException(404 if isinstance(e, NotFound) else 400, str(e))


def _fields(obj, model) -> dict:
    return {k: getattr(obj, k) for k in model.model_fields if hasattr(obj, k)}


@router.post("/documents", response_model=Uploaded, status_code=202)
def upload(file: UploadFile = File(...), document_id: UUID | None = Form(None), who: Identity = Depends(identity),
           svc: Services = Depends(services)) -> Uploaded:
    """A new document, or with ``document_id`` a new version of it. Indexed by the worker: follow the job."""
    data = file.file.read(svc.documents.max_bytes + 1)  # one byte more tells a file that is too large
    try:
        version, job = svc.documents.upload(who, file.filename or "", data, document_id)
    except DocumentError as e:
        raise _refused(e) from e
    return Uploaded(document_id=version.document_id, version_id=version.id, seq=version.seq, job_id=job.id)


@router.get("/documents", response_model=list[DocumentOut])
def documents(who: Identity = Depends(identity), svc: Services = Depends(services)) -> list[DocumentOut]:
    return [DocumentOut(**_fields(d, DocumentOut)) for d in svc.documents.documents(who)]


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def document(document_id: UUID, who: Identity = Depends(identity), svc: Services = Depends(services)) -> DocumentDetail:
    try:
        doc, versions = svc.documents.document(who, document_id)
    except DocumentError as e:
        raise _refused(e) from e
    return DocumentDetail(**_fields(doc, DocumentOut), history=[VersionOut(**_fields(v, VersionOut)) for v in versions])


@router.delete("/documents/{document_id}", status_code=204)
def delete(document_id: UUID, who: Identity = Depends(identity), svc: Services = Depends(services)) -> None:
    try:
        svc.documents.delete(who, document_id)
    except DocumentError as e:
        raise (_refused(e) if isinstance(e, NotFound) else HTTPException(403, str(e))) from e


@router.get("/versions/{version_id}/file")
def original(version_id: UUID, who: Identity = Depends(identity), svc: Services = Depends(services)) -> FileResponse:
    try:
        path, name = svc.documents.original(who, version_id)
    except DocumentError as e:
        raise _refused(e) from e
    return FileResponse(path, filename=name)


@router.get("/jobs", response_model=list[JobOut])
def jobs(who: Identity = Depends(identity), svc: Services = Depends(services)) -> list[JobOut]:
    return [JobOut(**_fields(j, JobOut)) for j in svc.documents.jobs(who)]


@router.get("/jobs/{job_id}", response_model=JobOut)
def job(job_id: UUID, who: Identity = Depends(identity), svc: Services = Depends(services)) -> JobOut:
    try:
        return JobOut(**_fields(svc.documents.job(who, job_id), JobOut))
    except DocumentError as e:
        raise _refused(e) from e
