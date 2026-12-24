"""Document parser dispatcher and filename classifier."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .docx_parser import parse_docx_document
from .excel_parser import parse_excel_document
from .models import DOC_TYPES, empty_extracted
from .pdf_parser import parse_image_document, parse_pdf_document


def guess_doc_type(filename: str, partner_id: str = "sam") -> str | None:
    """Suggest a document category from filename markers; return None if ambiguous."""
    raw_name = Path(filename.replace("\\", "/")).name
    name = raw_name.casefold()
    suffix = Path(name).suffix.lower()
    normalized = re.sub(r"[\s_-]+", " ", name)

    if partner_id != "sam":
        if re.search(r"\bcoa\b", normalized):
            return "coa"
        if re.search(r"\b(?:lot code|lot list|shelf life|bbd\w*)\b", normalized):
            return "co_lot_list"
        if re.match(r"^ex\d+.*\bso\b", normalized) and suffix in {".xls", ".xlsx"}:
            return "co_lot_list"
        if re.search(
            r"\b(?:certificate of origin|c\s*/?\s*o|rcep)\b", normalized
        ) or re.match(r"^co\b", normalized):
            return "co"
        if re.search(
            r"\b(?:bill of lading|b\s*/?\s*l|bol|hbl|telex|fcr|oney)\b", normalized
        ) or name.startswith(("oney", "fcr", "telex")):
            return "bol"
        if re.search(r"\b(?:pkl|packing list|pack list)\b", normalized):
            return "packing_list" if suffix == ".pdf" else "excel_inv_pl"
        if re.search(r"\bp\s*inv\b", normalized) and suffix in {".xls", ".xlsx"}:
            return "excel_inv_pl"
        if re.search(r"\b(?:contract|agreement)\b", normalized):
            return "contract_word"
        if (
            re.search(r"\b(?:purchase order|customer po|po)\b", normalized)
            or re.match(r"^po(?:\d+|[-_\s])", name)
            or re.match(r"^so\b", normalized)
            or re.match(r"^4510\d{6}", name)
        ):
            return "po_customer"
        if re.search(r"\b(?:commercial invoice|invoice\w*|inv)\b", normalized):
            return "commercial_invoice"

    if re.search(r"\bphyto\w*", normalized):
        return "phyto"
    if re.search(
        r"\b(?:certificate of origin|c\s*/?\s*o|rcep)\b", normalized
    ) or re.match(r"^co\d+", normalized):
        return "co"
    if re.search(
        r"\b(?:bill of lading|b\s*/?\s*l|bol|sgn\d*|hbl|telex|fcr|oney)\b", normalized
    ):
        return "bol"
    if re.search(r"\b(?:nsx|manufacture date report)\b", normalized):
        return "doc_report"
    if re.search(r"\bcoa\b", normalized):
        return "coa"
    if re.search(r"\breport\w*", normalized):
        if suffix in {".docx", ".doc", ".pdf"}:
            return "contract_word"
        return "doc_report"
    if re.search(r"\b(?:shelf life|bbd\w*|lot list|lot code|lot)\b", normalized):
        return "co_lot_list"
    if re.search(r"\b(?:contract|agreement)\w*", normalized):
        if suffix in {".xls", ".xlsx"}:
            return "excel_inv_pl"
        return "contract_word"
    if (
        re.search(r"\b(?:purchase order|customer po|po)\b", normalized)
        or name.startswith("ipo")
        or re.match(r"^po(?:\d+|[-_\s])", name)
        or re.match(r"^so\b", normalized)
    ):
        return "po_customer"
    if re.search(
        r"\b(?:pack inv|packing list|pack list|invoice pl|inv pl|check list|checklist|bk hd|p inv|pkl)\b",
        normalized,
    ):
        return (
            "packing_list"
            if suffix == ".pdf" and "pkl" in normalized
            else "excel_inv_pl"
        )
    if re.search(r"\b(?:commercial invoice|invoice\w*|inv)\b", normalized) or re.match(
        r"^docs?\b", normalized
    ):
        return "commercial_invoice"
    return None


def parse_document(doc_type: str, file_path: Path) -> tuple[dict[str, Any], str, str]:
    suffix = file_path.suffix.lower()
    if suffix in (".xls", ".xlsx"):
        return parse_excel_document(doc_type, file_path)
    if suffix == ".docx":
        return parse_docx_document(doc_type, file_path)
    if suffix == ".pdf":
        return parse_pdf_document(doc_type, file_path)
    if suffix in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        return parse_image_document(doc_type, file_path)
    data = empty_extracted()
    data["parse_warnings"].append(f"Định dạng chưa hỗ trợ: {suffix}")
    return data, "PARSE_FALLBACK", ""


__all__ = ["DOC_TYPES", "guess_doc_type", "parse_document", "empty_extracted"]
