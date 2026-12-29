"""FastAPI application for DOF Export Document Audit (Phases 0-8)."""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import sqlite3
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles
from PIL import Image
from xlrd.biffh import XLRDError

from audit_engine import (
    ACTIVE_PHASE_NUMS,
    PHASE_DEFINITIONS,
    next_active_phase,
    previous_active_phase,
    run_phase,
    utc_now_iso,
)
from database import DATA_DIR, dict_from_row, get_connection, init_db
from parsers import DOC_TYPES, guess_doc_type, parse_document
from parsers.excel_parser import read_excel_preview
from parsers.ocr import OCRUnavailableError, ocr_image_boxes
from partner_profiles import (
    PARTNER_PROFILES,
    get_partner_active_phase_nums,
    get_partner_doc_types,
    get_partner_phase_definitions,
    get_partner_profile,
    get_partner_profile_version,
)
from report_service import build_final_report, export_report_excel

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = DATA_DIR / "uploads"
SAMPLE_DOCS_DIR = (
    Path(
        os.environ.get(
            "DOF_SAMPLE_DOCS_DIR",
            str(BASE_DIR.parent.parent / "Docs IPO26102600008"),
        )
    )
    .expanduser()
    .resolve()
)
FRONTEND_DIR = (
    Path(os.environ.get("DOF_FRONTEND_DIR", str(BASE_DIR.parent / "frontend" / "dist")))
    .expanduser()
    .resolve()
)

