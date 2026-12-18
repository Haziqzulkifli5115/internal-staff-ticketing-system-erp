import hashlib
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile,
                     status)
from fastapi.responses import FileResponse
from psycopg import errors
from pydantic import BaseModel, ConfigDict, Field

from app.audit import audit
from app.auth.deps import CurrentUser, client_of, current_user, require_role
from app.config import get_settings
from app.db import user_db
from app.documents import service
from app.documents.extract import FileRejected, _clean, _docx_text, detect_kind
from app import jobs
from app.mailer import queue_email
from app.security.rate_limit import enforce

router = APIRouter(tags=["Documents"])
uploader = require_role("dept_rep", "dept_head")
head_only = require_role("dept_head")

Sensitivity = Literal["general", "department", "confidential", "restricted"]


class DocumentOut(BaseModel):
    id: UUID
    title: str
    description: str | None
    department_code: str
    sensitivity: str
    is_technical: bool
    status: str
    processing_state: str
    processing_error: str | None
    chunk_count: int
    warnings: list[str]
    file_name: str | None
    file_size_bytes: int | None
    uploaded_by_name: str | None
    approved_by_name: str | None
    created_at: str


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=1000)


class AllowUserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=1000)
    department_code: str | None = Field(default=None, pattern=r"^[A-Z]{2,5}$")
    limit: int = Field(default=6, ge=1, le=20)


class HitOut(BaseModel):
    document_id: UUID
    title: str
    department_code: str
    sensitivity: str
    page_number: int | None
    content: str
    score: float


DOC_SQL = """
    SELECT d.id, d.title, d.description, dep.code AS department_code, d.sensitivity::text AS sensitivity,
           d.is_technical, d.status::text AS status, d.processing_state, d.processing_error, d.chunk_count,
           d.warnings, d.file_name, d.file_size_bytes, up.full_name AS uploaded_by_name,
           ap.full_name AS approved_by_name, d.created_at::text AS created_at
    FROM documents d
    JOIN departments dep ON dep.id = d.department_id
    LEFT JOIN users up ON up.id = d.uploaded_by
    LEFT JOIN users ap ON ap.id = d.approved_by"""


