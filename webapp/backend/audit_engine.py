"""Export document audit engine."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from rapidfuzz import fuzz

from parsers.common_fields import (
    is_container_number,
    is_valid_seal,
    normalize_seal,
)
from parsers.models import DOC_TYPES
from partner_profiles import (
    get_partner_active_phase_nums,
    get_partner_doc_types,
    get_partner_profile,
)

PHASE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "num": 1,
        "name": "P1: Chuẩn bị & nguồn gốc",
        "desc": "Contract/Report ↔ PO/IPO: đủ bộ chứng từ, Source of Truth, parser status, IPO number",
    },
    {
        "num": 2,
        "name": "P2: Contract ↔ Invoice / Excel Invoice-PL",
        "desc": "Shipper, consignee, tên hàng, Qty/N.W./G.W./Price/Total, ngày phát hành",
    },
    {
        "num": 3,
        "name": "P3: Commercial Invoice ↔ BOL",
        "desc": "Đối chiếu Container/Seal giữa Commercial Invoice và BOL",
    },
    {
        "num": 4,
        "name": "P4: Contract/Excel ↔ BOL",
        "desc": "Đối chiếu cảng/lộ trình và tổng G.W. giữa Contract/Excel và BOL",
    },
    {
        "num": 5,
        "name": "P5: Contract/Excel ↔ Phyto",
        "desc": "Đối chiếu cảng dỡ và N.W./G.W. giữa Contract/Excel và Phyto",
    },
    {
        "num": 6,
        "name": "P6: Report ↔ Shelf Life/BBD",
        "desc": "Đối chiếu MFG và số thùng giữa Report và Shelf Life/BBD",
    },
    {
        "num": 7,
        "name": "P7: Report ↔ Contract/Excel",
        "desc": "Đối chiếu tổng N.W. và G.W. giữa Report và Contract/Excel Invoice-PL",
    },
    {
        "num": 8,
        "name": "P8: PO/IPO ↔ Phyto",
        "desc": "Đối chiếu tên hàng giữa IPO/PO PDF và Phyto",
    },
    {
        "num": 9,
        "name": "P9: CO ↔ BOL",
        "desc": "Đối chiếu ngày đi, cảng dỡ và tàu giữa CO và BOL",
    },
    {
        "num": 10,
        "name": "P10: CO ↔ Contract",
        "desc": "Đối chiếu cảng/lộ trình và tổng G.W. giữa CO và Contract workbook",
    },
]

ACTIVE_PHASE_NUMS = [1, 2, 3, 4, 5, 6, 7]

DEFAULT_PHASE_FUZZY_THRESHOLDS: dict[int, float] = {
    1: 80.0,
    2: 80.0,
    3: 50.0,
    4: 80.0,
    5: 80.0,
    6: 80.0,
    7: 50.0,
}


def resolve_phase_fuzzy_threshold(
    phase_num: int,
    source_of_truth: dict[str, Any] | None = None,
    override: float | None = None,
) -> float:
    if override is not None:
        return max(0.0, min(100.0, float(override)))
    if source_of_truth and isinstance(
        source_of_truth.get("phase_fuzzy_thresholds"), dict
    ):
        saved = source_of_truth["phase_fuzzy_thresholds"].get(str(phase_num))
        if saved is None:
            saved = source_of_truth["phase_fuzzy_thresholds"].get(phase_num)
        if saved is not None:
            try:
                return max(0.0, min(100.0, float(saved)))
            except (TypeError, ValueError):
                pass
    partner_id = str((source_of_truth or {}).get("partner_id") or "sam")
    defaults = get_partner_profile(partner_id).get(
        "default_thresholds", DEFAULT_PHASE_FUZZY_THRESHOLDS
    )
    return float(defaults.get(phase_num, 80.0))


def previous_active_phase(phase_num: int, partner_id: str = "sam") -> int | None:
    prior = [
        num for num in get_partner_active_phase_nums(partner_id) if num < phase_num
    ]
    return prior[-1] if prior else None


def next_active_phase(phase_num: int, partner_id: str = "sam") -> int | None:
    following = [
        num for num in get_partner_active_phase_nums(partner_id) if num > phase_num
    ]
    return following[0] if following else None


def _fmt_num(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        num = round(float(val), 2)
        return (
            str(int(num)) if num.is_integer() else f"{num:.2f}".rstrip("0").rstrip(".")
        )
    except (TypeError, ValueError):
        return str(val)


def _norm(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _compose_join(values: list[Any], joiner: str = " | ") -> str:
    parts = [_norm(value) for value in values]
    return joiner.join(parts) if any(parts) else ""


def _compose_labeled(
    pairs: list[tuple[str, Any]], joiner: str = ", "
) -> str:
    rendered: list[str] = []
    has_value = False
    for label, value in pairs:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            text = _fmt_num(value)
        else:
            text = _norm(value)
        if text:
            has_value = True
        rendered.append(f"{label}={text}")
    return joiner.join(rendered) if has_value else ""


def _compose_pair(left: Any, right: Any, arrow: str) -> str:
    left_s, right_s = _norm(left), _norm(right)
    if not left_s and not right_s:
        return ""
    return f"{left_s} {arrow} {right_s}"


def _fill_missing_values(
    primary: dict[str, Any], fallback: dict[str, Any]
) -> dict[str, Any]:
    return {
        key: value if value not in (None, "", [], {}) else fallback.get(key, value)
        for key, value in primary.items()
    }


def _fuzzy_score(a: str, b: str) -> float:
    a_s, b_s = _norm(a).upper(), _norm(b).upper()
    if not a_s or not b_s:
        return 0.0
    if a_s == b_s:
        return 100.0
    return round(
        float(max(fuzz.token_sort_ratio(a_s, b_s), fuzz.token_set_ratio(a_s, b_s))), 1
    )


def _source_filename(docs_by_type: dict[str, dict[str, Any]], doc_type: str) -> str:
    doc = docs_by_type.get(doc_type)
    if not doc and doc_type == "contract_word":
        doc = docs_by_type.get("excel_inv_pl")
    if doc:
        filenames = doc.get("filenames") or [doc.get("filename", "")]
        return "; ".join(name for name in filenames if name)
    labels = {item["key"]: item["label"] for item in DOC_TYPES}
    return f"Thiếu file: {labels.get(doc_type, doc_type)}"


# Role-based document fallback ("xoay" chứng từ giữa các loại tương đương).
# Thứ tự trong tuple là ưu tiên chọn nguồn chính; các nguồn sau bù field còn thiếu.
ROLE_CANDIDATES: dict[str, tuple[str, ...]] = {
    "contract": (
        "contract_word",
        "excel_inv_pl",
        "doc_report",
        "commercial_invoice",
        "packing_list",
    ),
    "invoice": (
        "commercial_invoice",
        "packing_list",
        "excel_inv_pl",
        "doc_report",
        "contract_word",
    ),
    "packing": (
        "packing_list",
        "commercial_invoice",
        "excel_inv_pl",
        "doc_report",
        "contract_word",
    ),
    "excel_packing": (
        "excel_inv_pl",
        "packing_list",
        "commercial_invoice",
        "doc_report",
        "contract_word",
    ),
    "report": (
        "doc_report",
        "contract_word",
        "commercial_invoice",
        "packing_list",
    ),
    "shelf_life": ("co_lot_list",),
    "lot": (
        "co_lot_list",
        "doc_report",
        "excel_inv_pl",
        "commercial_invoice",
        "packing_list",
        "contract_word",
    ),
    "po": ("po_customer",),
    "bol": ("bol",),
    "co": ("co",),
    "phyto": ("phyto",),
    "coa": ("coa",),
}


def _source_from_document(
    doc_type: str, document: dict[str, Any]
) -> dict[str, Any]:
    filename = str(document.get("filename") or "")
    return {
        "doc_type": doc_type,
        "filename": filename,
        "filenames": [filename] if filename else [],
        "extracted": dict(document.get("extracted") or {}),
    }


def _sources_for_doc_type(
    docs_by_type: dict[str, dict[str, Any]], doc_type: str
) -> list[dict[str, Any]]:
    entry = docs_by_type.get(doc_type)
    if not entry:
        return []

    documents = entry.get("documents") or []
    if doc_type == "co_lot_list" and documents:
        shelf_documents = [
            document
            for document in documents
            if "shelf life" in str(document.get("filename", "")).lower()
        ]
        ordered = [
            *shelf_documents,
            *[document for document in documents if document not in shelf_documents],
        ]
        return [_source_from_document(doc_type, document) for document in ordered]

    filenames = [
        str(name)
        for name in (
            entry.get("filenames")
            or ([entry.get("filename")] if entry.get("filename") else [])
        )
        if name
    ]
    return [
        {
            "doc_type": doc_type,
            "filename": "; ".join(filenames),
            "filenames": filenames,
            "extracted": dict(entry.get("extracted") or {}),
        }
    ]


def _resolve_role(
    docs_by_type: dict[str, dict[str, Any]],
    role: str,
    exclude_filenames: set[str] | None = None,
) -> tuple[dict[str, Any], list[str], set[str]]:
    """Resolve data for a role, rotating through equivalent document types.

    Returns (merged_extracted, display_filenames, all_used_filenames).
    display_filenames chỉ lấy từ nguồn ưu tiên đầu tiên; all_used_filenames gồm
    mọi file đã bù dữ liệu để tránh đối chiếu một file với chính nó.
    """
    excluded = {name for name in (exclude_filenames or set()) if name}
    sources: list[dict[str, Any]] = []
    for doc_type in ROLE_CANDIDATES.get(role, (role,)):
        for source in _sources_for_doc_type(docs_by_type, doc_type):
            names = set(source.get("filenames") or [])
            if names and names & excluded:
                continue
            sources.append(source)

    if not sources:
        return {}, [], set()

    primary = sources[0]
    merged = dict(primary.get("extracted") or {})
    display = list(primary.get("filenames") or [])
    used = set(display)
    for source in sources[1:]:
        source_data = source.get("extracted") or {}
        contributed = False
        for key, value in source_data.items():
            if key == "parse_warnings":
                continue
            if value in (None, "", [], {}):
                continue
            if merged.get(key) in (None, "", [], {}):
                merged[key] = value
                contributed = True
        if contributed:
            used.update(source.get("filenames") or [])
    return merged, display, used


def _resolve_fixed_roles(
    docs_by_type: dict[str, dict[str, Any]],
    doc_types: tuple[str, ...],
    exclude_filenames: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    excluded = {name for name in (exclude_filenames or set()) if name}
    sources: list[dict[str, Any]] = []
    for doc_type in doc_types:
        for source in _sources_for_doc_type(docs_by_type, doc_type):
            names = set(source.get("filenames") or [])
            if names and names & excluded:
                continue
            sources.append(source)
    if not sources:
        return {}, []
    primary = sources[0]
    merged = dict(primary.get("extracted") or {})
    display = list(primary.get("filenames") or [])
    for source in sources[1:]:
        for key, value in (source.get("extracted") or {}).items():
            if key == "parse_warnings" or value in (None, "", [], {}):
                continue
            if merged.get(key) in (None, "", [], {}):
                merged[key] = value
    return merged, display


def _resolve_pair(
    docs_by_type: dict[str, dict[str, Any]],
    role_a: str,
    role_b: str,
) -> tuple[dict[str, Any], list[str], dict[str, Any], list[str]]:
    data_a, files_a, _ = _resolve_role(docs_by_type, role_a)
    data_b, files_b, _ = _resolve_role(
        docs_by_type, role_b, exclude_filenames=set(files_a)
    )
    return data_a, files_a, data_b, files_b


def _merge_doc_records(documents: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """Merge extracted fields and filenames across a filtered list of document records."""
    if not documents:
        return {}, []
    merged: dict[str, Any] = {}
    filenames: list[str] = []
    for doc in documents:
        fname = str(doc.get("filename") or "")
        if fname and fname not in filenames:
            filenames.append(fname)
        for key, value in (doc.get("extracted") or {}).items():
            if key == "parse_warnings" or value in (None, "", [], {}):
                continue
            if key in (
                "lot_numbers",
                "po_numbers",
                "container_seal_pairs",
                "container_rows",
                "lot_rows",
            ):
                existing_items = merged.get(key, [])
                combined = list(existing_items)
                for item in value:
                    if item not in combined:
                        combined.append(item)
                merged[key] = combined
            elif merged.get(key) in (None, "", [], {}):
                merged[key] = value
    return merged, filenames


def _resolve_fixed_doc(
    docs_by_type: dict[str, dict[str, Any]],
    doc_type: str,
    exclude_filenames: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Resolve data strictly for an exact doc_type with no cross-type fallback."""
    entry = docs_by_type.get(doc_type)
    if not entry:
        return {}, []
    excluded = {name for name in (exclude_filenames or set()) if name}
    documents = entry.get("documents") or []
    if documents:
        kept = [
            doc
            for doc in documents
            if str(doc.get("filename") or "") not in excluded
        ]
        return _merge_doc_records(kept)
    filenames = [
        str(name)
        for name in (
            entry.get("filenames")
            or ([entry.get("filename")] if entry.get("filename") else [])
        )
        if name and str(name) not in excluded
    ]
    if not filenames:
        return {}, []
    return dict(entry.get("extracted") or {}), filenames


