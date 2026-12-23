"""Document parser dispatcher and filename classifier."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .docx_parser import parse_docx_document
from .excel_parser import parse_excel_document
from .models import DOC_TYPES, empty_extracted
from .pdf_parser import parse_image_document, parse_pdf_document


def guess_doc_type(filename: str) -> str | None:
    """Suggest a document category from filename markers; return None if ambiguous."""
    name = Path(filename.replace("\\", "/")).name.casefold()
    normalized = re.sub(r"[\s_-]+", " ", name)

    if re.search(r"\bphyto\w*", normalized):
        return "phyto"
    if re.search(r"\b(?:certificate of origin|c\s*/?\s*o|rcep)\b", normalized) or re.match(r"^co\d+", normalized):
        return "co"
    if re.search(r"\b(?:bill of lading|b\s*/?\s*l|bol|sgn\d*)\b", normalized):
        return "bol"
    if re.search(r"\b(?:nsx|manufacture date report)\b", normalized):
        return "doc_report"
    if re.search(r"\breport\w*", normalized):
        if Path(name).suffix.lower() in {".docx", ".doc", ".pdf"}:
            return "contract_word"
        return "doc_report"
    if re.search(r"\b(?:shelf life|bbd\w*|lot list|lot)\b", normalized):
        return "co_lot_list"
    if re.search(r"\b(?:contract|agreement)\w*", normalized):
        if Path(name).suffix.lower() in {".xls", ".xlsx"}:
            return "excel_inv_pl"
        return "contract_word"
    if (
        re.search(r"\b(?:purchase order|customer po|po)\b", normalized)
        or name.startswith("ipo")
        or re.match(r"^po(?:\d+|[-_\s])", name)
    ):
        return "po_customer"
    if re.search(
        r"\b(?:pack inv|packing list|pack list|invoice pl|inv pl|check list|checklist|bk hd)\b",
        normalized,
    ):
        return "excel_inv_pl"
    if re.search(r"\b(?:commercial invoice|invoice\w*|inv)\b", normalized) or re.match(r"^docs?\b", normalized):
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