app = FastAPI(title="DOF Export Document Audit API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        f"http://127.0.0.1:{os.environ.get('DOF_API_PORT', '8000')}",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    init_db()


class CreateSessionReq(BaseModel):
    title: str = "Phiên Audit Xuất Khẩu"
    source_of_truth: dict[str, Any] = {
        "partner_id": "sam",
        "po": "po_customer",
        "contract": "contract_word",
    }


class ClassifyFilesReq(BaseModel):
    filenames: list[str]


class UpdateCheckReq(BaseModel):
    status: str | None = None
    giá_trị_A: str | None = None
    giá_trị_B: str | None = None
    hành_động: str | None = None


class RunPhaseReq(BaseModel):
    fuzzy_threshold: float | None = None


def _get_session_or_404(session_id: str) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM audit_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên audit.")
    return dict_from_row(row)  # type: ignore[return-value]


_PARSE_QUALITY_RANK = {
    "OK": 3,
    "PARSE_PARTIAL": 2,
    "PARSE_FALLBACK": 1,
    "PARSE_ERROR": 0,
}


def _parse_quality_rank(status: Any) -> int:
    return _PARSE_QUALITY_RANK.get(str(status or "").upper(), 0)


def _document_quality(doc: dict[str, Any]) -> tuple[int, int]:
    status_rank = _parse_quality_rank(doc.get("parse_status"))
    warnings = (doc.get("extracted") or {}).get("parse_warnings") or []
    is_ocr = any("OCR" in str(warning) for warning in warnings)
    # Prefer native-text extraction over OCR when both parse successfully.
    return (status_rank, 0 if is_ocr else 1)


def _merge_documents_by_type(documents: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    docs_by_type: dict[str, dict[str, Any]] = {}
    for doc in documents:
        doc_type = doc["doc_type"]
        current = docs_by_type.get(doc_type)
        if current is None:
            docs_by_type[doc_type] = {
                **doc,
                "filenames": [doc["filename"]],
                "documents": [doc],
            }
            continue

        current_rank = max(
            (
                _document_quality(item)
                for item in current.get("documents", [])
            ),
            default=(0, 0),
        )
        new_rank = _document_quality(doc)
        extracted = current.get("extracted", {}).copy()
        for key, value in doc.get("extracted", {}).items():
            if value not in (None, "", [], {}):
                if key in (
                    "lot_numbers",
                    "po_numbers",
                    "container_seal_pairs",
                    "container_rows",
                    "lot_rows",
                ):
                    existing_items = extracted.get(key, [])
                    merged_items: list[Any] = []
                    for item in [*existing_items, *value]:
                        if item not in merged_items:
                            merged_items.append(item)
                    extracted[key] = merged_items
                elif (
                    key in ("container_no", "seal_no")
                    and extracted.get(key)
                    and value not in str(extracted["container_no" if key == "container_no" else "seal_no"])
                ):
                    parts = [
                        part.strip()
                        for part in str(extracted[key]).split(";")
                        if part.strip()
                    ]
                    for part in [
                        part.strip() for part in str(value).split(";") if part.strip()
                    ]:
                        if part not in parts:
                            parts.append(part)
                    extracted[key] = "; ".join(parts)
                elif (
                    key == "po_no"
                    and extracted.get("po_no")
                    and value not in str(extracted["po_no"])
                ):
                    extracted[key] = f"{extracted['po_no']}; {value}"
                elif extracted.get(key) in (None, "", [], {}) or new_rank > current_rank:
                    extracted[key] = value
        filenames = [*current["filenames"], doc["filename"]]
        current.update(
            extracted=extracted,
            filename="; ".join(filenames),
            filenames=filenames,
            documents=[*current["documents"], doc],
            parse_status=(
                "OK"
                if all(
                    item.get("parse_status") == "OK"
                    for item in [*current["documents"], doc]
                )
                else "PARSE_PARTIAL"
            ),
            fallback_used=int(
                any(item.get("fallback_used") for item in [*current["documents"], doc])
            ),
        )
    return docs_by_type


def _get_session_detail(session_id: str) -> dict[str, Any]:
    session = _get_session_or_404(session_id)
    with get_connection() as conn:
        docs = []
        for row in conn.execute(
            "SELECT * FROM audit_documents WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall():
            document = dict_from_row(row)
            if document is not None:
                document.pop("file_path", None)
                document.pop("extracted_json", None)
                docs.append(document)
        phases = [
            dict_from_row(r)
            for r in conn.execute(
                "SELECT * FROM phase_results WHERE session_id = ? ORDER BY phase_num",
                (session_id,),
            ).fetchall()
        ]
    sot = dict(session.get("source_of_truth") or {})
    partner_id = str(sot.get("partner_id") or "sam")
    expected_phase_nums = get_partner_active_phase_nums(partner_id)
    expected_profile_version = get_partner_profile_version(partner_id)
    stored_profile_version = sot.get("profile_version")
    if (
        [phase.get("phase_num") for phase in phases] != expected_phase_nums
        or stored_profile_version != expected_profile_version
    ):
        sot["profile_version"] = expected_profile_version
        with get_connection() as conn:
            conn.execute(
                "DELETE FROM phase_results WHERE session_id = ?", (session_id,)
            )
            conn.execute(
                """
                UPDATE audit_sessions
                SET source_of_truth_json = ?, current_phase = 1, status = 'IN_PROGRESS', updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(sot, ensure_ascii=False), utc_now_iso(), session_id),
            )
        _init_phases_for_session(session_id, partner_id)
        session["source_of_truth"] = sot
        session["current_phase"] = 1
        session["status"] = "IN_PROGRESS"
        with get_connection() as conn:
            phases = [
                dict_from_row(r)
                for r in conn.execute(
                    "SELECT * FROM phase_results WHERE session_id = ? ORDER BY phase_num",
                    (session_id,),
                ).fetchall()
            ]
    return {
        "session": session,
        "partner_id": partner_id,
        "documents": docs,
        "phases": phases,
        "phase_definitions": get_partner_phase_definitions(partner_id),
        "doc_types": get_partner_doc_types(partner_id),
        "default_thresholds": get_partner_profile(partner_id).get(
            "default_thresholds", {}
        ),
    }


def _get_document_path(
    session_id: str, document_id: int
) -> tuple[dict[str, Any], Path]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM audit_documents WHERE session_id = ? AND id = ?",
            (session_id, document_id),
        ).fetchone()
    if not row:
        raise HTTPException(
            status_code=404, detail="Không tìm thấy file trong phiên audit."
        )

    document = dict_from_row(row)
    if document is None:
        raise HTTPException(
            status_code=404, detail="Không tìm thấy file trong phiên audit."
        )

    session_dir = (UPLOAD_DIR / session_id).resolve()
    file_path = Path(str(document["file_path"])).resolve()
    if file_path.parent != session_dir or not file_path.is_file():
        raise HTTPException(
            status_code=404, detail="File nguồn không còn tồn tại trong phiên audit."
        )
    return document, file_path


def _init_phases_for_session(session_id: str, partner_id: str = "sam") -> None:
    now = utc_now_iso()
    with get_connection() as conn:
        for p in get_partner_phase_definitions(partner_id):
            conn.execute(
                """
                INSERT OR IGNORE INTO phase_results
                (session_id, phase_num, phase_name, status, confirmed, summary_text, checks_json, updated_at)
                VALUES (?, ?, ?, 'PENDING', 0, '', '[]', ?)
                """,
                (session_id, p["num"], p["name"], now),
            )


def _save_parsed_doc(
    session_id: str, doc_type: str, filename: str, dest_path: Path
) -> dict[str, Any]:
    extracted, parse_status, raw_preview = parse_document(doc_type, dest_path)
    fallback_used = 1 if parse_status != "OK" else 0
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM audit_documents WHERE session_id = ? AND doc_type = ? AND filename = ?",
            (session_id, doc_type, filename),
        )
        conn.execute(
            """
            INSERT INTO audit_documents
            (session_id, doc_type, filename, file_path, parse_status, fallback_used, extracted_json, raw_preview)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                doc_type,
                filename,
                str(dest_path),
                parse_status,
                fallback_used,
                json.dumps(extracted, ensure_ascii=False),
                raw_preview,
            ),
        )
        if extracted.get("po_no") or extracted.get("contract_no"):
            conn.execute(
                """
                UPDATE audit_sessions
                SET po_number = COALESCE(NULLIF(?, ''), po_number),
                    contract_no = COALESCE(NULLIF(?, ''), contract_no),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    extracted.get("po_no", ""),
                    extracted.get("contract_no", ""),
                    utc_now_iso(),
                    session_id,
                ),
            )
    return {
        "doc_type": doc_type,
        "filename": filename,
        "parse_status": parse_status,
        "extracted": extracted,
    }


def _recompute_session_document_ids(conn: sqlite3.Connection, session_id: str) -> None:
    po_number = ""
    contract_no = ""
    rows = conn.execute(
        """
        SELECT extracted_json
        FROM audit_documents
        WHERE session_id = ?
        ORDER BY id
        """,
        (session_id,),
    ).fetchall()
    for row in rows:
        extracted = json.loads(row["extracted_json"])
        po_number = po_number or str(extracted.get("po_no") or "")
        contract_no = contract_no or str(extracted.get("contract_no") or "")
        if po_number and contract_no:
            break
    conn.execute(
        """
        UPDATE audit_sessions
        SET po_number = ?, contract_no = ?, updated_at = ?
        WHERE id = ?
        """,
        (po_number, contract_no, utc_now_iso(), session_id),
    )


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "DOF Export Document Audit"}


@app.get("/api/partners")
def list_partners() -> list[dict[str, Any]]:
    return list(PARTNER_PROFILES.values())


@app.post("/api/classify-files")
def classify_files(
    req: ClassifyFilesReq, partner_id: str = "sam"
) -> list[dict[str, Any]]:
    labels = {item["key"]: item["label"] for item in get_partner_doc_types(partner_id)}
    results = []
    for filename in req.filenames:
        safe_name = Path(filename.replace("\\", "/")).name
        doc_type = guess_doc_type(safe_name, partner_id)
        results.append(
            {
                "filename": filename,
                "doc_type": doc_type,
                "label": labels.get(doc_type) if doc_type else None,
            }
        )
    return results


@app.get("/api/doc-types")
def list_doc_types() -> dict[str, Any]:
    return {"doc_types": DOC_TYPES, "phase_definitions": PHASE_DEFINITIONS}


@app.get("/api/sessions")
def list_sessions() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_sessions ORDER BY updated_at DESC"
        ).fetchall()
    return [dict_from_row(r) for r in rows if r is not None]


@app.post("/api/sessions")
def create_session(req: CreateSessionReq) -> dict[str, Any]:
    sid = str(uuid.uuid4())[:8]
    now = utc_now_iso()
    partner_id = str(req.source_of_truth.get("partner_id") or "sam")
    sot = dict(req.source_of_truth)
    sot["profile_version"] = get_partner_profile_version(partner_id)
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_sessions (id, title, source_of_truth_json, current_phase, status, created_at, updated_at)
            VALUES (?, ?, ?, 0, 'IN_PROGRESS', ?, ?)
            """,
            (
                sid,
                req.title,
                json.dumps(sot, ensure_ascii=False),
                now,
                now,
            ),
        )
    _init_phases_for_session(sid, partner_id)
    return _get_session_detail(sid)


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    return _get_session_detail(session_id)


@app.post("/api/sessions/{session_id}/upload")
async def upload_document(
    session_id: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    _get_session_or_404(session_id)
    if doc_type not in {item["key"] for item in DOC_TYPES}:
        raise HTTPException(
            status_code=422, detail=f"Loại chứng từ không hợp lệ: {doc_type}"
        )
    if Path(file.filename or "").suffix.lower() not in {
        ".pdf",
        ".docx",
        ".xls",
        ".xlsx",
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
    }:
        raise HTTPException(
            status_code=415,
            detail="Định dạng chưa hỗ trợ. Chọn PDF, DOCX, XLS/XLSX hoặc ảnh PNG/JPG/TIFF.",
        )
    session_dir = UPLOAD_DIR / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "document").name
    dest = session_dir / safe_name
    content = await file.read()
    dest.write_bytes(content)
    _save_parsed_doc(session_id, doc_type, safe_name, dest)
    return _get_session_detail(session_id)


@app.post("/api/sessions/{session_id}/upload-batch")
async def upload_batch(
    session_id: str,
    files: list[UploadFile] = File(...),
    doc_types: list[str] = Form(...),
) -> dict[str, Any]:
    _get_session_or_404(session_id)
    if not files:
        raise HTTPException(status_code=400, detail="Chọn ít nhất một file để tải lên.")
    if len(files) != len(doc_types):
        raise HTTPException(
            status_code=400,
            detail="Số loại chứng từ phải khớp với số file trong batch.",
        )

    allowed_types = {item["key"] for item in DOC_TYPES}
    allowed_extensions = {
        ".pdf",
        ".docx",
        ".xls",
        ".xlsx",
        ".png",
        ".jpg",
        ".jpeg",
        ".tif",
        ".tiff",
    }
    safe_names = [Path(file.filename or "document").name for file in files]
    if len({name.casefold() for name in safe_names}) != len(safe_names):
        raise HTTPException(
            status_code=400,
            detail="Batch có tên file trùng nhau; hãy đổi tên trước khi tải.",
        )
    for file, doc_type, safe_name in zip(files, doc_types, safe_names):
        if doc_type not in allowed_types:
            raise HTTPException(
                status_code=422, detail=f"Loại chứng từ không hợp lệ: {doc_type}"
            )
        if Path(safe_name).suffix.lower() not in allowed_extensions:
            raise HTTPException(
                status_code=415,
                detail=f"Định dạng chưa hỗ trợ: {safe_name}. Chọn PDF, DOCX, XLS/XLSX hoặc ảnh PNG/JPG/TIFF.",
            )

    session_dir = UPLOAD_DIR / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    for file, doc_type, safe_name in zip(files, doc_types, safe_names):
        dest = session_dir / safe_name
        with dest.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                target.write(chunk)
        _save_parsed_doc(session_id, doc_type, safe_name, dest)

    return _get_session_detail(session_id)


@app.delete("/api/sessions/{session_id}/documents/{document_id}")
def delete_document(session_id: str, document_id: int) -> dict[str, Any]:
    _get_session_or_404(session_id)
    _, file_path = _get_document_path(session_id, document_id)
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM audit_documents WHERE session_id = ? AND id = ?",
            (session_id, document_id),
        )
        remaining = conn.execute(
            "SELECT COUNT(*) FROM audit_documents WHERE session_id = ? AND file_path = ?",
            (session_id, str(file_path)),
        ).fetchone()[0]
        if remaining == 0 and file_path.exists():
            file_path.unlink(missing_ok=True)
        _recompute_session_document_ids(conn, session_id)
    return _get_session_detail(session_id)


@app.delete("/api/sessions/{session_id}/documents")
def delete_all_documents(session_id: str) -> dict[str, Any]:
    _get_session_or_404(session_id)
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT file_path FROM audit_documents WHERE session_id = ?",
            (session_id,),
        ).fetchall()
        conn.execute("DELETE FROM audit_documents WHERE session_id = ?", (session_id,))
        for row in rows:
            fp = Path(row["file_path"])
            if fp.exists():
                fp.unlink(missing_ok=True)
        conn.execute(
            "UPDATE audit_sessions SET po_number = '', contract_no = '', updated_at = ? WHERE id = ?",
            (utc_now_iso(), session_id),
        )
    return _get_session_detail(session_id)


