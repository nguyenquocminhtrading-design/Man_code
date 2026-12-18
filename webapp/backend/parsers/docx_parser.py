"""Offline Word (.docx) parser for Report50001v10.docx (manufacture & best before dates)."""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Any

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from PIL import Image, UnidentifiedImageError

from .models import empty_extracted
from .ocr import OCRUnavailableError, ocr_image

_LABELED_DATE = (
    r"((?:\d{1,2}\s+[A-Za-z]{3,}\s+\d{4}"
    r"|\d{4}[/-]\d{1,2}[/-]\d{1,2}"
    r"|\d{1,2}[/-][A-Za-z0-9]{1,4}[/-]\d{2,4}))"
)


def _parse_labeled_dates(text: str, data: dict[str, Any]) -> None:
    if not data["manufacture_date"]:
        match = re.search(
            rf"(?:Manufacture|Production|Mfg)\s*Date\s*[:\-]?\s*{_LABELED_DATE}",
            text,
            re.I,
        )
        if match:
            data["manufacture_date"] = match.group(1).strip()
    if not data["best_before_date"]:
        match = re.search(
            rf"(?:Best\s*Before|Expiry|BBD)\s*Date\s*[:\-]?\s*{_LABELED_DATE}",
            text,
            re.I,
        )
        if match:
            data["best_before_date"] = match.group(1).strip()


def _parse_date_columns(text_nodes: list[str], data: dict[str, Any]) -> None:
    if data["manufacture_date"] and data["best_before_date"]:
        return
    header_index = next(
        (i for i, value in enumerate(text_nodes) if value.strip().casefold() == "manufacture date"),
        None,
    )
    if header_index is None:
        return

    for index in range(header_index + 1, len(text_nodes) - 5):
        values = text_nodes[index : index + 6]
        if not all(re.fullmatch(r"\d{1,4}", value.strip()) for value in values):
            continue
        parts = [int(value) for value in values]
        if not (
            1900 <= parts[0] <= 2200
            and 1 <= parts[1] <= 12
            and 1 <= parts[2] <= 31
            and 1900 <= parts[3] <= 2200
            and 1 <= parts[4] <= 12
            and 1 <= parts[5] <= 31
        ):
            continue
        try:
            manufacture = date(parts[0], parts[1], parts[2]).isoformat()
            best_before = date(parts[3], parts[4], parts[5]).isoformat()
        except ValueError:
            continue
        data["manufacture_date"] = data["manufacture_date"] or manufacture
        data["best_before_date"] = data["best_before_date"] or best_before
        return


def parse_docx_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    data = empty_extracted()
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        data["parse_warnings"].append(f"Lỗi đọc Word: {exc}")
        return data, "PARSE_ERROR", ""

    lines: list[str] = []
    for p in document.paragraphs:
        if p.text.strip():
            lines.append(p.text.strip())
    for t in document.tables:
        for row in t.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))

    text_nodes = [value.strip() for value in document.element.xpath(".//w:t/text()") if value.strip()]
    full_text = "\n".join(text_nodes or lines)
    _parse_labeled_dates(full_text, data)
    _parse_date_columns(text_nodes, data)

    missing_fields = [
        key
        for key in ("manufacture_date", "best_before_date")
        if not data[key]
    ]
    image_parts = [
        relation.target_part.blob
        for relation in document.part.rels.values()
        if relation.reltype == RT.IMAGE
    ]
    ocr_warnings: list[str] = []
    if missing_fields and image_parts:
        for index, image_blob in enumerate(image_parts, start=1):
            try:
                with Image.open(BytesIO(image_blob)) as image:
                    image_text, dpi, confidence = ocr_image(image)
            except OCRUnavailableError as exc:
                ocr_warnings.append(f"Ảnh nhúng {index}: {exc}")
                continue
            except (OSError, UnidentifiedImageError) as exc:
                ocr_warnings.append(f"Không đọc được ảnh nhúng {index}: {exc}")
                continue
            full_text = "\n".join(part for part in (full_text, image_text) if part.strip())
            ocr_warnings.append(f"OCR ảnh nhúng {index}: {dpi} DPI, độ tin cậy {confidence:.1f}%.")
            if confidence < 40.0 or len("".join(image_text.split())) < 20:
                ocr_warnings.append(f"OCR ảnh nhúng {index} có kết quả thấp; cần đối chiếu bản gốc.")

        _parse_labeled_dates(full_text, data)

    data["parse_warnings"].extend(ocr_warnings)
    if not full_text.strip():
        data["parse_warnings"].append(
            "File Word không có text trích xuất được (có thể chứa ảnh nhúng). Dùng nguồn dự phòng / nhập tay."
        )
        return data, "PARSE_FALLBACK", ""

    missing_fields = [
        label
        for key, label in (
            ("manufacture_date", "ngày sản xuất"),
            ("best_before_date", "hạn sử dụng"),
        )
        if not data[key]
    ]
    if missing_fields:
        data["parse_warnings"].append(
            "Word đọc được nhưng chưa trích xuất được " + " và ".join(missing_fields) + "."
        )
        return data, "PARSE_PARTIAL", full_text[:2000]

    if any("kết quả thấp" in warning for warning in ocr_warnings):
        return data, "PARSE_PARTIAL", full_text[:2000]
    return data, "OK", full_text[:2000]
