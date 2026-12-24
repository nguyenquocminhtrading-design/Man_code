"""Export document audit engine."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from rapidfuzz import fuzz

from parsers.models import DOC_TYPES
from partner_profiles import get_partner_active_phase_nums, get_partner_profile

PHASE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "num": 1,
        "name": "P1: Chuẩn bị & nguồn gốc",
        "desc": "Gom đủ bộ chứng từ, xác định Source of Truth và Container/Seal",
    },
    {
        "num": 2,
        "name": "P2: Contract ↔ Excel Invoice-PL",
        "desc": "Thông tin shipper, consignee và dòng hàng",
    },
    {
        "num": 3,
        "name": "P3: Cảng, lộ trình & IPO",
        "desc": "Đối chiếu cảng, lộ trình và mã IPO",
    },
    {
        "num": 4,
        "name": "P4: Report ↔ Shelf Life",
        "desc": "Đối chiếu MFG và số thùng của Report với Shelf Life",
    },
    {
        "num": 5,
        "name": "P5: IPO PDF / Contract ↔ Phyto",
        "desc": "Đối chiếu tên hàng từ IPO PDF và N.W./G.W. từ Contract workbook",
    },
    {"num": 6, "name": "P6: CO ↔ BOL", "desc": "Đối chiếu ngày đi, cảng dỡ và tàu"},
    {"num": 7, "name": "P7: CO ↔ Contract", "desc": "Đối chiếu cảng/lộ trình"},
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


def _num_similarity(a: float | None, b: float | None) -> float:
    if a is None or b is None:
        return 0.0
    if a == b:
        return 100.0
    denom = max(abs(a), abs(b))
    if denom == 0:
        return 100.0
    return round(max(0.0, (1.0 - abs(a - b) / denom) * 100.0), 1)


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
    ok = score >= threshold
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        a_s,
        b_s,
        f"{score}%",
        evidence,
        f"Đạt ngưỡng fuzzy ≥{int(threshold)}%."
        if ok
        else f"Độ giống {score}% < {int(threshold)}%, cần rà soát.",
        ""
        if ok
        else f"Cách viết/mô tả khác biệt vượt ngưỡng cho phép ({score}% < {int(threshold)}%).",
        "" if ok else f"Chuẩn hóa văn bản theo {source_truth}.",
        source_truth,
        risk,
    )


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
        )
    phase_num = {1: 0, 2: 2, 3: 3, 4: 6, 5: 7, 6: 7, 7: 7}.get(phase_num, phase_num)
    po = docs_by_type.get("po_customer", {}).get("extracted", {})
    excel = docs_by_type.get("excel_inv_pl", {}).get("extracted", {})
    contract = docs_by_type.get("contract_word", {}).get("extracted", {}) or excel
    inv = docs_by_type.get("commercial_invoice", {}).get("extracted", {})
    phyto = docs_by_type.get("phyto", {}).get("extracted", {})
    co = docs_by_type.get("co", {}).get("extracted", {})
    bol = docs_by_type.get("bol", {}).get("extracted", {})
    doc_rep = docs_by_type.get("doc_report", {}).get("extracted", {})
    lot_documents = docs_by_type.get("co_lot_list", {}).get("documents", [])
    shelf_life_documents = [
        document
        for document in lot_documents
        if "shelf life" in document.get("filename", "").lower()
    ]
    lot_list = (
        shelf_life_documents[0].get("extracted", {}) if shelf_life_documents else {}
    )

    # Fallback helper when Contract Word is missing but the workbook contains contract data.
    if not contract.get("contract_no"):
        contract = _fill_missing_values(contract, excel)

    checks: list[dict[str, Any]] = []

    if phase_num == 0:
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
                f"Thiếu: {', '.join(missing)}" if missing else "Đủ bộ 7 bước chính",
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
        commercial_invoice = docs_by_type.get("commercial_invoice", {}).get(
            "extracted", {}
        )
        bol = docs_by_type.get("bol", {}).get("extracted", {})
        checks.append(
            _check_exact(
                "1.4",
                f"CNTR={commercial_invoice.get('container_no', '')}, SEAL={commercial_invoice.get('seal_no', '')}",
                f"CNTR={bol.get('container_no', '')}, SEAL={bol.get('seal_no', '')}",
                "Commercial Invoice ↔ BOL (Container & Seal)",
                "Commercial Invoice",
                "Cao",
            )
        )

    elif phase_num == 1:
        c_no = contract.get("contract_no") or excel.get("contract_no")
        p_no = po.get("po_no")
        checks.append(
            _check_exact("1.1", p_no, c_no, "PO Number ↔ Contract No.", "PO khách")
        )
        # 1.2 Contract vs CO / Phyto
        other_no = co.get("contract_no") or phyto.get("contract_no")
        checks.append(
            _check_exact(
                "1.2",
                c_no,
                other_no,
                "Contract ↔ CO / Phyto (Số hiệu chứng từ)",
                "Contract",
            )
        )
        # 1.3 Month/Year match
        cm, cy = _extract_month_year(
            contract.get("contract_date") or excel.get("contract_date", "")
        )
        pm, py = _extract_month_year(po.get("po_date", ""))
        c_my = f"{cm}/{cy}" if cm else ""
        p_my = f"{pm}/{py}" if pm else ""
        checks.append(
            _check_exact(
                "1.3", p_my, c_my, "PO Date ↔ Contract Date (tháng/năm)", "PO khách"
            )
        )
        # 1.4 Seller & Buyer fuzzy >=80% (PO ↔ Contract Report)
        checks.append(
            _check_fuzzy(
                "1.4",
                f"{po.get('seller_name', '')} | {po.get('buyer_name', '')}",
                f"{contract.get('seller_name', '') or excel.get('seller_name', '')} | {contract.get('buyer_name', '') or excel.get('buyer_name', '')}",
                "PO ↔ Contract (Seller & Buyer)",
                phase_fuzzy_threshold,
                "PO khách / Contract",
            )
        )
        # (Mục 1.5 trùng kiểm tra trọng lượng với Phase 4.4 và 5.3 nên được gộp về Phase 4 & 5)

    elif phase_num == 2:
        checks.append(
            _check_fuzzy(
                "2.1",
                contract.get("shipper") or contract.get("seller_name"),
                excel.get("shipper") or excel.get("seller_name"),
                "Contract ↔ Excel Invoice-PL (Shipper)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "2.2",
                contract.get("consignee") or contract.get("buyer_name"),
                excel.get("consignee") or excel.get("buyer_name"),
                "Contract ↔ Excel Invoice-PL (Consignee)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "2.3",
                contract.get("commodity_name"),
                excel.get("commodity_name"),
                "Contract ↔ Excel Pack-Inv 1 (Name of commodity)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        c_amt = _fmt_num(contract.get("total_amount"))
        e_amt = _fmt_num(excel.get("total_amount"))
        checks.append(
            _check_exact(
                "2.4",
                f"Qty={_fmt_num(contract.get('quantity_cases'))}, N.W.={_fmt_num(contract.get('net_weight_kg'))}, Price={_fmt_num(contract.get('unit_price'))}, Total={c_amt}",
                f"Qty={_fmt_num(excel.get('quantity_cases'))}, N.W.={_fmt_num(excel.get('net_weight_kg'))}, Price={_fmt_num(excel.get('unit_price'))}, Total={e_amt}",
                "Contract ↔ Excel Pack-Inv 1 (Quantity, N.W., Unit Price, Total Amount)",
                "Contract / Excel Invoice-PL",
            )
        )
        checks.append(
            _check_exact(
                "2.5",
                inv.get("invoice_date"),
                excel.get("invoice_date"),
                "Commercial Invoice ↔ Contract sheet TKX (Ngày phát hành)",
                "Commercial Invoice / Contract TKX",
            )
        )

    elif phase_num == 3:
        checks.append(
            _check_fuzzy(
                "3.1",
                f"{excel.get('port_of_loading', '')} -> {excel.get('destination', '')}",
                f"{bol.get('port_of_loading', '')} -> {bol.get('destination', '')}",
                "Contract/Excel ↔ BOL (Loading port & Destination)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "3.2",
                f"{excel.get('port_of_discharge', '')} / {excel.get('destination', '')}",
                f"{bol.get('port_of_discharge', '')} / {bol.get('place_of_delivery', '')}",
                "BOL (Port of discharge & Place of delivery) ↔ Contract",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_fuzzy(
                "3.3",
                excel.get("port_of_discharge"),
                phyto.get("port_of_discharge"),
                "Contract/Excel ↔ Phyto (Port of discharge)",
                phase_fuzzy_threshold,
                "Contract",
            )
        )
        checks.append(
            _check_exact(
                "3.4",
                excel.get("po_no") or excel.get("contract_no"),
                po.get("po_no") or po.get("contract_no"),
                "Contract workbook ↔ IPO PDF (IPO Number)",
                "Contract workbook",
            )
        )

    elif phase_num == 4:
        invoice_a = excel.get("invoice_no", "")
        invoice_b = inv.get("invoice_no", "")
        if not inv.get("invoice_no"):
            checks.append(
                _make_check(
                    "4.1",
                    "THIẾU",
                    invoice_a,
                    "Không trích xuất được số invoice từ file Commercial Invoice.",
                    "0%",
                    "Excel Invoice-PL ↔ Commercial Invoice (Số invoice)",
                    "Mở bản gốc hoặc OCR file Commercial Invoice scan để xác nhận số invoice.",
                    "PDF không có text layer nên không có dữ liệu độc lập để đối chiếu.",
                    "Kiểm tra trực tiếp file Commercial Invoice; không dùng lại giá trị Excel làm bằng chứng.",
                    "Excel Invoice-PL",
                    "Cao",
                )
            )
        else:
            checks.append(
                _check_exact(
                    "4.1",
                    invoice_a,
                    invoice_b,
                    "Excel Invoice-PL ↔ Commercial Invoice (Số invoice)",
                    "Excel Invoice-PL",
                )
            )
        checks.append(
            _check_exact(
                "4.2",
                f"CNTR={bol.get('container_no', '')}, SEAL={bol.get('seal_no', '')}",
                f"CNTR={excel.get('container_no') or bol.get('container_no', '')}, SEAL={excel.get('seal_no') or bol.get('seal_no', '')}",
                "BOL ↔ Excel Invoice-PL (Container & Seal)",
                "BOL",
            )
        )
        # (Mục 4.3 trùng mô tả hàng với Phase 2.3 nên đã lược bỏ)
        quantity_a = excel.get("quantity_cases")
        net_a = excel.get("net_weight_kg")
        gross_a = excel.get("gross_weight_kg")
        quantity_b = bol.get("quantity_cases") or po.get("quantity_cases")
        net_b = bol.get("net_weight_kg") or po.get("net_weight_kg")
        gross_b = bol.get("gross_weight_kg") or po.get("gross_weight_kg")
        values_a = f"Qty={_fmt_num(quantity_a)}, N.W.={_fmt_num(net_a)}, G.W.={_fmt_num(gross_a)}"
        values_b = f"Qty={_fmt_num(quantity_b)}, N.W.={_fmt_num(net_b)}, G.W.={_fmt_num(gross_b)}"
        if any(
            value in (None, "")
            for value in (quantity_a, net_a, gross_a, quantity_b, net_b, gross_b)
        ):
            checks.append(
                _make_check(
                    "4.4",
                    "THIẾU",
                    values_a,
                    values_b,
                    "0%",
                    "Packing List ↔ BOL / PO (Quantity case, N.W., G.W.)",
                    "Bổ sung số lượng / N.W. / G.W. còn thiếu từ bản gốc.",
                    "Một trong các trường trọng lượng/số lượng chưa trích xuất được.",
                    "Kiểm tra trực tiếp Excel Invoice-PL và BOL / PO.",
                    "Excel Invoice-PL",
                    "Cao",
                )
            )
        else:
            checks.append(
                _check_exact(
                    "4.4",
                    values_a,
                    values_b,
                    "Packing List ↔ BOL / PO (Quantity case, N.W., G.W.)",
                    "Excel Invoice-PL",
                    "Cao",
                )
            )

    elif phase_num == 6:
        report_src = (
            doc_rep
            if (
                doc_rep.get("manufacture_date")
                or doc_rep.get("quantity_cases") is not None
            )
            else contract
        )
        if not lot_list and lot_documents:
            lot_list = lot_documents[0].get("extracted", {})

        lot_mfg = lot_list.get("manufacture_date", "")
        report_mfg = report_src.get("manufacture_date", "")
        if report_mfg and lot_mfg:
            checks.append(
                _check_exact(
                    "4.1",
                    f"MFG={report_mfg}",
                    f"MFG={lot_mfg}",
                    "Report ↔ Shelf Life (Manufacture Date)",
                    "Report / Shelf Life",
                )
            )
        elif report_mfg or lot_mfg:
            single_label = "Report" if report_mfg else "Shelf Life"
            single_mfg = report_mfg or lot_mfg
            checks.append(
                _make_check(
                    "4.1",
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
        else:
            checks.append(
                _make_check(
                    "4.1",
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

        report_quantity = report_src.get("quantity_cases")
        shelf_quantity = lot_list.get("quantity_cases")
        excel_quantity = excel.get("quantity_cases")
        if report_quantity is not None and shelf_quantity is not None:
            checks.append(
                _check_exact(
                    "4.2",
                    f"Qty={_fmt_num(report_quantity)}",
                    f"Qty={_fmt_num(shelf_quantity)}",
                    "Report ↔ Shelf Life (Số thùng)",
                    "Report / Shelf Life",
                )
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
                    "4.2",
                    f"Qty={_fmt_num(single_qty)}",
                    f"Qty={_fmt_num(excel_quantity)}",
                    f"{single_label} ↔ Excel Invoice-PL (Số thùng - chế độ 1 file)",
                    f"{single_label} / Excel Invoice-PL",
                )
            )
        else:
            checks.append(
                _make_check(
                    "4.2",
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

    elif phase_num == 7:
        if display_phase == 5:
            checks.append(
                _check_fuzzy(
                    "5.1",
                    po.get("commodity_name"),
                    phyto.get("phyto_item_name") or phyto.get("commodity_name"),
                    "IPO PDF ↔ Phyto mục 8 (Tên hàng)",
                    phase_fuzzy_threshold,
                    "IPO PDF",
                    "Trung bình",
                )
            )
            checks.append(
                _check_fuzzy(
                    "5.2",
                    f"N.W={_fmt_num(excel.get('net_weight_kg'))} | G.W={_fmt_num(excel.get('gross_weight_kg'))}",
                    f"N.W={phyto.get('phyto_net_weight', '')} | G.W={phyto.get('phyto_gross_weight', '')}",
                    "Contract workbook ↔ Phyto mục 8 (N.W. & G.W.)",
                    phase_fuzzy_threshold,
                    "Contract workbook",
                    "Trung bình",
                )
            )
        elif display_phase == 6:
            co_route = f"Dep={co.get('departure_date', '')}, POD={co.get('port_of_discharge', '')}, Vessel={co.get('vessel_name', '')}"
            bol_route = f"Dep={bol.get('departure_date', '')}, POD={bol.get('port_of_discharge', '')}, Vessel={bol.get('vessel_name', '')}"
            checks.append(
                _check_fuzzy(
                    "6.1",
                    co_route,
                    bol_route,
                    "CO mục 4.0 ↔ BOL (Ngày đi, cảng dỡ, tàu)",
                    phase_fuzzy_threshold,
                    "CO / BOL",
                    "Trung bình",
                )
            )
        else:
            checks.append(
                _check_fuzzy(
                    "7.1",
                    co.get("port_of_discharge"),
                    excel.get("destination") or excel.get("port_of_discharge"),
                    "CO mục 4.0 ↔ Contract workbook (Cảng/lộ trình)",
                    phase_fuzzy_threshold,
                    "CO / Contract workbook",
                    "Trung bình",
                )
            )

    source_types = {
        1: {
            "1.1": ("contract_word", "po_customer"),
            "1.2": ("contract_word", "po_customer"),
            "1.3": ("contract_word", "po_customer"),
            "1.4": ("commercial_invoice", "bol"),
        },
        2: {
            "2.1": ("contract_word", "excel_inv_pl"),
            "2.2": ("contract_word", "excel_inv_pl"),
            "2.3": ("contract_word", "excel_inv_pl"),
            "2.4": ("contract_word", "excel_inv_pl"),
            "2.5": ("commercial_invoice", "excel_inv_pl"),
        },
        3: {
            "3.1": ("contract_word", "bol"),
            "3.2": ("contract_word", "bol"),
            "3.3": ("contract_word", "phyto"),
            "3.4": ("excel_inv_pl", "po_customer"),
        },
        4: {
            "4.1": ("contract_word", "co_lot_list"),
            "4.2": ("contract_word", "co_lot_list"),
        },
        5: {"5.1": ("po_customer", "phyto"), "5.2": ("excel_inv_pl", "phyto")},
        6: {"6.1": ("co", "bol")},
        7: {"7.1": ("co", "excel_inv_pl")},
    }
    for check in checks:
        sources = source_types.get(display_phase, {}).get(check["id"])
        if sources:
            check["source_file_1"] = (
                _source_filename(docs_by_type, sources[0])
                if sources[0] in {item["key"] for item in DOC_TYPES}
                else sources[0]
            )
            check["source_file_2"] = (
                _source_filename(docs_by_type, sources[1])
                if sources[1] in {item["key"] for item in DOC_TYPES}
                else sources[1]
            )
            if display_phase == 4 and check["id"] in {"4.1", "4.2"}:
                check["source_file_2"] = (
                    "; ".join(
                        document.get("filename", "")
                        for document in shelf_life_documents
                    )
                    or "Thiếu file: Shelf Life"
                )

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
        day, month, year = (int(part) for part in match.groups())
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
        elif mode == "number":
            a_num = float(raw_a) if raw_a not in (None, "") else None
            b_num = float(raw_b) if raw_b not in (None, "") else None
            text_a = _fmt_num(a_num)
            text_b = _fmt_num(b_num)
            missing = a_num is None or b_num is None
            score = _num_similarity(a_num, b_num) if not missing else 0.0
            threshold = float(field.get("threshold", 100.0))
            matched = not missing and score >= threshold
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


def _run_partner_phase(
    partner_id: str,
    phase_num: int,
    docs_by_type: dict[str, dict[str, Any]],
    threshold: float,
) -> tuple[list[dict[str, Any]], str]:
    po = docs_by_type.get("po_customer", {}).get("extracted", {})
    excel = docs_by_type.get("excel_inv_pl", {}).get("extracted", {})
    contract = docs_by_type.get("contract_word", {}).get("extracted", {}) or excel
    inv = docs_by_type.get("commercial_invoice", {}).get("extracted", {})
    pkl = docs_by_type.get("packing_list", {}).get("extracted", {})
    co = docs_by_type.get("co", {}).get("extracted", {})
    bol = docs_by_type.get("bol", {}).get("extracted", {})
    coa = docs_by_type.get("coa", {}).get("extracted", {})
    lot_list = docs_by_type.get("co_lot_list", {}).get("extracted", {})

    if not contract.get("contract_no"):
        contract = _fill_missing_values(contract, excel)
    inv_or_excel = _fill_missing_values(inv, excel)
    pkl_or_excel = _fill_missing_values(pkl, excel)

    checks: list[dict[str, Any]] = []
    source_map: dict[str, tuple[str, str]] = {}

    if phase_num == 1:
        if partner_id == "loblaw":
            checks.append(
                _check_group(
                    "1.1",
                    [
                        {
                            "label": "DOC NO",
                            "a": contract.get("invoice_no")
                            or contract.get("contract_no"),
                            "b": inv_or_excel.get("invoice_no")
                            or excel.get("contract_no"),
                            "mode": "exact",
                        },
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(contract),
                            "b": _po_number_set(excel, inv),
                            "mode": "set",
                        },
                    ],
                    "Contract ↔ Invoice/P Inv (Số chứng từ & PO# 2 chiều)",
                    "Contract / Invoice / P Inv",
                )
            )
            source_map["1.1"] = (
                "contract_word",
                "commercial_invoice" if inv else "excel_inv_pl",
            )
        else:
            checks.append(
                _check_exact(
                    "1.1",
                    contract.get("invoice_no") or contract.get("contract_no"),
                    inv_or_excel.get("invoice_no") or excel.get("contract_no"),
                    "Contract ↔ Invoice / P Inv (Số chứng từ / Invoice)",
                    "Contract",
                )
            )
            source_map["1.1"] = (
                "contract_word",
                "commercial_invoice" if inv else "excel_inv_pl",
            )

            if partner_id != "dollarama":
                po_a = contract.get("po_no") or excel.get("po_no")
                po_b = po.get("po_no") or inv_or_excel.get("po_no") or bol.get("po_no")
                if po_a or po_b:
                    checks.append(
                        _check_fuzzy(
                            "1.2",
                            po_a,
                            po_b,
                            "Contract / Excel ↔ PO / Invoice (Số PO / SO)",
                            threshold,
                            "Contract / PO",
                        )
                    )
                    source_map["1.2"] = (
                        "contract_word",
                        "po_customer" if po else "commercial_invoice",
                    )

        checks.append(
            _check_fuzzy(
                "1.3",
                f"{contract.get('seller_name', '')} | {contract.get('buyer_name', '')}",
                f"{inv_or_excel.get('seller_name', '')} | {inv_or_excel.get('buyer_name', '')}",
                "Contract ↔ Invoice (Người bán & Người mua)",
                threshold,
                "Contract",
            )
        )
        source_map["1.3"] = (
            "contract_word",
            "commercial_invoice" if inv else "excel_inv_pl",
        )

    elif phase_num == 2:
        checks.append(
            _check_fuzzy(
                "2.1",
                contract.get("shipper") or contract.get("seller_name"),
                inv_or_excel.get("shipper") or inv_or_excel.get("seller_name"),
                "Contract ↔ Invoice / P Inv (Shipper)",
                threshold,
                "Contract",
            )
        )
        if partner_id == "dollarama":
            checks.append(
                _check_fuzzy(
                    "2.2",
                    contract.get("buyer_name") or contract.get("consignee"),
                    pkl.get("applicant")
                    or excel.get("applicant")
                    or pkl_or_excel.get("applicant")
                    or pkl_or_excel.get("consignee")
                    or pkl_or_excel.get("buyer_name"),
                    "Contract Buyer ↔ Applicant (PKG List)",
                    threshold,
                    "Contract / PKG List",
                )
            )
        else:
            checks.append(
                _check_fuzzy(
                    "2.2",
                    contract.get("consignee") or contract.get("buyer_name"),
                    inv_or_excel.get("consignee") or inv_or_excel.get("buyer_name"),
                    "Contract ↔ Invoice / P Inv (Consignee / Applicant)",
                    threshold,
                    "Contract",
                )
            )
        checks.append(
            _check_fuzzy(
                "2.3",
                contract.get("commodity_name"),
                inv_or_excel.get("commodity_name")
                or pkl_or_excel.get("commodity_name"),
                "Contract ↔ Invoice / PKL (Tên hàng)",
                threshold,
                "Contract",
            )
        )
        c_qty = _fmt_num(contract.get("quantity_cases") or excel.get("quantity_cases"))
        e_qty = _fmt_num(
            pkl_or_excel.get("quantity_cases") or inv_or_excel.get("quantity_cases")
        )
        c_amt = _fmt_num(contract.get("total_amount") or excel.get("total_amount"))
        e_amt = _fmt_num(inv_or_excel.get("total_amount") or excel.get("total_amount"))
        checks.append(
            _check_exact(
                "2.4",
                f"Qty={c_qty}, Total={c_amt}",
                f"Qty={e_qty}, Total={e_amt}",
                "Contract ↔ Invoice / Packing List (Số lượng & Tổng tiền)",
                "Contract / Excel",
            )
        )
        source_map = {
            "2.1": ("contract_word", "commercial_invoice" if inv else "excel_inv_pl"),
            "2.2": (
                "contract_word",
                ("packing_list" if pkl else "excel_inv_pl")
                if partner_id == "dollarama"
                else ("commercial_invoice" if inv else "excel_inv_pl"),
            ),
            "2.3": ("contract_word", "excel_inv_pl"),
            "2.4": ("contract_word", "excel_inv_pl"),
        }
        if partner_id == "dollarama":
            checks.append(
                _check_group(
                    "2.5",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(po),
                            "b": _po_number_set(inv, excel, pkl),
                            "mode": "set",
                        },
                        {
                            "label": "QTY",
                            "a": excel.get("quantity_cases"),
                            "b": pkl_or_excel.get("quantity_cases"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                    ],
                    "PO ↔ Invoice ↔ Packing List (PO# 2 chiều & Quantity)",
                    "PO / Invoice / Packing List",
                )
            )
            source_map["2.5"] = (
                "po_customer",
                "packing_list" if pkl else "excel_inv_pl",
            )

    elif phase_num == 3:
        if partner_id == "loblaw":
            checks.append(
                _check_group(
                    "3.1",
                    [
                        {
                            "label": "Cảng xếp",
                            "a": inv_or_excel.get("port_of_loading")
                            or excel.get("port_of_loading"),
                            "b": bol.get("port_of_loading"),
                            "mode": "fuzzy",
                            "threshold": threshold,
                        },
                        {
                            "label": "Cảng dỡ",
                            "a": inv_or_excel.get("port_of_discharge")
                            or excel.get("port_of_discharge"),
                            "b": bol.get("port_of_discharge"),
                            "mode": "fuzzy",
                            "threshold": threshold,
                        },
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(contract, excel, inv),
                            "b": _po_number_set(bol),
                            "mode": "set",
                        },
                        {
                            "label": "Means of Transport",
                            "a": excel.get("means_of_transport")
                            or contract.get("means_of_transport")
                            or inv_or_excel.get("means_of_transport")
                            or inv_or_excel.get("vessel_name"),
                            "b": bol.get("means_of_transport")
                            or bol.get("vessel_name"),
                            "mode": "exact",
                        },
                        {
                            "label": "Gross Weight",
                            "a": contract.get("gross_weight_kg")
                            or excel.get("gross_weight_kg"),
                            "b": bol.get("gross_weight_kg"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "ETD ↔ Onboard",
                            "a": excel.get("etd")
                            or inv.get("etd")
                            or contract.get("etd"),
                            "b": bol.get("on_board_date") or bol.get("departure_date"),
                            "mode": "date",
                        },
                    ],
                    "FCR ↔ Contract/Invoice/P Inv (Cảng, PO# 2 chiều, Means of Transport, Gross Weight, ETD ↔ Onboard)",
                    "FCR / Invoice / P Inv",
                )
            )
            source_map = {
                "3.1": ("excel_inv_pl" if excel else "contract_word", "bol"),
            }
        else:
            checks.append(
                _check_fuzzy(
                    "3.1",
                    f"{inv_or_excel.get('port_of_loading', '')} -> {inv_or_excel.get('port_of_discharge', '')}",
                    f"{bol.get('port_of_loading', '')} -> {bol.get('port_of_discharge', '')}",
                    "Invoice / Excel ↔ BOL / HBL / FCR (Cảng xếp & Cảng dỡ)",
                    threshold,
                    "Invoice / Excel",
                )
            )
            checks.append(
                _check_fuzzy(
                    "3.2",
                    inv_or_excel.get("vessel_name") or contract.get("vessel_name"),
                    bol.get("vessel_name"),
                    "Invoice / Contract ↔ BOL / HBL / FCR (Tên tàu)",
                    threshold,
                    "Invoice / Contract",
                )
            )
            source_map = {
                "3.1": ("commercial_invoice" if inv else "excel_inv_pl", "bol"),
                "3.2": ("commercial_invoice" if inv else "contract_word", "bol"),
            }
            if partner_id == "dan_d_food":
                checks.append(
                    _check_group(
                        "3.3",
                        [
                            {
                                "label": "Seal No",
                                "a": pkl.get("seal_no") or pkl_or_excel.get("seal_no"),
                                "b": bol.get("seal_no"),
                                "mode": "exact",
                            },
                            {
                                "label": "PO Number",
                                "a": _po_number_set(pkl),
                                "b": _po_number_set(bol),
                                "mode": "set",
                            },
                            {
                                "label": "Ocean Vessel",
                                "a": pkl.get("vessel_name")
                                or pkl.get("means_of_transport"),
                                "b": bol.get("vessel_name")
                                or bol.get("means_of_transport"),
                                "mode": "exact",
                            },
                            {
                                "label": "Quantity",
                                "a": pkl.get("quantity_cases")
                                or pkl_or_excel.get("quantity_cases"),
                                "b": bol.get("quantity_cases"),
                                "mode": "number",
                                "threshold": 100.0,
                            },
                        ],
                        "PKL ↔ B/L (Seal No, PO Number, Ocean Vessel, Quantity page 2 Telex)",
                        "Packing List / Telex HBL",
                    )
                )
                source_map["3.3"] = (
                    "packing_list" if pkl else "excel_inv_pl",
                    "bol",
                )

    elif phase_num == 4:
        checks.append(
            _check_exact(
                "4.1",
                f"CNTR={pkl_or_excel.get('container_no', '')}, SEAL={pkl_or_excel.get('seal_no', '')}",
                f"CNTR={bol.get('container_no', '')}, SEAL={bol.get('seal_no', '')}",
                "Packing List / Excel ↔ BOL / HBL / FCR (Container & Seal)",
                "BOL / HBL / FCR",
            )
        )
        if partner_id == "loblaw":
            checks.append(
                _check_group(
                    "4.2",
                    [
                        {
                            "label": "PO# (2 chiều)",
                            "a": _po_number_set(pkl, excel),
                            "b": _po_number_set(bol),
                            "mode": "set",
                        },
                        {
                            "label": "Qty",
                            "a": pkl_or_excel.get("quantity_cases"),
                            "b": bol.get("quantity_cases"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "Gross Weight",
                            "a": pkl_or_excel.get("gross_weight_kg"),
                            "b": bol.get("gross_weight_kg"),
                            "mode": "number",
                            "threshold": 100.0,
                        },
                        {
                            "label": "Means of Transport",
                            "a": pkl_or_excel.get("means_of_transport")
                            or pkl_or_excel.get("vessel_name"),
                            "b": bol.get("means_of_transport")
                            or bol.get("vessel_name"),
                            "mode": "exact",
                        },
                        {
                            "label": "ETD ↔ Onboard",
                            "a": pkl_or_excel.get("etd"),
                            "b": bol.get("on_board_date") or bol.get("departure_date"),
                            "mode": "date",
                        },
                    ],
                    "PKL ↔ FCR (PO# 2 chiều, Qty, Gross Weight, Means of Transport, ETD ↔ Onboard)",
                    "Packing List / FCR",
                )
            )
        else:
            qty_a = _fmt_num(pkl_or_excel.get("quantity_cases"))
            qty_b = _fmt_num(bol.get("quantity_cases"))
            gw_a = _fmt_num(pkl_or_excel.get("gross_weight_kg"))
            gw_b = _fmt_num(bol.get("gross_weight_kg"))
            checks.append(
                _check_exact(
                    "4.2",
                    f"Qty={qty_a}, G.W.={gw_a}",
                    f"Qty={qty_b}, G.W.={gw_b}",
                    "Packing List / Excel ↔ BOL / HBL / FCR (Số thùng & G.W.)",
                    "Packing List / Excel",
                    "Cao",
                )
            )
        source_map = {
            "4.1": ("packing_list" if pkl else "excel_inv_pl", "bol"),
            "4.2": ("packing_list" if pkl else "excel_inv_pl", "bol"),
        }

    elif phase_num == 5 and partner_id == "dollarama":
        checks.append(
            _check_exact(
                "5.1",
                f"INV={coa.get('invoice_no', '')}, CNTR={coa.get('container_no', '')}",
                f"INV={inv_or_excel.get('invoice_no', '')}, CNTR={lot_list.get('container_no') or coa.get('container_no', '')}",
                "COA ↔ Invoice / Lot Code List (Invoice & Container)",
                "Invoice / COA",
            )
        )
        checks.append(
            _check_exact(
                "5.2",
                coa.get("coa_result") or "Pass",
                "Pass",
                "COA (Kết quả phân tích cảm quan / an toàn)",
                "COA",
            )
        )
        source_map = {
            "5.1": ("coa", "co_lot_list" if lot_list else "commercial_invoice"),
            "5.2": ("coa", "co_lot_list" if lot_list else "coa"),
        }

    elif (phase_num == 6 and partner_id == "dollarama") or (
        phase_num == 5 and partner_id == "dan_d_food"
    ):
        checks.append(
            _check_fuzzy(
                f"{phase_num}.1",
                f"{co.get('seller_name', '')} | {co.get('buyer_name', '')}",
                f"{inv_or_excel.get('seller_name', '')} | {inv_or_excel.get('buyer_name', '')}",
                "CO CPTPP ↔ Invoice (Exporter & Importer)",
                threshold,
                "Invoice",
            )
        )
        checks.append(
            _check_exact(
                f"{phase_num}.2",
                co.get("invoice_no"),
                inv_or_excel.get("invoice_no"),
                "CO CPTPP ↔ Invoice (Số Invoice)",
                "Invoice",
            )
        )
        source_map = {
            f"{phase_num}.1": ("co", "commercial_invoice" if inv else "excel_inv_pl"),
            f"{phase_num}.2": ("co", "commercial_invoice" if inv else "excel_inv_pl"),
        }

    for check in checks:
        t1, t2 = source_map.get(check["id"], ("contract_word", "excel_inv_pl"))
        check["source_file_1"] = _source_filename(docs_by_type, t1)
        check["source_file_2"] = _source_filename(docs_by_type, t2)

    pass_c = sum(1 for c in checks if c["status"] == "PASS")
    fail_c = sum(1 for c in checks if c["status"] == "FAIL")
    miss_c = sum(1 for c in checks if c["status"] == "THIẾU")
    summary = f"Hoàn thành P{phase_num}: {pass_c} PASS, {fail_c} FAIL, {miss_c} THIẾU."
    return checks, summary


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