@app.get("/api/sessions/{session_id}/documents/{document_id}/preview")
def preview_document(session_id: str, document_id: int, page: int = 1) -> Response:
    document, file_path = _get_document_path(session_id, document_id)
    suffix = file_path.suffix.lower()
    if suffix in {".pdf", ".png", ".jpg", ".jpeg"}:
        media_type = (
            mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        )
        return FileResponse(
            file_path,
            media_type=media_type,
            headers={
                "Content-Disposition": f'inline; filename="{quote(document["filename"])}"',
                "X-Page-Count": "1",
            },
        )

    if suffix in {".tif", ".tiff"}:
        try:
            with Image.open(file_path) as image:
                page_count = int(getattr(image, "n_frames", 1) or 1)
                if page < 1 or page > page_count:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Trang preview {page} không tồn tại (file có {page_count} trang).",
                    )
                if page_count > 1:
                    image.seek(page - 1)
                frame = image.convert("RGB")
                buffer = BytesIO()
                frame.save(buffer, format="PNG")
        except HTTPException:
            raise
        except OSError as exc:
            raise HTTPException(
                status_code=422, detail=f"Không tạo được preview TIFF: {exc}"
            ) from exc
        return Response(
            content=buffer.getvalue(),
            media_type="image/png",
            headers={"X-Page-Count": str(page_count)},
        )

    raise HTTPException(
        status_code=415,
        detail="Định dạng này được dựng trực tiếp trong ứng dụng; dùng API xem bảng tính hoặc tải file gốc.",
    )