def _resolve_fixed_pair(
    docs_by_type: dict[str, dict[str, Any]],
    doc_type_a: str,
    doc_type_b: str,
) -> tuple[dict[str, Any], list[str], dict[str, Any], list[str]]:
    """Resolve a strict A ↔ B pair by exact doc_type without ROLE_CANDIDATES fallback."""
    data_a, files_a = _resolve_fixed_doc(docs_by_type, doc_type_a)
    data_b, files_b = _resolve_fixed_doc(
        docs_by_type, doc_type_b, exclude_filenames=set(files_a)
    )
    return data_a, files_a, data_b, files_b


def _resolve_matching_doc(
    docs_by_type: dict[str, dict[str, Any]],
    doc_type: str,
    counterpart_data: dict[str, Any],
    exclude_filenames: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Select canonical/matching file(s) when multiple files share doc_type (e.g. PO/SO PDFs)."""
    entry = docs_by_type.get(doc_type)
    if not entry:
        return {}, []
    excluded = {name for name in (exclude_filenames or set()) if name}
    documents = [
        doc
        for doc in (entry.get("documents") or [])
        if str(doc.get("filename") or "") not in excluded
    ]
    if len(documents) <= 1 or not counterpart_data:
        return _resolve_fixed_doc(docs_by_type, doc_type, exclude_filenames=excluded)

    counterpart_pos = set(_po_number_set(counterpart_data))
    if not counterpart_pos:
        return _merge_doc_records(documents)

    matched = [
        doc
        for doc in documents
        if set(_po_number_set(doc.get("extracted") or {})) & counterpart_pos
    ]
    if matched:
        return _merge_doc_records(matched)
    return _merge_doc_records(documents)


def _source_label(files: list[str], role: str) -> str:
    if files:
        return "; ".join(files)
    if not role:
        return "Không có file đối chiếu"
    labels = {item["key"]: item["label"] for item in DOC_TYPES}
    primary = ROLE_CANDIDATES.get(role, (role,))[0]
    return f"Thiếu file: {labels.get(primary, primary)}"


def _attach_sources(
    checks: list[dict[str, Any]],
    source_map: dict[str, tuple[list[str], list[str], str, str]],
    default_roles: tuple[str, str] = ("contract", "excel_packing"),
) -> None:
    for check in checks:
        files_a, files_b, role_a, role_b = source_map.get(
            check["id"],
            ([], [], default_roles[0], default_roles[1]),
        )
        check["source_file_1"] = _source_label(files_a, role_a)
        check["source_file_2"] = _source_label(files_b, role_b)


def _num_similarity(a: float | None, b: float | None) -> float:
    if a is None or b is None:
        return 0.0
    if a == b:
        return 100.0
    denom = max(abs(a), abs(b))
    if denom == 0:
        return 100.0
    return round(max(0.0, (1.0 - abs(a - b) / denom) * 100.0), 4)


_PORT_STOPWORDS = {
    "PORT",
    "CITY",
    "COUNTRY",
    "CHINA",
    "VIETNAM",
    "VIET",
    "NAM",
    "CANADA",
    "CN",
    "VN",
}


def _port_tokens(value: Any) -> tuple[str, ...]:
    text = re.sub(r"[^A-Z0-9]+", " ", _norm(value).upper())
    return tuple(token for token in text.split() if token and token not in _PORT_STOPWORDS)


def _numeric_tokens(value: Any) -> tuple[str, ...]:
    text = _norm(value).upper().replace(",", ".")
    found = re.findall(r"\d+(?:\.\d+)?", text)
    return tuple(sorted(found))


def _numeric_mismatch(a: Any, b: Any) -> bool:
    a_tokens = set(_numeric_tokens(a))
    b_tokens = set(_numeric_tokens(b))
    if not a_tokens or not b_tokens:
        return False
    return not (a_tokens <= b_tokens or b_tokens <= a_tokens)


def _extract_month_year(date_str: str) -> tuple[str, str]:
    s = _norm(date_str).upper()
    if not s:
        return "", ""
    # MM/DD/YYYY
    m1 = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m1:
        return m1.group(1).lstrip("0"), m1.group(3)
    # DD MMM YYYY
    months = {
        "JAN": "1",
        "FEB": "2",
        "MAR": "3",
        "APR": "4",
        "MAY": "5",
        "JUN": "6",
        "JUL": "7",
        "AUG": "8",
        "SEP": "9",
        "OCT": "10",
        "NOV": "11",
        "DEC": "12",
    }
    m2 = re.search(r"(\d{1,2})\s+([A-Z]{3})[A-Z]*\.?,?\s+(\d{4})", s)
    if m2 and m2.group(2) in months:
        return months[m2.group(2)], m2.group(3)
    return "", ""


def _make_check(
    cid: str,
    status: str,
    val_a: Any,
    val_b: Any,
    sim: str,
    evidence: str,
    action: str,
    cause: str = "",
    fix: str = "",
    source_truth: str = "PO khách / Contract",
    risk: str = "Trung bình",
) -> dict[str, Any]:
    return {
        "id": cid,
        "status": status,
        "giá_trị_A": _norm(val_a) or "THIẾU",
        "giá_trị_B": _norm(val_b) or "THIẾU",
        "độ_giống": sim,
        "bằng_chứng": evidence,
        "hành_động": action,
        "nguyên_nhân": cause,
        "cách_sửa": fix,
        "nguồn_gốc": source_truth,
        "rủi_ro": risk,
    }


def _check_exact(
    cid: str,
    val_a: Any,
    val_b: Any,
    evidence: str,
    source_truth: str = "PO khách / Contract",
    risk: str = "Cao",
) -> dict[str, Any]:
    a_s, b_s = _norm(val_a), _norm(val_b)
    if not a_s or not b_s:
        return _make_check(
            cid,
            "THIẾU",
            a_s,
            b_s,
            "0%",
            evidence,
            "Bổ sung dữ liệu còn thiếu từ chứng từ gốc hoặc nhập tay.",
            "Chứng từ chưa có trường dữ liệu hoặc file scan/ảnh chưa trích xuất được.",
            f"Kiểm tra bản gốc {source_truth} và cập nhật giá trị.",
            source_truth,
            risk,
        )
    ok = a_s.upper() == b_s.upper()
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        a_s,
        b_s,
        "100%" if ok else f"{_fuzzy_score(a_s, b_s)}%",
        evidence,
        "Khớp tuyệt đối."
        if ok
        else f"Sai lệch giá trị giữa hai chứng từ; điều chỉnh theo {source_truth}.",
        "" if ok else f"Giá trị '{b_s}' không khớp tuyệt đối với '{a_s}'.",
        "" if ok else f"Sửa lại theo đúng {source_truth}: '{a_s}'.",
        source_truth,
        risk,
    )


def _multi_value_tokens(value: Any) -> list[str]:
    return list(
        dict.fromkeys(
            token.strip().upper()
            for token in re.split(r"[;,|\n]+", str(value or ""))
            if token.strip()
        )
    )


def _container_seal_parts(data: dict[str, Any]) -> dict[str, Any]:
    pairs: list[tuple[str, str]] = []
    for item in data.get("container_seal_pairs") or []:
        if not isinstance(item, dict):
            continue
        container = str(item.get("container_no") or "").strip().upper()
        seal = normalize_seal(item.get("seal_no"))
        if container and is_container_number(container):
            pairs.append((container, seal if is_valid_seal(seal) else ""))

    containers = [container for container, _seal in pairs]
    if not containers:
        containers = [
            token
            for token in _multi_value_tokens(data.get("container_no"))
            if is_container_number(token)
        ]
    seals = [seal for _container, seal in pairs if seal]
    if not seals:
        seals = [
            token
            for token in _multi_value_tokens(data.get("seal_no"))
            if is_valid_seal(token)
        ]
    pair_map = {container: seal for container, seal in pairs if seal}
    has_complete_pairs = bool(pair_map) and set(pair_map) == set(containers)
    return {
        "containers": list(dict.fromkeys(containers)),
        "seals": list(dict.fromkeys(seals)),
        "pair_map": pair_map,
        "has_complete_pairs": has_complete_pairs,
    }


def _container_seal_display(data: dict[str, Any], parts: dict[str, Any]) -> str:
    container_text = _norm(data.get("container_no")) or "; ".join(
        parts["containers"]
    )
    seal_text = _norm(data.get("seal_no")) or "; ".join(parts["seals"])
    return _compose_labeled([("CNTR", container_text), ("SEAL", seal_text)])


def _check_container_seal(
    cid: str,
    data_a: dict[str, Any],
    data_b: dict[str, Any],
    evidence: str,
    source_truth: str = "PO khách / Contract",
    risk: str = "Cao",
) -> dict[str, Any]:
    parts_a = _container_seal_parts(data_a)
    parts_b = _container_seal_parts(data_b)
    text_a = _container_seal_display(data_a, parts_a)
    text_b = _container_seal_display(data_b, parts_b)
    if not text_a or not text_b:
        return _make_check(
            cid,
            "THIẾU",
            text_a,
            text_b,
            "0%",
            evidence,
            "Bổ sung dữ liệu Container/Seal còn thiếu từ chứng từ gốc.",
            "Chứng từ chưa có Container/Seal hoặc parser chưa trích xuất được.",
            f"Kiểm tra bản gốc {source_truth} và cập nhật Container/Seal.",
            source_truth,
            risk,
        )

    containers_a, containers_b = set(parts_a["containers"]), set(parts_b["containers"])
    seals_a, seals_b = set(parts_a["seals"]), set(parts_b["seals"])
    issues: list[str] = []
    if containers_a != containers_b:
        missing_b = sorted(containers_a - containers_b)
        missing_a = sorted(containers_b - containers_a)
        detail = []
        if missing_b:
            detail.append(f"thiếu ở vế B: {', '.join(missing_b)}")
        if missing_a:
            detail.append(f"thiếu ở vế A: {', '.join(missing_a)}")
        issues.append("Container lệch (" + "; ".join(detail) + ")")
    if seals_a != seals_b:
        missing_b = sorted(seals_a - seals_b)
        missing_a = sorted(seals_b - seals_a)
        detail = []
        if missing_b:
            detail.append(f"thiếu ở vế B: {', '.join(missing_b)}")
        if missing_a:
            detail.append(f"thiếu ở vế A: {', '.join(missing_a)}")
        issues.append("Seal lệch (" + "; ".join(detail) + ")")
    if parts_a["has_complete_pairs"] and parts_b["has_complete_pairs"]:
        for container in sorted(
            set(parts_a["pair_map"]) & set(parts_b["pair_map"])
        ):
            if parts_a["pair_map"][container] != parts_b["pair_map"][container]:
                issues.append(
                    f"Seal của container {container} lệch: "
                    f"A={parts_a['pair_map'][container]}, "
                    f"B={parts_b['pair_map'][container]}"
                )

    ok = not issues
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        text_a,
        text_b,
        "100%" if ok else f"{_fuzzy_score(text_a, text_b)}%",
        evidence,
        "Khớp tuyệt đối."
        if ok
        else "Sai lệch Container/Seal; điều chỉnh theo nguồn gốc.",
        "" if ok else "; ".join(issues) + ".",
        "" if ok else f"Sửa lại theo đúng {source_truth}: '{text_a}'.",
        source_truth,
        risk,
    )


WEIGHT_TOLERANCE_KG = 0.005


def _weight_number(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _check_weight_totals(
    cid: str,
    metric_sources: list[tuple[str, list[tuple[str, Any]]]],
    evidence: str,
    source_truth: str = "Chứng từ gốc",
    risk: str = "Cao",
) -> dict[str, Any]:
    """Compare total N.W./G.W. across sources with a 0.005 kg tolerance."""
    value_a_parts: list[tuple[str, Any]] = []
    value_b_parts: list[str] = []
    details: list[str] = []
    missing_fields: list[str] = []
    failed_fields: list[str] = []

    for metric, sources in metric_sources:
        present: list[tuple[str, float]] = []
        missing_sources: list[str] = []
        for label, raw_value in sources:
            number = _weight_number(raw_value)
            if number is None:
                missing_sources.append(label)
            else:
                present.append((label, number))
        if present:
            value_a_parts.append((metric, _fmt_num(present[0][1])))
            baseline_label, baseline_value = present[0]
            for label, number in present[1:]:
                value_b_parts.append(
                    f"{metric} {label}={_fmt_num(number)}"
                )
            for label in missing_sources:
                value_b_parts.append(f"{metric} {label}=THIẾU")
            if len(present) < 2:
                missing_fields.append(metric)
                details.append(f"{metric}: thiếu nguồn đối chiếu độc lập")
            else:
                mismatched = [
                    (label, number)
                    for label, number in present[1:]
                    if abs(number - baseline_value) > WEIGHT_TOLERANCE_KG
                ]
                if missing_sources:
                    missing_fields.append(metric)
                if mismatched:
                    failed_fields.append(metric)
                    summary = ", ".join(
                        f"{label}={_fmt_num(number)}"
                        for label, number in present
                    )
                    details.append(f"{metric}: lệch ({summary})")
                elif not missing_sources:
                    summary = ", ".join(
                        f"{label}={_fmt_num(number)}"
                        for label, number in present
                    )
                    details.append(f"{metric}: khớp ({summary})")
        else:
            missing_fields.append(metric)
            value_b_parts.append(f"{metric}=THIẾU")

    value_a = _compose_labeled(value_a_parts)
    value_b = " | ".join(value_b_parts)
    if missing_fields:
        status = "THIẾU"
    elif failed_fields:
        status = "FAIL"
    else:
        status = "PASS"

    if status == "PASS":
        action = (
            f"Tất cả tổng N.W./G.W. khớp trong dung sai {WEIGHT_TOLERANCE_KG} kg."
        )
        cause = ""
        fix = ""
        similarity = "100%"
    elif status == "THIẾU":
        action = (
            "Bổ sung dữ liệu trọng lượng còn thiếu: "
            + ", ".join(dict.fromkeys(missing_fields))
            + "."
        )
        cause = "Thiếu nguồn/giá trị tổng N.W./G.W. để đối chiếu."
        fix = f"Kiểm tra bản gốc và bổ sung tổng N.W./G.W. theo {source_truth}."
        similarity = "0%"
    else:
        action = (
            "Sai lệch tổng trọng lượng: "
            + ", ".join(dict.fromkeys(failed_fields))
            + "; kiểm tra lại số liệu gốc."
        )
        cause = "Chênh lệch tổng N.W./G.W. vượt dung sai 0.005 kg."
        fix = f"Điều chỉnh số liệu theo đúng {source_truth} trước khi phát hành."
        similarity = "0%"

    return _make_check(
        cid,
        status,
        value_a,
        value_b,
        similarity,
        f"{evidence} — " + "; ".join(details),
        action,
        cause,
        fix,
        source_truth,
        risk,
    )


def _check_fuzzy(
    cid: str,
    val_a: Any,
    val_b: Any,
    evidence: str,
    threshold: float = 80.0,
    source_truth: str = "Contract / PO khách",
    risk: str = "Trung bình",
) -> dict[str, Any]:
    a_s, b_s = _norm(val_a), _norm(val_b)
    if not a_s or not b_s:
        return _make_check(
            cid,
            "THIẾU",
            a_s,
            b_s,
            "0%",
            evidence,
            "Thiếu dữ liệu để đối chiếu fuzzy.",
            "Trường dữ liệu trống hoặc parse lỗi.",
            f"Kiểm tra lại trong {source_truth}.",
            source_truth,
            risk,
        )
    score = _fuzzy_score(a_s, b_s)
    numeric_mismatch = _numeric_mismatch(a_s, b_s)
    ok = score >= threshold and not numeric_mismatch
    if numeric_mismatch:
        action = "Sai lệch số liệu/mã số giữa hai chứng từ; đối chiếu lại bản gốc."
        cause = "Các token số khác nhau dù độ giống chữ đạt ngưỡng."
    elif ok:
        action = f"Đạt ngưỡng fuzzy ≥{int(threshold)}%."
        cause = ""
    else:
        action = f"Độ giống {score}% < {int(threshold)}%, cần rà soát."
        cause = f"Cách viết/mô tả khác biệt vượt ngưỡng cho phép ({score}% < {int(threshold)}%)."
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        a_s,
        b_s,
        f"{score}%",
        evidence,
        action,
        cause,
        "" if ok else f"Chuẩn hóa văn bản theo {source_truth}.",
        source_truth,
        risk,
    )


def _check_date_exact(
    cid: str,
    val_a: Any,
    val_b: Any,
    evidence: str,
    source_truth: str = "Contract / PO khách",
    risk: str = "Cao",
) -> dict[str, Any]:
    return _check_group(
        cid,
        [{"label": "Ngày", "a": val_a, "b": val_b, "mode": "date"}],
        evidence,
        source_truth,
        risk,
    )


def _container_numbers(document: dict[str, Any]) -> list[str]:
    containers: list[str] = []
    for pair in document.get("container_seal_pairs") or []:
        if isinstance(pair, dict):
            value = str(pair.get("container_no") or "").strip().upper()
            if value and value not in containers:
                containers.append(value)
    raw = str(document.get("container_no") or "")
    for token in re.split(r"[;,|\n\s]+", raw):
        token = token.strip().upper()
        if token and token not in containers:
            containers.append(token)
    return containers


def _check_weight(
    cid: str,
    val_a: float | None,
    val_b: float | None,
    evidence: str,
    threshold: float = 90.0,
    source_truth: str = "Excel Invoice-PL",
    risk: str = "Cao",
) -> dict[str, Any]:
    if val_a is None or val_b is None:
        return _make_check(
            cid,
            "THIẾU",
            val_a,
            val_b,
            "0%",
            evidence,
            "Thiếu số liệu trọng lượng / số lượng để đối chiếu.",
            "Không trích xuất được số liệu từ một trong hai chứng từ.",
            f"Đối chiếu trực tiếp bản gốc {source_truth}.",
            source_truth,
            risk,
        )
    val_a_r = round(val_a, 2)
    val_b_r = round(val_b, 2)
    score = _num_similarity(val_a_r, val_b_r)
    ok = score >= threshold
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        str(val_a_r),
        str(val_b_r),
        f"{score}%",
        evidence,
        f"Đạt ngưỡng ≥{int(threshold)}%."
        if ok
        else f"Sai lệch {score}% < {int(threshold)}%, cần kiểm tra lại cân nặng/số thùng.",
        ""
        if ok
        else f"Số liệu {val_b_r} lệch khỏi {val_a_r} quá {100 - int(threshold)}%.",
        "" if ok else f"Cập nhật lại theo {source_truth} ({val_a_r}).",
        source_truth,
        risk,
    )


def run_phase(
    phase_num: int,
    docs_by_type: dict[str, dict[str, Any]],
    source_of_truth: dict[str, Any],
    prior_checks: list[dict[str, Any]] | None = None,
    fuzzy_threshold: float | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Run exactly one active phase and return (checks, summary_text)."""
    partner_id = str((source_of_truth or {}).get("partner_id") or "sam").strip().lower()
    display_phase = phase_num
    phase_fuzzy_threshold = resolve_phase_fuzzy_threshold(
        display_phase, source_of_truth, fuzzy_threshold
    )
    if partner_id != "sam":
        return _run_partner_phase(
            partner_id,
            display_phase,
            docs_by_type,
            phase_fuzzy_threshold,
            source_of_truth,
        )
    checks: list[dict[str, Any]] = []
    check_sources: dict[str, tuple[list[str], list[str], str, str]] = {}

    if display_phase == 1:
        required_keys = [d["key"] for d in DOC_TYPES if d["required"] == "true"]
        missing = [k for k in required_keys if k not in docs_by_type]
        if "contract_word" in missing and docs_by_type.get("excel_inv_pl", {}).get(
            "extracted", {}
        ).get("contract_no"):
            missing.remove("contract_word")
        if "doc_report" in missing and "co_lot_list" in docs_by_type:
            missing.remove("doc_report")
        present = [k for k in required_keys if k not in missing]
        checks.append(
            _make_check(
                "1.1",
                "PASS" if not missing else "THIẾU",
                f"{len(present)}/{len(required_keys)} loại",
                f"Thiếu: {', '.join(missing)}" if missing else "Đủ bộ chứng từ chính",
                f"{round(len(present) / len(required_keys) * 100)}%",
                "Danh sách file đã nạp",
                "Đủ bộ chứng từ."
                if not missing
                else f"Bổ sung file còn thiếu: {', '.join(missing)}",
                source_truth="Bộ chứng từ đầu vào",
                risk="Cao" if missing else "Thấp",
            )
        )
        sot_desc = f"PO={source_of_truth.get('po', 'po_customer')}, Contract={source_of_truth.get('contract', 'contract_word')}"
        checks.append(
            _make_check(
                "1.2",
                "PASS",
                sot_desc,
                sot_desc,
                "100%",
                "Cấu hình Source of Truth",
                "Đã xác định nguồn gốc mặc định: PO khách & Contract.",
                source_truth="Cấu hình phiên Audit",
                risk="Thấp",
            )
        )
        fallback_docs = [
            f"{source.get('filename')} ({source.get('parse_status')})"
            for doc in docs_by_type.values()
            for source in doc.get("documents", [doc])
            if source.get("parse_status") != "OK"
        ]
        file_count = sum(
            len(doc.get("filenames", [doc.get("filename", "")]))
            for doc in docs_by_type.values()
        )
        checks.append(
            _make_check(
                "1.3",
                "THIẾU" if fallback_docs else "PASS",
                f"{file_count} file",
                f"Cần kiểm tra: {', '.join(fallback_docs)}"
                if fallback_docs
                else "Tất cả parse OK",
                f"{round((file_count - len(fallback_docs)) / file_count * 100)}%"
                if file_count
                else "0%",
                "Trạng thái parser từng file",
                "Mở chi tiết file và xác thực thủ công/OCR các trường chưa trích xuất được."
                if fallback_docs
                else "Tất cả file đọc thành công.",
                source_truth="PO khách / Contract",
                risk="Trung bình" if fallback_docs else "Thấp",
            )
        )

        contract_1, contract_1_files = _resolve_fixed_roles(
            docs_by_type, ("contract_word", "doc_report")
        )
        po_1, po_1_files = _resolve_fixed_roles(
            docs_by_type, ("po_customer",), exclude_filenames=set(contract_1_files)
        )
        check_sources.update(
            {
                "1.1": (contract_1_files, po_1_files, "contract", "po"),
                "1.2": (contract_1_files, po_1_files, "contract", "po"),
                "1.3": (contract_1_files, po_1_files, "contract", "po"),
            }
        )
        checks.append(
            _check_exact(
                "1.4",
                contract_1.get("po_no") or contract_1.get("contract_no"),
                po_1.get("po_no") or po_1.get("contract_no"),
                "Contract/Report ↔ IPO PDF (IPO Number)",
                "Contract / PO",
            )
        )
        check_sources["1.4"] = (
            contract_1_files,
            po_1_files,
            "contract",
            "po",
        )
        checks.append(
            _check_exact(
                "1.5",
                _compose_labeled(
                    [
                        ("Qty", contract_1.get("quantity_cases")),
                        ("Price", contract_1.get("unit_price")),
                        ("Total", contract_1.get("total_amount")),
                    ]
                ),
                _compose_labeled(
                    [
                        ("Qty", po_1.get("quantity_cases")),
                        ("Price", po_1.get("unit_price")),
                        ("Total", po_1.get("total_amount")),
                    ]
                ),
                "Contract/Report ↔ PO/IPO (Qty, Unit Price, Total Amount)",
                "Contract / PO",
            )
        )
        checks.append(
            _check_fuzzy(
                "1.6",
                contract_1.get("commodity_name"),
                po_1.get("commodity_name"),
                "Contract/Report ↔ PO/IPO (Tên hàng)",
                min(phase_fuzzy_threshold, 75.0),
                "Contract / PO",
            )
        )
        checks.append(
            _check_date_exact(
                "1.7",
                contract_1.get("contract_date"),
                po_1.get("po_date"),
                "Contract/Report ↔ PO/IPO (Ngày PO / Ngày hợp đồng)",
                "Contract / PO",
            )
        )
        for check_id in ("1.5", "1.6", "1.7"):
            check_sources[check_id] = (
                contract_1_files,
                po_1_files,
                "contract",
                "po",
            )

    elif display_phase == 2:
        contract, contract_files = _resolve_fixed_roles(
            docs_by_type, ("contract_word", "doc_report")
        )
        excel_pack, excel_pack_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",), exclude_filenames=set(contract_files)
        )
        checks.append(
            _check_fuzzy(
                "2.1",
                contract.get("shipper") or contract.get("seller_name"),
                excel_pack.get("shipper") or excel_pack.get("seller_name"),
                "Contract ↔ Excel Invoice-PL (Shipper)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "2.2",
                contract.get("consignee") or contract.get("buyer_name"),
                excel_pack.get("consignee") or excel_pack.get("buyer_name"),
                "Contract ↔ Excel Invoice-PL (Consignee)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "2.3",
                contract.get("commodity_name"),
                excel_pack.get("commodity_name"),
                "Contract ↔ Excel Pack-Inv 1 (Name of commodity)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        c_amt = _fmt_num(contract.get("total_amount"))
        e_amt = _fmt_num(excel_pack.get("total_amount"))
        checks.append(
            _check_exact(
                "2.4",
                _compose_labeled(
                    [
                        ("Qty", contract.get("quantity_cases")),
                        ("N.W.", contract.get("net_weight_kg")),
                        ("G.W.", contract.get("gross_weight_kg")),
                        ("Price", contract.get("unit_price")),
                        ("Total", c_amt),
                    ]
                ),
                _compose_labeled(
                    [
                        ("Qty", excel_pack.get("quantity_cases")),
                        ("N.W.", excel_pack.get("net_weight_kg")),
                        ("G.W.", excel_pack.get("gross_weight_kg")),
                        ("Price", excel_pack.get("unit_price")),
                        ("Total", e_amt),
                    ]
                ),
                "Contract ↔ Excel Pack-Inv 1 (Quantity, N.W., G.W., Unit Price, Total Amount)",
                "Contract / Excel Invoice-PL",
            )
        )
        for check_id in ("2.1", "2.2", "2.3", "2.4"):
            check_sources[check_id] = (
                contract_files,
                excel_pack_files,
                "contract",
                "excel_packing",
            )

        excel_inv, excel_inv_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",)
        )
        invoice, invoice_files = _resolve_fixed_roles(
            docs_by_type,
            ("commercial_invoice",),
            exclude_filenames=set(excel_inv_files),
        )
        checks.append(
            _check_date_exact(
                "2.5",
                excel_inv.get("invoice_date"),
                invoice.get("invoice_date"),
                "Contract sheet TKX ↔ Commercial Invoice (Ngày phát hành)",
                "Contract workbook",
            )
        )
        check_sources["2.5"] = (
            excel_inv_files,
            invoice_files,
            "excel_packing",
            "invoice",
        )
        checks.append(
            _check_exact(
                "2.6",
                _compose_labeled(
                    [
                        ("Contract", contract.get("contract_no")),
                        ("PO", contract.get("po_no")),
                        ("Invoice", contract.get("invoice_no")),
                    ]
                ),
                _compose_labeled(
                    [
                        ("Contract", excel_pack.get("contract_no")),
                        ("PO", excel_pack.get("po_no")),
                        ("Invoice", excel_pack.get("invoice_no")),
                    ]
                ),
                "Contract/Report ↔ Excel Invoice-PL (Số HĐ, PO, Invoice)",
                "Contract / Excel Invoice-PL",
            )
        )
        check_sources["2.6"] = (
            contract_files,
            excel_pack_files,
            "contract",
            "excel_packing",
        )
        checks.append(
            _check_exact(
                "2.7",
                excel_inv.get("invoice_no"),
                invoice.get("invoice_no"),
                "Excel/Contract ↔ Commercial Invoice (Số Invoice)",
                "Contract workbook",
            )
        )
        checks.append(
            _check_group(
                "2.8",
                [
                    {
                        "label": "Qty",
                        "a": excel_inv.get("quantity_cases"),
                        "b": invoice.get("quantity_cases"),
                        "mode": "number",
                        "threshold": 100.0,
                    },
                    {
                        "label": "N.W.",
                        "a": excel_inv.get("net_weight_kg"),
                        "b": invoice.get("net_weight_kg"),
                        "mode": "number",
                        "threshold": 100.0,
                    },
                    {
                        "label": "G.W.",
                        "a": excel_inv.get("gross_weight_kg"),
                        "b": invoice.get("gross_weight_kg"),
                        "mode": "number",
                        "threshold": 100.0,
                    },
                    {
                        "label": "Total",
                        "a": excel_inv.get("total_amount"),
                        "b": invoice.get("total_amount"),
                        "mode": "number",
                        "threshold": 100.0,
                    },
                ],
                "Excel/Contract ↔ Commercial Invoice (Qty, N.W., G.W., Total Amount)",
                "Contract workbook",
                "Cao",
            )
        )
        checks.append(
            _check_group(
                "2.9",
                [
                    {
                        "label": "Shipper",
                        "a": contract.get("shipper") or contract.get("seller_name"),
                        "b": invoice.get("shipper") or invoice.get("seller_name"),
                        "mode": "fuzzy",
                        "threshold": min(phase_fuzzy_threshold, 70.0),
                    },
                    {
                        "label": "Consignee",
                        "a": contract.get("consignee") or contract.get("buyer_name"),
                        "b": invoice.get("consignee") or invoice.get("buyer_name"),
                        "mode": "fuzzy",
                        "threshold": min(phase_fuzzy_threshold, 70.0),
                    },
                ],
                "Contract/Report ↔ Commercial Invoice (Shipper & Consignee)",
                "Contract",
                "Trung bình",
            )
        )
        for check_id in ("2.7", "2.8"):
            check_sources[check_id] = (
                excel_inv_files,
                invoice_files,
                "excel_packing",
                "invoice",
            )
        check_sources["2.9"] = (
            contract_files,
            invoice_files,
            "contract",
            "invoice",
        )

    elif display_phase == 3:
        commercial_invoice, commercial_invoice_files = _resolve_fixed_roles(
            docs_by_type, ("commercial_invoice",)
        )
        bol, bol_files = _resolve_fixed_roles(
            docs_by_type, ("bol",), exclude_filenames=set(commercial_invoice_files)
        )
        checks.append(
            _check_container_seal(
                "3.1",
                commercial_invoice,
                bol,
                "Commercial Invoice ↔ BOL (Container & Seal)",
                "Commercial Invoice",
                "Cao",
            )
        )
        checks.append(
            _check_exact(
                "3.2",
                _compose_labeled([("Qty", commercial_invoice.get("quantity_cases"))]),
                _compose_labeled([("Qty", bol.get("quantity_cases"))]),
                "Commercial Invoice ↔ BOL (Số lượng / Số kiện)",
                "Commercial Invoice",
            )
        )
        checks.append(
            _check_weight_totals(
                "3.3",
                [
                    (
                        "G.W.",
                        [
                            ("Commercial Invoice", commercial_invoice.get("gross_weight_kg")),
                            ("BOL", bol.get("gross_weight_kg")),
                        ],
                    )
                ],
                "Commercial Invoice ↔ BOL (Tổng G.W.)",
                "Commercial Invoice / BOL",
                "Cao",
            )
        )
        checks.append(
            _check_group(
                "3.4",
                [
                    {
                        "label": "Cảng dỡ",
                        "a": commercial_invoice.get("port_of_discharge")
                        or commercial_invoice.get("destination"),
                        "b": bol.get("port_of_discharge"),
                        "mode": "port",
                    },
                    {
                        "label": "Nơi giao",
                        "a": commercial_invoice.get("destination"),
                        "b": bol.get("place_of_delivery"),
                        "mode": "port",
                    },
                ],
                "Commercial Invoice ↔ BOL (Cảng dỡ & Nơi giao)",
                "Commercial Invoice",
                "Trung bình",
            )
        )
        for check_id in ("3.1", "3.2", "3.3", "3.4"):
            check_sources[check_id] = (
                commercial_invoice_files,
                bol_files,
                "commercial_invoice",
                "bol",
            )

    elif display_phase == 4:
        excel_pack, excel_pack_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",)
        )
        bol, bol_files = _resolve_fixed_roles(
            docs_by_type, ("bol",), exclude_filenames=set(excel_pack_files)
        )
        checks.append(
            _check_group(
                "4.1",
                [
                    {
                        "label": "Cảng xếp",
                        "a": excel_pack.get("port_of_loading"),
                        "b": bol.get("port_of_loading"),
                        "mode": "port",
                    },
                    {
                        "label": "Cảng đích",
                        "a": excel_pack.get("destination"),
                        "b": bol.get("destination"),
                        "mode": "port",
                    },
                ],
                "Contract/Excel ↔ BOL (Loading port & Destination)",
                "Contract",
                "Trung bình",
            )
        )
        checks.append(
            _check_group(
                "4.2",
                [
                    {
                        "label": "Cảng dỡ",
                        "a": excel_pack.get("port_of_discharge"),
                        "b": bol.get("port_of_discharge"),
                        "mode": "port",
                    },
                    {
                        "label": "Nơi giao",
                        "a": excel_pack.get("destination"),
                        "b": bol.get("place_of_delivery"),
                        "mode": "port",
                    },
                ],
                "BOL (Port of discharge & Place of delivery) ↔ Contract",
                "Contract",
                "Trung bình",
            )
        )
        checks.append(
            _check_weight_totals(
                "4.3",
                [
                    (
                        "G.W.",
                        [
                            ("Contract/Excel", excel_pack.get("gross_weight_kg")),
                            ("BOL", bol.get("gross_weight_kg")),
                        ],
                    )
                ],
                "Contract/Excel ↔ BOL (Tổng G.W.)",
                "Contract / BOL",
                "Cao",
            )
        )
        checks.append(
            _check_group(
                "4.4",
                [
                    {
                        "label": "PO#",
                        "a": _po_number_set(excel_pack),
                        "b": _po_number_set(bol),
                        "mode": "set",
                    }
                ],
                "Contract/Excel ↔ BOL (PO#)",
                "Contract / BOL",
                "Cao",
            )
        )
        checks.append(
            _check_exact(
                "4.5",
                _compose_labeled([("Qty", excel_pack.get("quantity_cases"))]),
                _compose_labeled([("Qty", bol.get("quantity_cases"))]),
                "Contract/Excel ↔ BOL (Số lượng / Số kiện)",
                "Contract / BOL",
            )
        )
        checks.append(
            _check_exact(
                "4.6",
                excel_pack.get("vessel_name") or excel_pack.get("means_of_transport"),
                bol.get("vessel_name") or bol.get("means_of_transport"),
                "Contract/Excel ↔ BOL (Tên tàu)",
                "Contract / BOL",
                "Trung bình",
            )
        )
        for check_id in ("4.1", "4.2", "4.3", "4.4", "4.5", "4.6"):
            check_sources[check_id] = (
                excel_pack_files,
                bol_files,
                "excel_packing",
                "bol",
            )

    elif display_phase == 5:
        excel_pack, excel_pack_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",)
        )
        phyto, phyto_files = _resolve_fixed_roles(
            docs_by_type, ("phyto",), exclude_filenames=set(excel_pack_files)
        )
        checks.append(
            _check_group(
                "5.1",
                [
                    {
                        "label": "Cảng dỡ",
                        "a": excel_pack.get("port_of_discharge"),
                        "b": phyto.get("port_of_discharge"),
                        "mode": "port",
                    }
                ],
                "Contract/Excel ↔ Phyto (Port of discharge)",
                "Contract/Excel",
                "Trung bình",
            )
        )
        checks.append(
            _check_weight_totals(
                "5.2",
                [
                    (
                        "N.W.",
                        [
                            ("Contract/Excel", excel_pack.get("net_weight_kg")),
                            ("Phyto", phyto.get("net_weight_kg")),
                        ],
                    ),
                    (
                        "G.W.",
                        [
                            ("Contract/Excel", excel_pack.get("gross_weight_kg")),
                            ("Phyto", phyto.get("gross_weight_kg")),
                        ],
                    ),
                ],
                "Contract/Excel ↔ Phyto mục 8 (N.W. & G.W.)",
                "Contract/Excel",
                "Trung bình",
            )
        )
        checks.append(
            _check_exact(
                "5.3",
                excel_pack.get("contract_no") or excel_pack.get("po_no"),
                phyto.get("contract_no") or phyto.get("po_no"),
                "Contract/Excel ↔ Phyto (Số PO / Contract)",
                "Contract/Excel",
                "Trung bình",
            )
        )
        checks.append(
            _check_exact(
                "5.4",
                _compose_labeled([("Qty", excel_pack.get("quantity_cases"))]),
                _compose_labeled([("Qty", phyto.get("quantity_cases"))]),
                "Contract/Excel ↔ Phyto (Số lượng / Số kiện)",
                "Contract/Excel",
                "Trung bình",
            )
        )
        for check_id in ("5.1", "5.2", "5.3", "5.4"):
            check_sources[check_id] = (
                excel_pack_files,
                phyto_files,
                "excel_packing",
                "phyto",
            )

    elif display_phase == 6:
        report_src, report_files = _resolve_fixed_roles(
            docs_by_type, ("contract_word", "doc_report")
        )
        lot_list, lot_files, _ = _resolve_role(docs_by_type, "shelf_life")
        excel_pack, excel_pack_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",)
        )

        lot_rows = lot_list.get("lot_rows") or []
        lot_row_mfg_dates = sorted(
            {
                str(row.get("manufacture_date") or "").strip()
                for row in lot_rows
                if isinstance(row, dict) and row.get("manufacture_date")
            }
        )
        lot_mfg = (
            "; ".join(lot_row_mfg_dates)
            if len(lot_row_mfg_dates) > 1
            else lot_list.get("manufacture_date", "")
        )
        report_mfg = report_src.get("manufacture_date", "")
        if report_mfg and lot_mfg:
            checks.append(
                _check_exact(
                    "6.1",
                    f"MFG={report_mfg}",
                    f"MFG={lot_mfg}",
                    "Report ↔ Shelf Life (Manufacture Date)",
                    "Report / Shelf Life",
                )
            )
            check_sources["6.1"] = (
                report_files,
                lot_files,
                "report",
                "shelf_life",
            )
        elif report_mfg or lot_mfg:
            single_label = "Report" if report_mfg else "Shelf Life"
            single_mfg = report_mfg or lot_mfg
            checks.append(
                _make_check(
                    "6.1",
                    "PASS",
                    f"MFG={single_mfg}",
                    f"MFG={single_mfg}",
                    "100%",
                    f"Chế độ 1 file ({single_label}): Ghi nhận Manufacture Date",
                    f"Đã ghi nhận MFG={single_mfg} từ {single_label} (chế độ 1 file).",
                    "",
                    "",
                    single_label,
                    "Trung bình",
                )
            )
            check_sources["6.1"] = (
                report_files if report_mfg else lot_files,
                [],
                "report" if report_mfg else "shelf_life",
                "",
            )
        else:
            checks.append(
                _make_check(
                    "6.1",
                    "THIẾU",
                    "Không trích xuất được ngày sản xuất từ Report.",
                    "Không trích xuất được ngày sản xuất từ Shelf Life.",
                    "0%",
                    "Report ↔ Shelf Life (Manufacture Date)",
                    "Xác thực Report/Shelf Life để đối chiếu ngày sản xuất.",
                    "Chưa trích xuất đủ ngày sản xuất ở cả hai nguồn.",
                    "Kiểm tra ngày sản xuất trên bản gốc Report / Shelf Life.",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            check_sources["6.1"] = (
                report_files,
                lot_files,
                "report",
                "shelf_life",
            )

        report_quantity = report_src.get("quantity_cases")
        shelf_quantity = lot_list.get("quantity_cases")
        excel_quantity = excel_pack.get("quantity_cases")
        if report_quantity is not None and shelf_quantity is not None:
            checks.append(
                _check_exact(
                    "6.2",
                    f"Qty={_fmt_num(report_quantity)}",
                    f"Qty={_fmt_num(shelf_quantity)}",
                    "Report ↔ Shelf Life (Số thùng)",
                    "Report / Shelf Life",
                )
            )
            check_sources["6.2"] = (
                report_files,
                lot_files,
                "report",
                "shelf_life",
            )
        elif (
            report_quantity is not None or shelf_quantity is not None
        ) and excel_quantity is not None:
            single_label = "Report" if report_quantity is not None else "Shelf Life"
            single_qty = (
                report_quantity if report_quantity is not None else shelf_quantity
            )
            checks.append(
                _check_exact(
                    "6.2",
                    f"Qty={_fmt_num(single_qty)}",
                    f"Qty={_fmt_num(excel_quantity)}",
                    f"{single_label} ↔ Excel Invoice-PL (Số thùng - chế độ 1 file)",
                    f"{single_label} / Excel Invoice-PL",
                )
            )
            check_sources["6.2"] = (
                report_files if report_quantity is not None else lot_files,
                excel_pack_files,
                "report" if report_quantity is not None else "shelf_life",
                "excel_packing",
            )
        else:
            checks.append(
                _make_check(
                    "6.2",
                    "THIẾU",
                    f"Qty={_fmt_num(report_quantity)}",
                    f"Qty={_fmt_num(shelf_quantity)}",
                    "0%",
                    "Report ↔ Shelf Life (Số thùng)",
                    "Bổ sung số lượng còn thiếu.",
                    "Không đủ dữ liệu ở cả hai nguồn hoặc Excel Invoice-PL.",
                    "Kiểm tra cột Quantity.",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            check_sources["6.2"] = (
                report_files,
                lot_files,
                "report",
                "shelf_life",
            )
        if report_files and lot_files:
            checks.append(
                _check_date_exact(
                    "6.3",
                    report_src.get("best_before_date"),
                    lot_list.get("best_before_date"),
                    "Report ↔ Shelf Life (Best Before Date)",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            checks.append(
                _check_group(
                    "6.4",
                    [
                        {
                            "label": "Lot",
                            "a": sorted(set(report_src.get("lot_numbers") or [])),
                            "b": sorted(set(lot_list.get("lot_numbers") or [])),
                            "mode": "set",
                        }
                    ],
                    "Report ↔ Shelf Life (Lot Number)",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            checks.append(
                _check_group(
                    "6.5",
                    [
                        {
                            "label": "Container",
                            "a": sorted(set(_container_numbers(report_src))),
                            "b": sorted(set(_container_numbers(lot_list))),
                            "mode": "set",
                        }
                    ],
                    "Report ↔ Shelf Life (Container No)",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            checks.append(
                _check_date_exact(
                    "6.6",
                    report_src.get("etd"),
                    lot_list.get("departure_date"),
                    "Report ↔ Shelf Life (ETD)",
                    "Report / Shelf Life",
                    "Trung bình",
                )
            )
            for check_id in ("6.3", "6.4", "6.5", "6.6"):
                check_sources[check_id] = (
                    report_files,
                    lot_files,
                    "report",
                    "shelf_life",
                )

    elif display_phase == 7:
        report_src, report_files = _resolve_fixed_roles(
            docs_by_type, ("contract_word", "doc_report")
        )
        excel_pack, excel_pack_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",)
        )
        checks.append(
            _check_weight_totals(
                "7.1",
                [
                    (
                        "N.W.",
                        [
                            ("Report", report_src.get("net_weight_kg")),
                            (
                                "Contract/Excel",
                                excel_pack.get("net_weight_kg"),
                            ),
                        ],
                    ),
                    (
                        "G.W.",
                        [
                            ("Report", report_src.get("gross_weight_kg")),
                            (
                                "Contract/Excel",
                                excel_pack.get("gross_weight_kg"),
                            ),
                        ],
                    ),
                ],
                "Report ↔ Contract/Excel (Tổng N.W. & G.W.)",
                "Report / Contract / Excel",
                "Cao",
            )
        )
        check_sources["7.1"] = (
            report_files,
            excel_pack_files,
            "report",
            "excel_packing",
        )
        checks.append(
            _check_group(
                "7.2",
                [
                    {
                        "label": "Contract No",
                        "a": report_src.get("contract_no"),
                        "b": excel_pack.get("contract_no"),
                        "mode": "exact",
                    },
                    {
                        "label": "PO No",
                        "a": report_src.get("po_no"),
                        "b": excel_pack.get("po_no"),
                        "mode": "exact",
                    },
                    {
                        "label": "Invoice No",
                        "a": report_src.get("invoice_no"),
                        "b": excel_pack.get("invoice_no"),
                        "mode": "exact",
                    },
                    {
                        "label": "Invoice Date",
                        "a": report_src.get("invoice_date"),
                        "b": excel_pack.get("invoice_date"),
                        "mode": "date",
                    },
                ],
                "Report ↔ Contract/Excel (Số HĐ, PO, Invoice, Ngày phát hành)",
                "Report / Contract / Excel",
                "Cao",
            )
        )
        check_sources["7.2"] = (
            report_files,
            excel_pack_files,
            "report",
            "excel_packing",
        )

    elif display_phase == 8:
        po, po_files = _resolve_fixed_roles(docs_by_type, ("po_customer",))
        phyto, phyto_files = _resolve_fixed_roles(
            docs_by_type, ("phyto",), exclude_filenames=set(po_files)
        )
        checks.append(
            _check_fuzzy(
                "8.1",
                po.get("commodity_name"),
                phyto.get("phyto_item_name") or phyto.get("commodity_name"),
                "IPO PDF ↔ Phyto mục 8 (Tên hàng)",
                phase_fuzzy_threshold,
                "IPO PDF",
                "Trung bình",
            )
        )
        check_sources["8.1"] = (po_files, phyto_files, "po", "phyto")
        checks.append(
            _check_exact(
                "8.2",
                _compose_labeled([("Qty", po.get("quantity_cases"))]),
                _compose_labeled([("Qty", phyto.get("quantity_cases"))]),
                "IPO/PO ↔ Phyto (Số lượng / Số kiện)",
                "IPO / PO",
                "Trung bình",
            )
        )
        checks.append(
            _check_exact(
                "8.3",
                po.get("po_no") or po.get("contract_no"),
                phyto.get("contract_no") or phyto.get("po_no"),
                "IPO/PO ↔ Phyto (Số PO / Contract)",
                "IPO / PO",
                "Trung bình",
            )
        )
        for check_id in ("8.2", "8.3"):
            check_sources[check_id] = (po_files, phyto_files, "po", "phyto")

    elif display_phase == 9:
        co, co_files = _resolve_fixed_roles(docs_by_type, ("co",))
        bol, bol_files = _resolve_fixed_roles(
            docs_by_type, ("bol",), exclude_filenames=set(co_files)
        )
        checks.append(
            _check_group(
                "9.1",
                [
                    {
                        "label": "Ngày đi",
                        "a": co.get("departure_date"),
                        "b": bol.get("departure_date"),
                        "mode": "date",
                    },
                    {
                        "label": "Cảng dỡ",
                        "a": co.get("port_of_discharge"),
                        "b": bol.get("port_of_discharge"),
                        "mode": "port",
                    },
                    {
                        "label": "Tàu",
                        "a": co.get("vessel_name"),
                        "b": bol.get("vessel_name"),
                        "mode": "exact",
                    },
                ],
                "CO mục 4.0 ↔ BOL (Ngày đi, cảng dỡ, tàu)",
                "CO / BOL",
                "Trung bình",
            )
        )
        checks.append(
            _check_weight_totals(
                "9.2",
                [
                    (
                        "G.W.",
                        [
                            ("CO", co.get("gross_weight_kg")),
                            ("BOL", bol.get("gross_weight_kg")),
                        ],
                    )
                ],
                "CO ↔ BOL (Tổng G.W.)",
                "CO / BOL",
                "Cao",
            )
        )
        checks.append(
            _check_exact(
                "9.3",
                _compose_labeled([("Qty", co.get("quantity_cases"))]),
                _compose_labeled([("Qty", bol.get("quantity_cases"))]),
                "CO ↔ BOL (Số lượng / Số kiện)",
                "CO / BOL",
                "Cao",
            )
        )
        for check_id in ("9.1", "9.2", "9.3"):
            check_sources[check_id] = (co_files, bol_files, "co", "bol")

    elif display_phase == 10:
        co, co_files = _resolve_fixed_roles(docs_by_type, ("co",))
        excel_pack, excel_files = _resolve_fixed_roles(
            docs_by_type, ("excel_inv_pl",), exclude_filenames=set(co_files)
        )
        checks.append(
            _check_group(
                "10.1",
                [
                    {
                        "label": "Cảng dỡ",
                        "a": co.get("port_of_discharge"),
                        "b": excel_pack.get("destination")
                        or excel_pack.get("port_of_discharge"),
                        "mode": "port",
                    }
                ],
                "CO mục 4.0 ↔ Contract workbook (Cảng/lộ trình)",
                "CO / Contract workbook",
                "Trung bình",
            )
        )
        checks.append(
            _check_weight_totals(
                "10.2",
                [
                    (
                        "G.W.",
                        [
                            ("CO", co.get("gross_weight_kg")),
                            ("Contract", excel_pack.get("gross_weight_kg")),
                        ],
                    )
                ],
                "CO mục 12 ↔ Contract workbook (Tổng G.W.)",
                "CO / Contract workbook",
                "Cao",
            )
        )
        checks.append(
            _check_exact(
                "10.3",
                co.get("invoice_no"),
                excel_pack.get("invoice_no"),
                "CO ↔ Contract/Excel (Số Invoice)",
                "CO / Contract workbook",
                "Cao",
            )
        )
        checks.append(
            _check_date_exact(
                "10.4",
                co.get("invoice_date"),
                excel_pack.get("invoice_date"),
                "CO ↔ Contract/Excel (Ngày Invoice)",
                "CO / Contract workbook",
                "Trung bình",
            )
        )
        checks.append(
            _check_exact(
                "10.5",
                _compose_labeled([("Qty", co.get("quantity_cases"))]),
                _compose_labeled([("Qty", excel_pack.get("quantity_cases"))]),
                "CO ↔ Contract/Excel (Số lượng / Số kiện)",
                "CO / Contract workbook",
                "Cao",
            )
        )
        checks.append(
            _check_group(
                "10.6",
                [
                    {
                        "label": "Shipper",
                        "a": co.get("seller_name") or co.get("shipper"),
                        "b": excel_pack.get("seller_name") or excel_pack.get("shipper"),
                        "mode": "fuzzy",
                        "threshold": phase_fuzzy_threshold,
                    },
                    {
                        "label": "Consignee",
                        "a": co.get("buyer_name") or co.get("consignee"),
                        "b": excel_pack.get("buyer_name") or excel_pack.get("consignee"),
                        "mode": "fuzzy",
                        "threshold": phase_fuzzy_threshold,
                    },
                ],
                "CO ↔ Contract/Excel (Exporter/Importer ↔ Seller/Buyer)",
                "CO / Contract workbook",
                "Trung bình",
            )
        )
        for check_id in ("10.1", "10.2", "10.3", "10.4", "10.5", "10.6"):
            check_sources[check_id] = (
                co_files,
                excel_files,
                "co",
                "excel_packing",
            )

    _attach_sources(checks, check_sources)

    pass_c = sum(1 for c in checks if c["status"] == "PASS")
    fail_c = sum(1 for c in checks if c["status"] == "FAIL")
    miss_c = sum(1 for c in checks if c["status"] == "THIẾU")
    summary = (
        f"Hoàn thành P{display_phase}: {pass_c} PASS, {fail_c} FAIL, {miss_c} THIẾU. "
        "Vui lòng kiểm tra và xác nhận trước khi chuyển sang Phase kế tiếp."
    )
    return checks, summary


def _normalize_date_iso(value: Any) -> str:
    text = _norm(value)
    if not text:
        return ""
    months = {
        "JAN": 1,
        "FEB": 2,
        "MAR": 3,
        "APR": 4,
        "MAY": 5,
        "JUN": 6,
        "JUL": 7,
        "AUG": 8,
        "SEP": 9,
        "OCT": 10,
        "NOV": 11,
        "DEC": 12,
    }
    match = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", text)
    if match:
        year, month, day = (int(part) for part in match.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    if match:
        first, second, year = (int(part) for part in match.groups())
        if second > 12 and first <= 12:
            month, day = first, second
        else:
            day, month = first, second
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(
        r"(\d{1,2})[\s/-]+([A-Za-z]{3})[A-Za-z]*\.?[\s,/-]+(\d{2,4})", text
    )
    if match:
        month = months.get(match.group(2).upper())
        year = int(match.group(3))
        if year < 100:
            year += 2000
        day = int(match.group(1))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(r"([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2}),?\s+(\d{2,4})", text)
    if match:
        month = months.get(match.group(1).upper())
        year = int(match.group(3))
        if year < 100:
            year += 2000
        day = int(match.group(2))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


def _po_number_set(*documents: dict[str, Any]) -> list[str]:
    numbers: set[str] = set()
    for document in documents:
        if not isinstance(document, dict):
            continue
        raw_values: list[str] = []
        po_numbers = document.get("po_numbers")
        if isinstance(po_numbers, list):
            raw_values.extend(str(value) for value in po_numbers)
        if document.get("po_no"):
            raw_values.append(str(document.get("po_no")))
        for raw in raw_values:
            for token in re.findall(r"\d{5,}", raw):
                numbers.add(token)
    return sorted(numbers)


def _format_group_value(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(item) for item in value if str(item))
    if isinstance(value, (int, float)):
        return _fmt_num(value)
    return _norm(value)


def _check_group(
    cid: str,
    fields: list[dict[str, Any]],
    evidence_title: str,
    source_truth: str = "Chứng từ gốc",
    risk: str = "Cao",
) -> dict[str, Any]:
    """Compare multiple labeled fields as one composite check."""
    values_a: list[str] = []
    values_b: list[str] = []
    details: list[str] = []
    missing_fields: list[str] = []
    failed_fields: list[str] = []
    scores: list[float] = []

    for field in fields:
        label = field["label"]
        mode = field.get("mode", "exact")
        raw_a = field.get("a")
        raw_b = field.get("b")

        if mode == "set":
            a_val = sorted(set(raw_a or []))
            b_val = sorted(set(raw_b or []))
            text_a = ", ".join(a_val)
            text_b = ", ".join(b_val)
            missing = not a_val or not b_val
            if missing:
                score = 0.0
                matched = False
            else:
                matched = a_val == b_val
                score = 100.0 if matched else 0.0
        elif mode == "token_set":
            a_val = sorted(
                set(
                    token.strip().upper()
                    for token in re.split(r"[;,|\n]+", _norm(raw_a))
                    if token.strip()
                )
            )
            b_val = sorted(
                set(
                    token.strip().upper()
                    for token in re.split(r"[;,|\n]+", _norm(raw_b))
                    if token.strip()
                )
            )
            text_a = ", ".join(a_val)
            text_b = ", ".join(b_val)
            missing = not a_val or not b_val
            if missing:
                score = 0.0
                matched = False
            else:
                matched = a_val == b_val
                score = 100.0 if matched else 0.0
        elif mode == "number":
            a_num = float(raw_a) if raw_a not in (None, "") else None
            b_num = float(raw_b) if raw_b not in (None, "") else None
            text_a = _fmt_num(a_num)
            text_b = _fmt_num(b_num)
            missing = a_num is None or b_num is None
            threshold = float(field.get("threshold", 100.0))
            if threshold >= 100.0:
                matched = not missing and abs(a_num - b_num) <= 0.004
                score = 100.0 if matched else (_num_similarity(a_num, b_num) if not missing else 0.0)
            else:
                score = _num_similarity(a_num, b_num) if not missing else 0.0
                matched = not missing and score >= threshold
        elif mode == "port":
            a_val = _port_tokens(raw_a)
            b_val = _port_tokens(raw_b)
            text_a = " ".join(a_val)
            text_b = " ".join(b_val)
            missing = not a_val or not b_val
            matched = not missing and a_val == b_val
            score = 100.0 if matched else 0.0
        elif mode == "date":
            a_iso = _normalize_date_iso(raw_a) or _norm(raw_a)
            b_iso = _normalize_date_iso(raw_b) or _norm(raw_b)
            text_a = a_iso
            text_b = b_iso
            missing = not a_iso or not b_iso
            matched = not missing and a_iso.upper() == b_iso.upper()
            score = 100.0 if matched else 0.0
        elif mode == "fuzzy":
            a_s, b_s = _norm(raw_a), _norm(raw_b)
            text_a, text_b = a_s, b_s
            missing = not a_s or not b_s
            score = _fuzzy_score(a_s, b_s) if not missing else 0.0
            matched = not missing and score >= float(field.get("threshold", 80.0))
        else:
            a_s, b_s = _norm(raw_a), _norm(raw_b)
            text_a, text_b = a_s, b_s
            missing = not a_s or not b_s
            matched = not missing and a_s.upper() == b_s.upper()
            score = 100.0 if matched else 0.0

        values_a.append(f"{label}={text_a or 'THIẾU'}")
        values_b.append(f"{label}={text_b or 'THIẾU'}")
        scores.append(score)
        if missing:
            missing_fields.append(label)
            details.append(f"{label}: thiếu")
        elif matched:
            details.append(f"{label}: khớp")
        else:
            failed_fields.append(label)
            details.append(f"{label}: lệch ({text_a} ≠ {text_b})")

    if missing_fields:
        status = "THIẾU"
    elif failed_fields:
        status = "FAIL"
    else:
        status = "PASS"
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    similarity = "100%" if avg_score == 100.0 else f"{avg_score}%"
    evidence = f"{evidence_title} — " + "; ".join(details)
    if status == "PASS":
        action = "Tất cả trường khớp."
    elif missing_fields:
        action = "Bổ sung dữ liệu còn thiếu: " + ", ".join(missing_fields) + "."
    else:
        action = (
            "Sai lệch các trường: "
            + ", ".join(failed_fields)
            + "; rà soát theo nguồn gốc."
        )
    cause = (
        ""
        if status == "PASS"
        else (
            f"Thiếu dữ liệu: {', '.join(missing_fields)}."
            if missing_fields
            else f"Giá trị không khớp: {', '.join(failed_fields)}."
        )
    )
    fix = (
        ""
        if status == "PASS"
        else f"Đối chiếu bản gốc và điều chỉnh theo {source_truth}."
    )
    return _make_check(
        cid,
        status,
        " | ".join(values_a),
        " | ".join(values_b),
        similarity,
        evidence,
        action,
        cause,
        fix,
        source_truth,
        risk,
    )


def _build_partner_p1_prep_checks(
    partner_id: str,
    docs_by_type: dict[str, dict[str, Any]],
    source_of_truth: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build P1 preparation checks (1.1 Đủ bộ chứng từ, 1.2 SoT, 1.3 Parser status)."""
    required_keys = [
        d["key"]
        for d in get_partner_doc_types(partner_id)
        if d.get("required") == "true"
    ]
    missing = [k for k in required_keys if k not in docs_by_type]
    present = [k for k in required_keys if k not in missing]
    total_req = len(required_keys) or 1
    c1 = _make_check(
        "1.1",
        "PASS" if not missing else "THIẾU",
        f"{len(present)}/{len(required_keys)} loại",
        f"Thiếu: {', '.join(missing)}" if missing else "Đủ bộ chứng từ chính",
        f"{round(len(present) / total_req * 100)}%",
        "Danh sách file đã nạp",
        "Đủ bộ chứng từ."
        if not missing
        else f"Bổ sung file còn thiếu: {', '.join(missing)}",
        source_truth="Bộ chứng từ đầu vào",
        risk="Cao" if missing else "Thấp",
    )
    sot_desc = (
        f"PO={source_of_truth.get('po', 'po_customer')}, "
        f"Contract={source_of_truth.get('contract', 'contract_word')}"
    )
    c2 = _make_check(
        "1.2",
        "PASS",
        sot_desc,
        sot_desc,
        "100%",
        "Cấu hình Source of Truth",
        "Đã xác định nguồn gốc mặc định: PO khách & Contract.",
        source_truth="Cấu hình phiên Audit",
        risk="Thấp",
    )
    fallback_docs = [
        f"{source.get('filename')} ({source.get('parse_status')})"
        for doc in docs_by_type.values()
        for source in doc.get("documents", [doc])
        if source.get("parse_status") != "OK"
    ]
    file_count = sum(
        len(doc.get("filenames", [doc.get("filename", "")]))
        for doc in docs_by_type.values()
    )
    c3 = _make_check(
        "1.3",
        "THIẾU" if fallback_docs else "PASS",
        f"{file_count} file",
        f"Cần kiểm tra: {', '.join(fallback_docs)}"
        if fallback_docs
        else "Tất cả parse OK",
        f"{round((file_count - len(fallback_docs)) / file_count * 100)}%"
        if file_count
        else "0%",
        "Trạng thái parser từng file",
        "Mở chi tiết file và xác thực thủ công/OCR các trường chưa trích xuất được."
        if fallback_docs
        else "Tất cả file đọc thành công.",
        source_truth="PO khách / Contract",
        risk="Trung bình" if fallback_docs else "Thấp",
    )
    return [c1, c2, c3]


def _run_partner_phase(
    partner_id: str,
    phase_num: int,
    docs_by_type: dict[str, dict[str, Any]],
    threshold: float,
    source_of_truth: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    checks: list[dict[str, Any]] = []
    source_map: dict[str, tuple[list[str], list[str], str, str]] = {}
    sot = source_of_truth or {}

    if phase_num == 1:
        contract, contract_files, invoice, invoice_files = _resolve_fixed_pair(
            docs_by_type, "contract_word", "commercial_invoice"
        )
        checks.extend(_build_partner_p1_prep_checks(partner_id, docs_by_type, sot))
        doc_no_evidence = (
            "Contract ↔ Commercial Invoice (DOC NO)"
            if partner_id == "loblaw"
            else "Contract ↔ Commercial Invoice (Số chứng từ / Invoice)"
        )
        checks.append(
            _check_exact(
                "1.4",
                contract.get("invoice_no") or contract.get("contract_no"),
                invoice.get("invoice_no") or invoice.get("contract_no"),
                doc_no_evidence,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "1.5",
                _compose_join(
                    [contract.get("seller_name"), contract.get("buyer_name")]
                ),
                _compose_join(
                    [invoice.get("seller_name"), invoice.get("buyer_name")]
                ),
                "Contract ↔ Commercial Invoice (Người bán & Người mua)",
                threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "1.6",
                contract.get("shipper") or contract.get("seller_name"),
                invoice.get("shipper") or invoice.get("seller_name"),
                "Contract ↔ Commercial Invoice (Shipper)",
                threshold,
                "Contract",
            )
        )
        if partner_id in ("dan_d_food", "loblaw"):
            checks.append(
                _check_fuzzy(
                    "1.7",
                    contract.get("consignee") or contract.get("buyer_name"),
                    invoice.get("consignee") or invoice.get("buyer_name"),
                    "Contract ↔ Commercial Invoice (Consignee)",
                    threshold,
                    "Contract",
                )
            )
        if partner_id == "loblaw":
            checks.append(
                _check_fuzzy(
                    "1.8",
                    contract.get("commodity_name"),
                    invoice.get("commodity_name"),
                    "Contract ↔ Commercial Invoice (Tên hàng)",
                    threshold,
                    "Contract",
                )
            )
        for chk in checks:
            source_map[chk["id"]] = (
                contract_files,
                invoice_files,
                "contract_word",
                "commercial_invoice",
            )

    elif partner_id == "dollarama":
        if phase_num == 2:
            contract, contract_files, excel_pack, excel_files = _resolve_fixed_pair(
                docs_by_type, "contract_word", "excel_inv_pl"
            )
            checks.append(
                _check_fuzzy(
                    "2.1",
                    contract.get("buyer_name") or contract.get("consignee"),
                    excel_pack.get("applicant")
                    or excel_pack.get("consignee")
                    or excel_pack.get("buyer_name"),
                    "Contract Buyer ↔ Excel Packing List/Inv (Applicant)",
                    threshold,
                    "Contract / Excel Packing List",
                )
            )
            checks.append(
                _check_fuzzy(
                    "2.2",
                    contract.get("commodity_name"),
                    excel_pack.get("commodity_name"),
                    "Contract ↔ Excel Packing List/Inv (Tên hàng)",
                    threshold,
                    "Contract",
                )
            )
            checks.append(
                _check_exact(
                    "2.3",
                    _compose_labeled(
                        [
                            ("Qty", _fmt_num(contract.get("quantity_cases"))),
                            ("Total", _fmt_num(contract.get("total_amount"))),
                        ]
                    ),
                    _compose_labeled(
                        [
                            ("Qty", _fmt_num(excel_pack.get("quantity_cases"))),
                            ("Total", _fmt_num(excel_pack.get("total_amount"))),
                        ]
                    ),
                    "Contract ↔ Excel Packing List/Inv (Số lượng & Tổng tiền)",
                    "Contract / Excel",
                )
            )
            checks.append(
                _check_weight_totals(
                    "2.4",
                    [
                        (
                            "N.W.",
                            [
                                ("Contract", contract.get("net_weight_kg")),
                                ("Excel/PKL", excel_pack.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("Contract", contract.get("gross_weight_kg")),
                                ("Excel/PKL", excel_pack.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Contract ↔ Excel Packing List/Inv (Tổng N.W. & G.W.)",
                    "Contract / Excel",
                    "Cao",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    contract_files,
                    excel_files,
                    "contract_word",
                    "excel_inv_pl",
                )

        elif phase_num == 3:
            excel_pack, excel_files = _resolve_fixed_doc(docs_by_type, "excel_inv_pl")
            po, po_files = _resolve_matching_doc(
                docs_by_type,
                "po_customer",
                excel_pack,
                exclude_filenames=set(excel_files),
            )
            checks.append(
                _check_group(
                    "3.1",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(po),
                            "b": _po_number_set(excel_pack),
                            "mode": "set",
                        }
                    ],
                    "SO/PO ↔ Excel Packing List/Inv (PO# 2 chiều)",
                    "SO / PO / Excel",
                )
            )
            source_map["3.1"] = (po_files, excel_files, "po_customer", "excel_inv_pl")

        elif phase_num == 4:
            invoice, invoice_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "commercial_invoice", "bol"
            )
            checks.append(
                _check_fuzzy(
                    "4.1",
                    _compose_pair(
                        invoice.get("port_of_loading"),
                        invoice.get("port_of_discharge"),
                        "->",
                    ),
                    _compose_pair(
                        bol.get("port_of_loading"),
                        bol.get("port_of_discharge"),
                        "->",
                    ),
                    "Commercial Invoice ↔ BOL (Cảng xếp & Cảng dỡ)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            checks.append(
                _check_fuzzy(
                    "4.2",
                    invoice.get("vessel_name"),
                    bol.get("vessel_name"),
                    "Commercial Invoice ↔ BOL (Tên tàu)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    invoice_files,
                    bol_files,
                    "commercial_invoice",
                    "bol",
                )

        elif phase_num == 5:
            packing, packing_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "packing_list", "bol"
            )
            checks.append(
                _check_container_seal(
                    "5.1",
                    packing,
                    bol,
                    "Packing List ↔ BOL (Container & Seal)",
                    "BOL",
                )
            )
            checks.append(
                _check_exact(
                    "5.2",
                    _compose_labeled(
                        [
                            ("Qty", packing.get("quantity_cases")),
                            ("G.W.", packing.get("gross_weight_kg")),
                        ]
                    ),
                    _compose_labeled(
                        [
                            ("Qty", bol.get("quantity_cases")),
                            ("G.W.", bol.get("gross_weight_kg")),
                        ]
                    ),
                    "Packing List ↔ BOL (Số thùng & G.W.)",
                    "Packing List",
                    "Cao",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    packing_files,
                    bol_files,
                    "packing_list",
                    "bol",
                )

        elif phase_num == 6:
            excel_pack, excel_files, packing, packing_files = _resolve_fixed_pair(
                docs_by_type, "excel_inv_pl", "packing_list"
            )
            checks.append(
                _check_weight_totals(
                    "6.1",
                    [
                        (
                            "Qty",
                            [
                                ("Excel/PKL", excel_pack.get("quantity_cases")),
                                ("Packing List", packing.get("quantity_cases")),
                            ],
                        ),
                        (
                            "N.W.",
                            [
                                ("Excel/PKL", excel_pack.get("net_weight_kg")),
                                ("Packing List", packing.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("Excel/PKL", excel_pack.get("gross_weight_kg")),
                                ("Packing List", packing.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Excel Packing List ↔ Packing List (Qty & N.W./G.W.)",
                    "Excel Packing List / Packing List",
                    "Cao",
                )
            )
            source_map["6.1"] = (
                excel_files,
                packing_files,
                "excel_inv_pl",
                "packing_list",
            )

        elif phase_num == 7:
            coa, coa_files, lot_list, lot_files = _resolve_fixed_pair(
                docs_by_type, "coa", "co_lot_list"
            )
            checks.append(
                _check_exact(
                    "7.1",
                    _compose_labeled(
                        [
                            ("INV", coa.get("invoice_no")),
                            ("CNTR", coa.get("container_no")),
                        ]
                    ),
                    _compose_labeled(
                        [
                            ("INV", lot_list.get("invoice_no")),
                            ("CNTR", lot_list.get("container_no")),
                        ]
                    ),
                    "COA ↔ Lot Code List (Invoice & Container)",
                    "Lot Code List / COA",
                )
            )
            checks.append(
                _check_exact(
                    "7.2",
                    coa.get("coa_result") or "",
                    "Pass",
                    "COA (Kết quả phân tích cảm quan / an toàn)",
                    "COA",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    coa_files,
                    lot_files,
                    "coa",
                    "co_lot_list",
                )

        elif phase_num == 8:
            co, co_files, invoice, invoice_files = _resolve_fixed_pair(
                docs_by_type, "co", "commercial_invoice"
            )
            checks.append(
                _check_fuzzy(
                    "8.1",
                    _compose_join(
                        [co.get("seller_name"), co.get("buyer_name")]
                    ),
                    _compose_join(
                        [invoice.get("seller_name"), invoice.get("buyer_name")]
                    ),
                    "CO CPTPP ↔ Commercial Invoice (Exporter & Importer)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            checks.append(
                _check_exact(
                    "8.2",
                    co.get("invoice_no"),
                    invoice.get("invoice_no"),
                    "CO CPTPP ↔ Commercial Invoice (Số Invoice)",
                    "Commercial Invoice",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    co_files,
                    invoice_files,
                    "co",
                    "commercial_invoice",
                )

    elif partner_id == "dan_d_food":
        if phase_num == 2:
            contract, contract_files, excel_pack, excel_files = _resolve_fixed_pair(
                docs_by_type, "contract_word", "excel_inv_pl"
            )
            checks.append(
                _check_fuzzy(
                    "2.1",
                    contract.get("commodity_name"),
                    excel_pack.get("commodity_name"),
                    "Contract ↔ Excel P Inv (Tên hàng)",
                    threshold,
                    "Contract",
                )
            )
            checks.append(
                _check_exact(
                    "2.2",
                    _compose_labeled([("Qty", _fmt_num(contract.get("quantity_cases")))]),
                    _compose_labeled(
                        [("Qty", _fmt_num(excel_pack.get("quantity_cases")))]
                    ),
                    "Contract ↔ Excel P Inv (Số lượng)",
                    "Contract / Excel P Inv",
                )
            )
            checks.append(
                _check_weight_totals(
                    "2.3",
                    [
                        (
                            "N.W.",
                            [
                                ("Contract", contract.get("net_weight_kg")),
                                ("P Inv", excel_pack.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("Contract", contract.get("gross_weight_kg")),
                                ("P Inv", excel_pack.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Contract ↔ Excel P Inv (Tổng N.W. & G.W.)",
                    "Contract / P Inv",
                    "Cao",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    contract_files,
                    excel_files,
                    "contract_word",
                    "excel_inv_pl",
                )

        elif phase_num == 3:
            contract, contract_files = _resolve_fixed_doc(
                docs_by_type, "contract_word"
            )
            po, po_files = _resolve_matching_doc(
                docs_by_type,
                "po_customer",
                contract,
                exclude_filenames=set(contract_files),
            )
            checks.append(
                _check_group(
                    "3.1",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(po),
                            "b": _po_number_set(contract),
                            "mode": "set",
                        }
                    ],
                    "PO ↔ Contract (PO# 2 chiều)",
                    "PO / Contract",
                )
            )
            source_map["3.1"] = (
                po_files,
                contract_files,
                "po_customer",
                "contract_word",
            )

        elif phase_num == 4:
            invoice, invoice_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "commercial_invoice", "bol"
            )
            checks.append(
                _check_fuzzy(
                    "4.1",
                    _compose_pair(
                        invoice.get("port_of_loading"),
                        invoice.get("port_of_discharge"),
                        "->",
                    ),
                    _compose_pair(
                        bol.get("port_of_loading"),
                        bol.get("port_of_discharge"),
                        "->",
                    ),
                    "Commercial Invoice ↔ Telex HBL (Cảng xếp & Cảng dỡ)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            checks.append(
                _check_fuzzy(
                    "4.2",
                    invoice.get("vessel_name") or invoice.get("means_of_transport"),
                    bol.get("vessel_name") or bol.get("means_of_transport"),
                    "Commercial Invoice ↔ Telex HBL (Tên tàu / MoT)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    invoice_files,
                    bol_files,
                    "commercial_invoice",
                    "bol",
                )

        elif phase_num == 5:
            packing, packing_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "packing_list", "bol"
            )
            checks.append(
                _check_container_seal(
                    "5.1",
                    packing,
                    bol,
                    "Packing List ↔ Telex HBL (Container & Seal)",
                    "Telex HBL",
                )
            )
            checks.append(
                _check_exact(
                    "5.2",
                    _compose_labeled(
                        [
                            ("Qty", packing.get("quantity_cases")),
                            ("G.W.", packing.get("gross_weight_kg")),
                        ]
                    ),
                    _compose_labeled(
                        [
                            ("Qty", bol.get("quantity_cases")),
                            ("G.W.", bol.get("gross_weight_kg")),
                        ]
                    ),
                    "Packing List ↔ Telex HBL (Số thùng & G.W.)",
                    "Packing List",
                    "Cao",
                )
            )
            checks.append(
                _check_group(
                    "5.3",
                    [
                        {
                            "label": "Seal No",
                            "a": packing.get("seal_no"),
                            "b": bol.get("seal_no"),
                            "mode": "token_set",
                        },
                        {
                            "label": "PO Number",
                            "a": _po_number_set(packing),
                            "b": _po_number_set(bol),
                            "mode": "set",
                        },
                        {
                            "label": "Ocean Vessel",
                            "a": packing.get("vessel_name")
                            or packing.get("means_of_transport"),
                            "b": bol.get("vessel_name")
                            or bol.get("means_of_transport"),
                            "mode": "exact",
                        },
                        {
                            "label": "Quantity",
                            "a": packing.get("quantity_cases"),
                            "b": bol.get("quantity_cases"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                    ],
                    "Packing List ↔ Telex HBL (Seal No, PO Number, Ocean Vessel, Quantity)",
                    "Packing List / Telex HBL",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    packing_files,
                    bol_files,
                    "packing_list",
                    "bol",
                )

        elif phase_num == 6:
            excel_pack, excel_files, packing, packing_files = _resolve_fixed_pair(
                docs_by_type, "excel_inv_pl", "packing_list"
            )
            checks.append(
                _check_weight_totals(
                    "6.1",
                    [
                        (
                            "Qty",
                            [
                                ("P Inv", excel_pack.get("quantity_cases")),
                                ("Packing List", packing.get("quantity_cases")),
                            ],
                        ),
                        (
                            "N.W.",
                            [
                                ("P Inv", excel_pack.get("net_weight_kg")),
                                ("Packing List", packing.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("P Inv", excel_pack.get("gross_weight_kg")),
                                ("Packing List", packing.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Excel P Inv ↔ Packing List (Qty & N.W./G.W.)",
                    "Excel P Inv / Packing List",
                    "Cao",
                )
            )
            source_map["6.1"] = (
                excel_files,
                packing_files,
                "excel_inv_pl",
                "packing_list",
            )

        elif phase_num == 7:
            co, co_files, invoice, invoice_files = _resolve_fixed_pair(
                docs_by_type, "co", "commercial_invoice"
            )
            checks.append(
                _check_fuzzy(
                    "7.1",
                    _compose_join(
                        [co.get("seller_name"), co.get("buyer_name")]
                    ),
                    _compose_join(
                        [invoice.get("seller_name"), invoice.get("buyer_name")]
                    ),
                    "CO CPTPP ↔ Commercial Invoice (Exporter & Importer)",
                    threshold,
                    "Commercial Invoice",
                )
            )
            checks.append(
                _check_exact(
                    "7.2",
                    co.get("invoice_no"),
                    invoice.get("invoice_no"),
                    "CO CPTPP ↔ Commercial Invoice (Số Invoice)",
                    "Commercial Invoice",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    co_files,
                    invoice_files,
                    "co",
                    "commercial_invoice",
                )

    elif partner_id == "loblaw":
        if phase_num == 2:
            contract, contract_files, excel_pack, excel_files = _resolve_fixed_pair(
                docs_by_type, "contract_word", "excel_inv_pl"
            )
            checks.append(
                _check_group(
                    "2.1",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(contract),
                            "b": _po_number_set(excel_pack),
                            "mode": "set",
                        }
                    ],
                    "Contract ↔ Excel P Inv (PO# 2 chiều)",
                    "Contract / Excel P Inv",
                )
            )
            checks.append(
                _check_exact(
                    "2.2",
                    _compose_labeled(
                        [
                            ("Qty", _fmt_num(contract.get("quantity_cases"))),
                            ("Total", _fmt_num(contract.get("total_amount"))),
                        ]
                    ),
                    _compose_labeled(
                        [
                            ("Qty", _fmt_num(excel_pack.get("quantity_cases"))),
                            ("Total", _fmt_num(excel_pack.get("total_amount"))),
                        ]
                    ),
                    "Contract ↔ Excel P Inv (Số lượng & Tổng tiền)",
                    "Contract / Excel P Inv",
                )
            )
            checks.append(
                _check_weight_totals(
                    "2.3",
                    [
                        (
                            "N.W.",
                            [
                                ("Contract", contract.get("net_weight_kg")),
                                ("P Inv", excel_pack.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("Contract", contract.get("gross_weight_kg")),
                                ("P Inv", excel_pack.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Contract ↔ Excel P Inv (Tổng N.W. & G.W.)",
                    "Contract / Excel P Inv",
                    "Cao",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    contract_files,
                    excel_files,
                    "contract_word",
                    "excel_inv_pl",
                )

        elif phase_num == 3:
            excel_pack, excel_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "excel_inv_pl", "bol"
            )
            checks.append(
                _check_group(
                    "3.1",
                    [
                        {
                            "label": "Cảng xếp",
                            "a": excel_pack.get("port_of_loading"),
                            "b": bol.get("port_of_loading"),
                            "mode": "fuzzy",
                            "threshold": threshold,
                        },
                        {
                            "label": "Cảng dỡ",
                            "a": excel_pack.get("port_of_discharge"),
                            "b": bol.get("port_of_discharge"),
                            "mode": "fuzzy",
                            "threshold": threshold,
                        },
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(excel_pack),
                            "b": _po_number_set(bol),
                            "mode": "set",
                        },
                        {
                            "label": "Means of Transport",
                            "a": excel_pack.get("means_of_transport")
                            or excel_pack.get("vessel_name"),
                            "b": bol.get("means_of_transport")
                            or bol.get("vessel_name"),
                            "mode": "exact",
                        },
                        {
                            "label": "Gross Weight",
                            "a": excel_pack.get("gross_weight_kg"),
                            "b": bol.get("gross_weight_kg"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "ETD ↔ Onboard",
                            "a": excel_pack.get("etd"),
                            "b": bol.get("on_board_date") or bol.get("departure_date"),
                            "mode": "date",
                        },
                    ],
                    "Excel P Inv ↔ FCR (Cảng xếp/dỡ, PO# 2 chiều, Means of Transport, Gross Weight, ETD ↔ Onboard)",
                    "Excel P Inv / FCR",
                )
            )
            source_map["3.1"] = (excel_files, bol_files, "excel_inv_pl", "bol")

        elif phase_num == 4:
            packing, packing_files, bol, bol_files = _resolve_fixed_pair(
                docs_by_type, "packing_list", "bol"
            )
            checks.append(
                _check_container_seal(
                    "4.1",
                    packing,
                    bol,
                    "Packing List ↔ FCR (Container & Seal)",
                    "FCR",
                )
            )
            checks.append(
                _check_group(
                    "4.2",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(packing),
                            "b": _po_number_set(bol),
                            "mode": "set",
                        },
                        {
                            "label": "Qty",
                            "a": packing.get("quantity_cases"),
                            "b": bol.get("quantity_cases"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "Gross Weight",
                            "a": packing.get("gross_weight_kg"),
                            "b": bol.get("gross_weight_kg"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "Means of Transport",
                            "a": packing.get("means_of_transport")
                            or packing.get("vessel_name"),
                            "b": bol.get("means_of_transport")
                            or bol.get("vessel_name"),
                            "mode": "exact",
                        },
                        {
                            "label": "ETD ↔ Onboard",
                            "a": packing.get("etd"),
                            "b": bol.get("on_board_date") or bol.get("departure_date"),
                            "mode": "date",
                        },
                    ],
                    "Packing List ↔ FCR (PO# 2 chiều, Qty, Gross Weight, Means of Transport, ETD ↔ Onboard)",
                    "Packing List / FCR",
                )
            )
            for chk in checks:
                source_map[chk["id"]] = (
                    packing_files,
                    bol_files,
                    "packing_list",
                    "bol",
                )

        elif phase_num == 5:
            contract, contract_files, packing, packing_files = _resolve_fixed_pair(
                docs_by_type, "contract_word", "packing_list"
            )
            checks.append(
                _check_weight_totals(
                    "5.1",
                    [
                        (
                            "Qty",
                            [
                                ("Contract", contract.get("quantity_cases")),
                                ("Packing List", packing.get("quantity_cases")),
                            ],
                        ),
                        (
                            "N.W.",
                            [
                                ("Contract", contract.get("net_weight_kg")),
                                ("Packing List", packing.get("net_weight_kg")),
                            ],
                        ),
                        (
                            "G.W.",
                            [
                                ("Contract", contract.get("gross_weight_kg")),
                                ("Packing List", packing.get("gross_weight_kg")),
                            ],
                        ),
                    ],
                    "Contract ↔ Packing List (Qty & Tổng N.W. & G.W.)",
                    "Contract / Packing List",
                    "Cao",
                )
            )
            source_map["5.1"] = (
                contract_files,
                packing_files,
                "contract_word",
                "packing_list",
            )

    _attach_sources(checks, source_map)

    pass_c = sum(1 for c in checks if c["status"] == "PASS")
    fail_c = sum(1 for c in checks if c["status"] == "FAIL")
    miss_c = sum(1 for c in checks if c["status"] == "THIẾU")
    summary = f"Hoàn thành P{phase_num}: {pass_c} PASS, {fail_c} FAIL, {miss_c} THIẾU."
    return checks, summary


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