def _one(conn, doc_id: UUID) -> dict:
    row = conn.execute(DOC_SQL + " WHERE d.id = %s", (doc_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    return row


async def _read_limited(file: UploadFile, max_bytes: int) -> bytes:
    data = bytearray()
    while chunk := await file.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > max_bytes:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                                f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    return bytes(data)


@router.post("/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED,
             summary="Upload a document for your department (reps and heads)")
async def upload(request: Request, background: BackgroundTasks,
                 file: UploadFile = File(description="PDF, Word (.docx), .txt or .md"),
                 title: str = Form(min_length=3, max_length=200),
                 description: str | None = Form(None, max_length=2000),
                 sensitivity: Sensitivity = Form("department"),
                 is_technical: bool = Form(False),
                 effective_date: date | None = Form(None),
                 user: CurrentUser = Depends(uploader)):
    s = get_settings()
    enforce(f"upload:user:{user.id}", limit=30, window_seconds=3600)
    data = await _read_limited(file, s.max_upload_mb * 1024 * 1024)
    file_name = (file.filename or "upload").replace("\\", "/").split("/")[-1][:255]
    try:
        detect_kind(data, file_name)
    except FileRejected as error:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(error)) from None

    doc_id = uuid4()
    jobs.reserve("document", doc_id)
    s.upload_path.mkdir(parents=True, exist_ok=True)
    service.stored_file(doc_id).write_bytes(data)
    try:
        with user_db(user.id) as conn:
            conn.execute(
                """INSERT INTO documents (id, department_id, title, description, sensitivity, is_technical,
                       status, file_name, file_size_bytes, sha256, storage_path, effective_date, uploaded_by)
                   VALUES (%s, %s, %s, %s, %s, %s, 'pending_approval', %s, %s, %s, %s, %s, %s)""",
                (doc_id, user.department_id, " ".join(title.split()), description, sensitivity, is_technical,
                 file_name, len(data), hashlib.sha256(data).hexdigest(), service.stored_file(doc_id).name,
                 effective_date, user.id))
            audit(conn, "document.uploaded", actor_id=user.id, actor_role=user.role, target_type="document",
                  target_id=doc_id, ip=client_of(request).ip, details={"sensitivity": sensitivity})
            heads = conn.execute("""SELECT email::text AS email, full_name FROM users WHERE role = 'dept_head'
                                    AND department_id = %s AND is_active AND id <> %s""",
                                 (user.department_id, user.id)).fetchall()
            for head in heads:
                queue_email(conn, "ticket_update", head["email"], f"Document waiting for approval: {title[:150]}",
                            f"Hi {head['full_name']},\n\n{user.full_name} uploaded \"{title}\" ({sensitivity}). "
                            "Review and approve it in PartsDesk before the AI can use it.")
            row = _one(conn, doc_id)
    except errors.UniqueViolation:
        service.stored_file(doc_id).unlink(missing_ok=True)
        raise HTTPException(status.HTTP_409_CONFLICT, "This exact file is already in your department's documents.")
    except Exception:
        service.stored_file(doc_id).unlink(missing_ok=True)
        raise
    jobs.document_saved(background, doc_id)
    return row


@router.get("/documents", response_model=list[DocumentOut], summary="Documents you are allowed to see")
def list_documents(status_filter: Literal["draft", "pending_approval", "approved", "rejected", "archived"] | None =
                   Query(None, alias="status"),
                   department: str | None = Query(None, pattern=r"^[A-Z]{2,5}$"),
                   search: str | None = Query(None, max_length=100),
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=100000),
                   user: CurrentUser = Depends(current_user)):
    where, params = [], []
    if status_filter:
        where.append("d.status = %s")
        params.append(status_filter)
    if department:
        where.append("dep.code = %s")
        params.append(department)
    if search:
        where.append("d.title ILIKE %s")
        params.append("%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    sql = DOC_SQL + (" WHERE " + " AND ".join(where) if where else "") + \
        " ORDER BY d.created_at DESC LIMIT %s OFFSET %s"
    with user_db(user.id) as conn:
        return conn.execute(sql, (*params, limit, offset)).fetchall()


@router.get("/documents/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: UUID, user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        return _one(conn, doc_id)


@router.get("/documents/{doc_id}/file", summary="Download the original file")
def download(doc_id: UUID, request: Request, user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        doc = _one(conn, doc_id)
        if doc["sensitivity"] in ("confidential", "restricted"):
            audit(conn, "document.downloaded", actor_id=user.id, actor_role=user.role, target_type="document",
                  target_id=doc_id, ip=client_of(request).ip, details={"sensitivity": doc["sensitivity"]})
    path = service.stored_file(doc_id)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The file is missing on the server.")
    media = {"pdf": "application/pdf"}.get((doc["file_name"] or "").rsplit(".", 1)[-1].lower(),
                                           "application/octet-stream")
    return FileResponse(path, media_type=media, filename=doc["file_name"] or "document",
                        headers={"X-Content-Type-Options": "nosniff"})


def _decide(doc_id: UUID, user: CurrentUser, request: Request, new_status: str, reason: str | None = None) -> dict:
    allowed_from = {"approved": ("pending_approval", "draft", "rejected"),
                    "rejected": ("pending_approval", "draft"),
                    "archived": ("approved", "pending_approval", "draft", "rejected")}[new_status]
    try:
        with user_db(user.id) as conn:
            doc = _one(conn, doc_id)
            if doc["status"] not in allowed_from:
                raise HTTPException(status.HTTP_409_CONFLICT, f"A {doc['status']} document cannot be {new_status}.")
            if new_status == "approved" and doc["processing_state"] != "ready":
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    f"The document is still {doc['processing_state']}; it can be approved once it is ready.")
            changed = conn.execute("""UPDATE documents SET status = %s,
                                approved_by = CASE WHEN %s = 'approved' THEN %s ELSE approved_by END,
                                approved_at = CASE WHEN %s = 'approved' THEN now() ELSE approved_at END,
                                rejected_reason = coalesce(%s, rejected_reason)
                            WHERE id = %s RETURNING id""",
                         (new_status, new_status, user.id, new_status, reason, doc_id)).fetchone()
            if changed is None:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the head of this document's department can do this.")
            audit(conn, f"document.{new_status}", actor_id=user.id, actor_role=user.role, target_type="document",
                  target_id=doc_id, ip=client_of(request).ip, details={"reason": reason} if reason else None)
            return _one(conn, doc_id)
    except errors.InsufficientPrivilege:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the head of this document's department can do this.")


PREVIEW_CHARS = 300_000


class PreviewOut(BaseModel):
    kind: Literal["pdf", "docx", "txt", "md", "other"]
    text: str | None
    truncated: bool


@router.get("/documents/{doc_id}/preview", response_model=PreviewOut, summary="Readable text of a document, for previewing")
def preview(doc_id: UUID, request: Request, user: CurrentUser = Depends(current_user)):
    with user_db(user.id) as conn:
        doc = _one(conn, doc_id)
        if doc["sensitivity"] in ("confidential", "restricted"):
            audit(conn, "document.previewed", actor_id=user.id, actor_role=user.role, target_type="document",
                  target_id=doc_id, ip=client_of(request).ip, details={"sensitivity": doc["sensitivity"]})
    path = service.stored_file(doc_id)
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The file is missing on the server.")
    kind = (doc["file_name"] or "").rsplit(".", 1)[-1].lower()
    if kind == "pdf":
        return {"kind": "pdf", "text": None, "truncated": False}
    if kind not in ("docx", "txt", "md"):
        return {"kind": "other", "text": None, "truncated": False}
    data = path.read_bytes()
    try:
        text = _docx_text(data) if kind == "docx" else data.decode("utf-8", errors="replace")
    except FileRejected as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    text = _clean(text)
    return {"kind": kind, "text": text[:PREVIEW_CHARS], "truncated": len(text) > PREVIEW_CHARS}


@router.post("/documents/{doc_id}/approve", response_model=DocumentOut,
             summary="Approve: from now on the AI may use it (department head)")
def approve(doc_id: UUID, request: Request, user: CurrentUser = Depends(head_only)):
    return _decide(doc_id, user, request, "approved")


@router.post("/documents/{doc_id}/reject", response_model=DocumentOut)
def reject(doc_id: UUID, body: RejectIn, request: Request, user: CurrentUser = Depends(head_only)):
    return _decide(doc_id, user, request, "rejected", body.reason)


@router.post("/documents/{doc_id}/archive", response_model=DocumentOut,
             summary="Take out of use (e.g. replaced by a newer version)")
def archive(doc_id: UUID, request: Request, user: CurrentUser = Depends(head_only)):
    return _decide(doc_id, user, request, "archived")


@router.post("/documents/{doc_id}/reprocess", response_model=DocumentOut, summary="Read a failed document again")
def reprocess(doc_id: UUID, background: BackgroundTasks, user: CurrentUser = Depends(uploader)):
    with user_db(user.id) as conn:
        doc = _one(conn, doc_id)
    if doc["department_code"] != user.department_code:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only your own department's documents.")
    if doc["processing_state"] != "failed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only documents that failed can be processed again.")
    jobs.retry_document(doc_id)
    jobs.document_saved(background, doc_id)
    with user_db(user.id) as conn:
        return _one(conn, doc_id)


@router.post("/documents/{doc_id}/allowed-users", status_code=status.HTTP_204_NO_CONTENT,
             summary="Let a named person open a restricted document (department head)")
def allow_user(doc_id: UUID, body: AllowUserIn, request: Request, user: CurrentUser = Depends(head_only)):
    with user_db(user.id) as conn:
        doc = _one(conn, doc_id)
        if doc["sensitivity"] != "restricted":
            raise HTTPException(status.HTTP_409_CONFLICT, "Only restricted documents have a named list.")
        person = conn.execute("SELECT id FROM users WHERE email = %s AND is_active",
                              (body.email.strip().lower(),)).fetchone()
        if person is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No active user with that e-mail.")
        try:
            with conn.transaction():
                conn.execute("""INSERT INTO document_allowed_users (document_id, user_id, granted_by)
                                VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""", (doc_id, person["id"], user.id))
        except errors.InsufficientPrivilege:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the head of this document's department.") from None
        audit(conn, "document.access_granted", actor_id=user.id, actor_role=user.role, target_type="document",
              target_id=doc_id, ip=client_of(request).ip, details={"user": body.email})


@router.post("/search", response_model=list[HitOut],
             summary="Search approved documents you may read (what the AI will see for you)")
def search(body: SearchIn, user: CurrentUser = Depends(current_user)):
    enforce(f"search:user:{user.id}", limit=60, window_seconds=60)
    hits = service.search(user.id, body.query, body.limit, body.department_code)
    return [HitOut(**{k: getattr(h, k) for k in HitOut.model_fields}) for h in hits]