_OCR_BOX_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}


def _ocr_page_boxes(file_path: Path, page: int) -> dict[str, Any]:
    cache_key = (str(file_path), int(file_path.stat().st_mtime_ns), page)
    cached = _OCR_BOX_CACHE.get(cache_key)
    if cached is not None:
        return cached
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        with pymupdf.open(str(file_path)) as doc:
            page_count = len(doc)
            if page < 1 or page > page_count:
                raise HTTPException(
                    status_code=404,
                    detail=f"Trang OCR {page} không tồn tại (file có {page_count} trang).",
                )
            pdf_page = doc[page - 1]
            pixmap = pdf_page.get_pixmap(
                matrix=pymupdf.Matrix(350 / 72, 350 / 72), alpha=False
            )
            image = Image.frombytes(
                "RGB", (pixmap.width, pixmap.height), pixmap.samples
            )
            result = ocr_image_boxes(image, dpi=350, psm=4, source_dpi=350)
            result["page"] = page
            result["page_count"] = page_count
    elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        with Image.open(file_path) as source_image:
            page_count = int(getattr(source_image, "n_frames", 1) or 1)
            if page < 1 or page > page_count:
                raise HTTPException(
                    status_code=404,
                    detail=f"Trang OCR {page} không tồn tại (file có {page_count} trang).",
                )
            if page_count > 1:
                source_image.seek(page - 1)
            frame = source_image.convert("RGB")
            try:
                source_dpi = float(source_image.info.get("dpi", (300, 300))[0] or 300)
            except (TypeError, ValueError, IndexError):
                source_dpi = 300.0
            result = ocr_image_boxes(frame, dpi=350, psm=4, source_dpi=source_dpi)
            result["page"] = page
            result["page_count"] = page_count
    else:
        raise HTTPException(
            status_code=415,
            detail="Chỉ hỗ trợ OCR boxes cho PDF hoặc file ảnh.",
        )
    if len(_OCR_BOX_CACHE) >= 32:
        _OCR_BOX_CACHE.clear()
    _OCR_BOX_CACHE[cache_key] = result
    return result


@app.get("/api/sessions/{session_id}/documents/{document_id}/ocr-boxes")
def document_ocr_boxes(
    session_id: str, document_id: int, page: int = 1
) -> dict[str, Any]:
    _document, file_path = _get_document_path(session_id, document_id)
    try:
        return _ocr_page_boxes(file_path, page)
    except HTTPException:
        raise
    except OCRUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail=f"Không OCR được trang {page}: {exc}"
        ) from exc


@app.get("/api/sessions/{session_id}/documents/{document_id}/sheets")
def preview_spreadsheet(session_id: str, document_id: int) -> dict[str, Any]:
    document, file_path = _get_document_path(session_id, document_id)
    if file_path.suffix.lower() not in {".xls", ".xlsx"}:
        raise HTTPException(status_code=415, detail="File không phải Excel XLS/XLSX.")
    try:
        return read_excel_preview(file_path)
    except (OSError, ValueError, InvalidFileException, XLRDError) as exc:
        raise HTTPException(
            status_code=422, detail=f"Không đọc được bảng tính để preview: {exc}"
        ) from exc


@app.get("/api/sessions/{session_id}/documents/{document_id}/file")
def download_document(session_id: str, document_id: int) -> FileResponse:
    document, file_path = _get_document_path(session_id, document_id)
    media_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    return FileResponse(file_path, media_type=media_type, filename=document["filename"])


@app.post("/api/sessions/load-sample")
def load_sample_session(partner_id: str = "sam") -> dict[str, Any]:
    """Load sample files for the selected partner (sam, dollarama, dan_d_food, loblaw)."""
    profile = get_partner_profile(partner_id)
    resolved_partner = str(profile["id"])
    sample_dir = (SAMPLE_DOCS_DIR.parent / profile["sample_folder"]).resolve()
    if (
        resolved_partner == "sam"
        and not sample_dir.exists()
        and SAMPLE_DOCS_DIR.exists()
    ):
        sample_dir = SAMPLE_DOCS_DIR
    if not sample_dir.exists():
        raise HTTPException(
            status_code=404,
            detail=(
                "Bộ chứng từ mẫu không được đóng gói cùng ứng dụng vì chứa tài liệu nghiệp vụ. "
                "Hãy tải bộ chứng từ của bạn lên để bắt đầu audit."
            ),
        )

    sample_files = [fpath for fpath in sorted(sample_dir.iterdir()) if fpath.is_file()]
    unclassified = [
        fpath.name
        for fpath in sample_files
        if guess_doc_type(fpath.name, resolved_partner) is None
    ]
    if unclassified:
        raise HTTPException(
            status_code=422,
            detail=f"Không phân loại được file mẫu theo tên: {', '.join(unclassified)}",
        )

    sid = str(uuid.uuid4())[:8]
    now = utc_now_iso()
    title = (
        profile["sample_title"]
        if resolved_partner != "sam"
        else "Audit Bộ Mẫu IPO26102600008 (Sam's Club)"
    )
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_sessions (id, title, po_number, contract_no, source_of_truth_json, current_phase, status, created_at, updated_at)
            VALUES (?, ?, '', '', ?, 1, 'IN_PROGRESS', ?, ?)
            """,
            (
                sid,
                title,
                json.dumps(
                    {
                        "partner_id": resolved_partner,
                        "po": "po_customer",
                        "contract": "contract_word",
                        "profile_version": get_partner_profile_version(
                            resolved_partner
                        ),
                    },
                    ensure_ascii=False,
                ),
                now,
                now,
            ),
        )
    _init_phases_for_session(sid, resolved_partner)

    session_dir = UPLOAD_DIR / sid
    session_dir.mkdir(parents=True, exist_ok=True)
    for fpath in sample_files:
        dest = session_dir / fpath.name
        shutil.copy2(fpath, dest)
        dtype = guess_doc_type(fpath.name, resolved_partner)
        if dtype is None:
            raise HTTPException(
                status_code=422, detail=f"Không phân loại được file mẫu: {fpath.name}"
            )
        _save_parsed_doc(sid, dtype, fpath.name, dest)

    return _get_session_detail(sid)


@app.post("/api/sessions/{session_id}/phases/{phase_num}/run")
def run_single_phase(
    session_id: str,
    phase_num: int,
    req: RunPhaseReq | None = None,
) -> dict[str, Any]:
    detail = _get_session_detail(session_id)
    session = detail["session"]
    partner_id = str((session.get("source_of_truth") or {}).get("partner_id") or "sam")
    active_nums = get_partner_active_phase_nums(partner_id)
    if phase_num not in active_nums:
        raise HTTPException(
            status_code=400, detail="Phase không còn trong quy trình hiện tại."
        )

    # Enforce sequential execution: previous phase must be confirmed
    prev_phase_num = previous_active_phase(phase_num, partner_id)
    if prev_phase_num is not None:
        prev = next(
            (p for p in detail["phases"] if p["phase_num"] == prev_phase_num), None
        )
        if not prev or not prev["confirmed"]:
            raise HTTPException(
                status_code=400,
                detail=f"Vui lòng xác nhận Phase {prev_phase_num} trước khi chạy Phase {phase_num}.",
            )

    docs_by_type = _merge_documents_by_type(detail["documents"])
    prior_checks = [
        c
        for p in detail["phases"]
        if p["phase_num"] in active_nums and p["phase_num"] < phase_num
        for c in p.get("checks", [])
    ]
    sot = dict(session.get("source_of_truth") or {})
    requested_threshold = req.fuzzy_threshold if req else None
    if requested_threshold is not None:
        clamped = max(0.0, min(100.0, float(requested_threshold)))
        thresholds = dict(sot.get("phase_fuzzy_thresholds") or {})
        thresholds[str(phase_num)] = clamped
        sot["phase_fuzzy_thresholds"] = thresholds
        with get_connection() as conn:
            conn.execute(
                "UPDATE audit_sessions SET source_of_truth_json = ? WHERE id = ?",
                (json.dumps(sot, ensure_ascii=False), session_id),
            )

    checks, summary = run_phase(
        phase_num,
        docs_by_type,
        sot,
        prior_checks=prior_checks,
        fuzzy_threshold=requested_threshold,
    )
    phase_status = "PASS" if all(c["status"] == "PASS" for c in checks) else "REVIEW"
    now = utc_now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE phase_results
            SET status = ?, summary_text = ?, checks_json = ?, updated_at = ?
            WHERE session_id = ? AND phase_num = ?
            """,
            (
                phase_status,
                summary,
                json.dumps(checks, ensure_ascii=False),
                now,
                session_id,
                phase_num,
            ),
        )
        conn.execute(
            "UPDATE audit_sessions SET current_phase = ?, updated_at = ? WHERE id = ?",
            (phase_num, now, session_id),
        )
    return _get_session_detail(session_id)


@app.patch("/api/sessions/{session_id}/phases/{phase_num}/checks/{check_id}")
def update_check(
    session_id: str, phase_num: int, check_id: str, req: UpdateCheckReq
) -> dict[str, Any]:
    detail = _get_session_detail(session_id)
    phase = next((p for p in detail["phases"] if p["phase_num"] == phase_num), None)
    if not phase:
        raise HTTPException(status_code=404, detail="Không tìm thấy phase.")

    checks = phase.get("checks", [])
    updated = False
    for c in checks:
        if c["id"] == check_id:
            if req.status is not None:
                c["status"] = req.status
            if req.giá_trị_A is not None:
                c["giá_trị_A"] = req.giá_trị_A
            if req.giá_trị_B is not None:
                c["giá_trị_B"] = req.giá_trị_B
            if req.hành_động is not None:
                c["hành_động"] = req.hành_động
            updated = True
            break
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy check ID.")

    with get_connection() as conn:
        conn.execute(
            "UPDATE phase_results SET checks_json = ?, updated_at = ? WHERE session_id = ? AND phase_num = ?",
            (
                json.dumps(checks, ensure_ascii=False),
                utc_now_iso(),
                session_id,
                phase_num,
            ),
        )
    return _get_session_detail(session_id)


@app.post("/api/sessions/{session_id}/phases/{phase_num}/confirm")
def confirm_phase(session_id: str, phase_num: int) -> dict[str, Any]:
    session = _get_session_or_404(session_id)
    partner_id = str((session.get("source_of_truth") or {}).get("partner_id") or "sam")
    if phase_num not in get_partner_active_phase_nums(partner_id):
        raise HTTPException(
            status_code=400, detail="Phase không còn trong quy trình hiện tại."
        )
    now = utc_now_iso()
    next_phase = next_active_phase(phase_num, partner_id)
    session_status = "COMPLETED" if next_phase is None else "IN_PROGRESS"
    with get_connection() as conn:
        conn.execute(
            "UPDATE phase_results SET confirmed = 1, updated_at = ? WHERE session_id = ? AND phase_num = ?",
            (now, session_id, phase_num),
        )
        conn.execute(
            "UPDATE audit_sessions SET current_phase = ?, status = ?, updated_at = ? WHERE id = ?",
            (next_phase or phase_num, session_status, now, session_id),
        )
    return _get_session_detail(session_id)


@app.get("/api/sessions/{session_id}/report")
def get_report(session_id: str) -> dict[str, Any]:
    detail = _get_session_detail(session_id)
    return build_final_report(detail["session"], detail["phases"])


@app.get("/api/sessions/{session_id}/export-excel")
def export_excel(session_id: str) -> Response:
    detail = _get_session_detail(session_id)
    report = build_final_report(detail["session"], detail["phases"])
    xlsx_bytes = export_report_excel(report)
    filename = f"Audit_Report_{detail['session'].get('po_number') or session_id}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if FRONTEND_DIR.is_dir() and (FRONTEND_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
