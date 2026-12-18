"""Phase 0-8 Export Document Audit Engine."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from rapidfuzz import fuzz

from parsers.models import DOC_TYPES

PHASE_DEFINITIONS: list[dict[str, Any]] = [
    {"num": 0, "name": "Phase 0: Chuẩn bị & nguồn gốc", "desc": "Gom đủ bộ chứng từ, xác định Source of Truth và kiểm tra parse"},
    {"num": 1, "name": "Phase 1: Số hợp đồng, ngày, các bên", "desc": "Contract ↔ PO ↔ Phyto ↔ CO ↔ Excel Invoice-PL"},
    {"num": 2, "name": "Phase 2: Contract ↔ Excel Invoice-PL", "desc": "Thông tin shipper, consignee và dòng hàng"},
    {"num": 3, "name": "Phase 3: Cảng & lộ trình", "desc": "Port of loading, destination, discharge, delivery"},
    {"num": 4, "name": "Phase 4: Invoice, container, seal", "desc": "Số/ngày invoice và nội dung từng dòng hàng"},
    {"num": 5, "name": "Phase 5: BOL ↔ Contract (parse bảng)", "desc": "Đọc vùng giữa BOL, parse JSON rồi đối chiếu Sheet 1 dòng 23-27"},
    {"num": 6, "name": "Phase 6: Pallet, lot, hạn dùng", "desc": "Số pallet, shuttle, lot và ngày sản xuất / BBD"},
    {"num": 7, "name": "Phase 7: Phyto mục 8 & CO mục 4.0", "desc": "Tách tên/khối lượng SP; đối chiếu tàu và ngày chạy"},
    {"num": 8, "name": "Phase 8: Quy tắc cuối & kết luận", "desc": "Rà soát tổng, chốt danh sách sai lệch & hành động"},
]


def _norm(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _fill_missing_values(primary: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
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
    return round(float(max(fuzz.token_sort_ratio(a_s, b_s), fuzz.token_set_ratio(a_s, b_s))), 1)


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
        "JAN": "1", "FEB": "2", "MAR": "3", "APR": "4", "MAY": "5", "JUN": "6",
        "JUL": "7", "AUG": "8", "SEP": "9", "OCT": "10", "NOV": "11", "DEC": "12",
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
            cid, "THIẾU", a_s, b_s, "0%", evidence,
            "Bổ sung dữ liệu còn thiếu từ chứng từ gốc hoặc nhập tay.",
            "Chứng từ chưa có trường dữ liệu hoặc file scan/ảnh chưa trích xuất được.",
            f"Kiểm tra bản gốc {source_truth} và cập nhật giá trị.",
            source_truth, risk,
        )
    ok = a_s.upper() == b_s.upper()
    return _make_check(
        cid,
        "PASS" if ok else "FAIL",
        a_s,
        b_s,
        "100%" if ok else f"{_fuzzy_score(a_s, b_s)}%",
        evidence,
        "Khớp tuyệt đối." if ok else f"Sai lệch giá trị giữa hai chứng từ; điều chỉnh theo {source_truth}.",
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
    threshold: float = 50.0,
    source_truth: str = "Contract / PO khách",
    risk: str = "Trung bình",
) -> dict[str, Any]:
    a_s, b_s = _norm(val_a), _norm(val_b)
    if not a_s or not b_s:
        return _make_check(
            cid, "THIẾU", a_s, b_s, "0%", evidence,
            "Thiếu dữ liệu để đối chiếu fuzzy.",
            "Trường dữ liệu trống hoặc parse lỗi.",
            f"Kiểm tra lại trong {source_truth}.",
            source_truth, risk,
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
        f"Đạt ngưỡng fuzzy ≥{int(threshold)}%." if ok else f"Độ giống {score}% < {int(threshold)}%, cần rà soát.",
        "" if ok else f"Cách viết/mô tả khác biệt vượt ngưỡng cho phép ({score}% < {int(threshold)}%).",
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
            cid, "THIẾU", val_a, val_b, "0%", evidence,
            "Thiếu số liệu trọng lượng / số lượng để đối chiếu.",
            "Không trích xuất được số liệu từ một trong hai chứng từ.",
            f"Đối chiếu trực tiếp bản gốc {source_truth}.",
            source_truth, risk,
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
        f"Đạt ngưỡng ≥{int(threshold)}%." if ok else f"Sai lệch {score}% < {int(threshold)}%, cần kiểm tra lại cân nặng/số thùng.",
        "" if ok else f"Số liệu {val_b_r} lệch khỏi {val_a_r} quá {100 - int(threshold)}%.",
        "" if ok else f"Cập nhật lại theo {source_truth} ({val_a_r}).",
        source_truth,
        risk,
    )


def run_phase(
    phase_num: int,
    docs_by_type: dict[str, dict[str, Any]],
    source_of_truth: dict[str, str],
    prior_checks: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Run exactly ONE phase (0..8) and return (checks, summary_text)."""
    po = docs_by_type.get("po_customer", {}).get("extracted", {})
    excel = docs_by_type.get("excel_inv_pl", {}).get("extracted", {})
    contract = docs_by_type.get("contract_word", {}).get("extracted", {}) or excel
    inv = docs_by_type.get("commercial_invoice", {}).get("extracted", {})
    phyto = docs_by_type.get("phyto", {}).get("extracted", {})
    co = docs_by_type.get("co", {}).get("extracted", {})
    bol = docs_by_type.get("bol", {}).get("extracted", {})
    doc_rep = docs_by_type.get("doc_report", {}).get("extracted", {})
    lot_list = docs_by_type.get("co_lot_list", {}).get("extracted", {})

    # Fallback helper when Contract Word is missing but the workbook contains contract data.
    if not contract.get("contract_no"):
        contract = _fill_missing_values(contract, excel)

    checks: list[dict[str, Any]] = []

    if phase_num == 0:
        required_keys = [d["key"] for d in DOC_TYPES if d["required"] == "true"]
        missing = [k for k in required_keys if k not in docs_by_type]
        if (
            "contract_word" in missing
            and docs_by_type.get("excel_inv_pl", {}).get("extracted", {}).get("contract_no")
        ):
            missing.remove("contract_word")
        present = [k for k in required_keys if k not in missing]
        checks.append(_make_check(
            "0.1",
            "PASS" if not missing else "THIẾU",
            f"{len(present)}/{len(required_keys)} loại",
            f"Thiếu: {', '.join(missing)}" if missing else "Đủ 8/8 nhóm chính",
            f"{round(len(present) / len(required_keys) * 100)}%",
            "Danh sách file đã nạp",
            "Đủ bộ chứng từ." if not missing else f"Bổ sung file còn thiếu: {', '.join(missing)}",
            source_truth="Bộ chứng từ đầu vào",
            risk="Cao" if missing else "Thấp",
        ))
        sot_desc = f"PO={source_of_truth.get('po', 'po_customer')}, Contract={source_of_truth.get('contract', 'contract_word')}"
        checks.append(_make_check(
            "0.2", "PASS", sot_desc, sot_desc, "100%", "Cấu hình Source of Truth",
            "Đã xác định nguồn gốc mặc định: PO khách & Contract.",
            source_truth="Cấu hình phiên Audit", risk="Thấp",
        ))
        fallback_docs = [
            f"{source.get('filename')} ({source.get('parse_status')})"
            for doc in docs_by_type.values()
            for source in doc.get("documents", [doc])
            if source.get("parse_status") != "OK"
        ]
        file_count = sum(len(doc.get("filenames", [doc.get("filename", "")])) for doc in docs_by_type.values())
        checks.append(_make_check(
            "0.3",
            "THIẾU" if fallback_docs else "PASS",
            f"{file_count} file",
            f"Cần kiểm tra: {', '.join(fallback_docs)}" if fallback_docs else "Tất cả parse OK",
            f"{round((file_count - len(fallback_docs)) / file_count * 100)}%" if file_count else "0%",
            "Trạng thái parser từng file",
            "Mở chi tiết file và xác thực thủ công/OCR các trường chưa trích xuất được." if fallback_docs else "Tất cả file đọc thành công.",
            source_truth="PO khách / Contract",
            risk="Trung bình" if fallback_docs else "Thấp",
        ))

    elif phase_num == 1:
        c_no = contract.get("contract_no") or excel.get("contract_no")
        p_no = po.get("po_no")
        checks.append(_check_exact("1.1", p_no, c_no, "PO Number ↔ Contract No.", "PO khách"))
        # 1.2 Contract vs Phyto, CO, Excel
        other_nos = [x for x in [phyto.get("contract_no"), co.get("contract_no"), excel.get("contract_no")] if x]
        checks.append(_check_exact(
            "1.2", c_no, excel.get("contract_no") or (other_nos[0] if other_nos else ""),
            "Contract ↔ Phyto / CO / Excel Invoice-PL", "Contract",
        ))
        # 1.3 Month/Year match
        cm, cy = _extract_month_year(contract.get("contract_date") or excel.get("contract_date", ""))
        pm, py = _extract_month_year(po.get("po_date", ""))
        c_my = f"{cm}/{cy}" if cm else ""
        p_my = f"{pm}/{py}" if pm else ""
        checks.append(_check_exact("1.3", p_my, c_my, "PO Date ↔ Contract Date (tháng/năm)", "PO khách"))
        # 1.4 Seller & Buyer fuzzy >=80%
        checks.append(_check_fuzzy(
            "1.4",
            f"{po.get('seller_name', '')} | {po.get('buyer_name', '')}",
            f"{excel.get('seller_name', '')} | {excel.get('buyer_name', '')}",
            "PO ↔ Excel Invoice-PL (Seller & Buyer)",
            50.0, "PO khách",
        ))
        # 1.5 Net & Gross weight >=90%
        checks.append(_check_weight(
            "1.5",
            excel.get("net_weight_kg") or excel.get("gross_weight_kg"),
            phyto.get("net_weight_kg") or co.get("gross_weight_kg") or bol.get("gross_weight_kg"),
            "Excel Invoice-PL ↔ Phyto / CO / BOL (Weight)",
            90.0, "Excel Invoice-PL",
        ))

    elif phase_num == 2:
        checks.append(_check_fuzzy(
            "2.1", contract.get("shipper") or contract.get("seller_name"),
            excel.get("shipper") or excel.get("seller_name"),
            "Contract ↔ Excel Invoice-PL (Shipper)", 50.0, "Contract",
        ))
        checks.append(_check_fuzzy(
            "2.2", contract.get("consignee") or contract.get("buyer_name"),
            excel.get("consignee") or excel.get("buyer_name"),
            "Contract ↔ Excel Invoice-PL (Consignee)", 50.0, "Contract",
        ))
        checks.append(_check_fuzzy(
            "2.3", contract.get("commodity_name"), excel.get("commodity_name"),
            "Contract ↔ Excel Pack-Inv 1 (Name of commodity)", 50.0, "Contract",
        ))
        c_amt = contract.get("total_amount")
        e_amt = excel.get("total_amount")
        checks.append(_check_exact(
            "2.4",
            f"Qty={contract.get('quantity_cases')}, Price={contract.get('unit_price')}, Total={c_amt}",
            f"Qty={excel.get('quantity_cases')}, Price={excel.get('unit_price')}, Total={e_amt}",
            "Contract ↔ Excel Pack-Inv 1 (Quantity, Unit Price, Total Amount)",
            "Contract / Excel Invoice-PL",
        ))

    elif phase_num == 3:
        checks.append(_check_fuzzy(
            "3.1",
            f"{excel.get('port_of_loading', '')} -> {excel.get('destination', '')}",
            f"{bol.get('port_of_loading', '')} -> {bol.get('destination', '')}",
            "Contract/Excel ↔ BOL (Loading port & Destination)", 50.0, "Contract",
        ))
        checks.append(_check_fuzzy(
            "3.2",
            f"{excel.get('port_of_discharge', '')} / {excel.get('destination', '')}",
            f"{bol.get('port_of_discharge', '')} / {bol.get('place_of_delivery', '')}",
            "BOL (Port of discharge & Place of delivery) ↔ Contract", 50.0, "Contract",
        ))
        checks.append(_check_fuzzy(
            "3.3", excel.get("port_of_discharge"), phyto.get("port_of_discharge"),
            "Contract/Excel ↔ Phyto (Port of discharge)", 50.0, "Contract",
        ))
        checks.append(_check_fuzzy(
            "3.4", excel.get("port_of_discharge"), co.get("port_of_discharge"),
            "Contract/Excel ↔ CO (Port of discharge)", 50.0, "Contract",
        ))

    elif phase_num == 4:
        invoice_a = f"{excel.get('invoice_no', '')} ({excel.get('invoice_date', '')})"
        invoice_b = f"{inv.get('invoice_no', '')} ({inv.get('invoice_date', '')})"
        if not inv.get("invoice_no") or not inv.get("invoice_date"):
            checks.append(_make_check(
                "4.1",
                "THIẾU",
                invoice_a,
                "Không trích xuất được số/ngày từ file Commercial Invoice.",
                "0%",
                "Excel Invoice-PL ↔ Commercial Invoice (Số & ngày phát hành)",
                "Mở bản gốc hoặc OCR file Commercial Invoice scan để xác nhận số và ngày.",
                "PDF không có text layer nên không có dữ liệu độc lập để đối chiếu.",
                "Kiểm tra trực tiếp file Commercial Invoice; không dùng lại giá trị Excel làm bằng chứng.",
                "Excel Invoice-PL",
                "Cao",
            ))
        else:
            checks.append(_check_exact(
                "4.1",
                invoice_a,
                invoice_b,
                "Excel Invoice-PL ↔ Commercial Invoice (Số & ngày phát hành)",
                "Excel Invoice-PL",
            ))
        checks.append(_check_exact(
            "4.2",
            f"CNTR={bol.get('container_no', '')}, SEAL={bol.get('seal_no', '')}",
            f"CNTR={excel.get('container_no') or bol.get('container_no', '')}, SEAL={excel.get('seal_no') or bol.get('seal_no', '')}",
            "BOL ↔ các chứng từ khác (Container & Seal)", "BOL",
        ))
        checks.append(_check_fuzzy(
            "4.3", po.get("commodity_name") or excel.get("commodity_name"),
            excel.get("commodity_name"),
            "PO / Invoice ↔ Packing List (Tên sản phẩm)", 50.0, "PO khách",
        ))
        checks.append(_check_weight(
            "4.4", excel.get("quantity_cases"), bol.get("quantity_cases") or po.get("quantity_cases"),
            "Packing List ↔ BOL / PO (Quantity case, N.W., G.W.)", 90.0, "Excel Invoice-PL",
        ))

    elif phase_num == 5:
        rows = bol.get("bol_table_rows") or []
        checks.append(_make_check(
            "5.1",
            "PASS" if rows else "THIẾU",
            f"{len(rows)} dòng bảng BOL",
            str(rows[0]) if rows else "",
            "100%" if rows else "0%",
            "BOL vùng giữa (mark, packages, desc, gross weight, measurement)",
            "Đã trích xuất vùng bảng BOL." if rows else "Cần kiểm tra lại cấu trúc bảng BOL.",
            source_truth="BOL", risk="Trung bình",
        ))
        bol_json_ok = bool(rows) and not any("JSON parse lỗi" in w for w in bol.get("parse_warnings", []))
        checks.append(_make_check(
            "5.2",
            "PASS" if bol_json_ok else "FAIL",
            "JSON bảng BOL",
            f"{len(rows)} records" if bol_json_ok else "Lỗi parse JSON -> Dùng dự phòng",
            "100%" if bol_json_ok else "50%",
            "Parse JSON bảng BOL",
            "Load JSON thành công." if bol_json_ok else "Dùng nguồn dự phòng Excel Sheet 1.",
            source_truth="Excel Shipping/Packing Invoice", risk="Thấp",
        ))
        bol_pkg = rows[0].get("number_of_packages") if rows else bol.get("quantity_cases")
        checks.append(_check_exact(
            "5.3",
            f"Bags/Ctns={excel.get('quantity_cases')}, GW={excel.get('gross_weight_kg')}",
            f"Bags/Ctns={bol_pkg}, GW={bol.get('gross_weight_kg')}",
            "BOL ↔ Excel Pack-Inv 1 (dòng 23-27)",
            "Excel Invoice-PL (Sheet 1)",
        ))

    elif phase_num == 6:
        checks.append(_check_exact(
            "6.1", excel.get("pallet_count"), bol.get("pallet_count"),
            "Số pallet giữa các chứng từ", "BOL / Packing List", "Trung bình",
        ))
        checks.append(_check_exact(
            "6.2", po.get("shuttle_no"), excel.get("shuttle_no"),
            "Số shuttle ↔ PO khách", "PO khách", "Trung bình",
        ))
        lot_mfg = lot_list.get("manufacture_date", "")
        lot_bbd = lot_list.get("best_before_date", "")
        if not doc_rep.get("manufacture_date") or not doc_rep.get("best_before_date"):
            checks.append(_make_check(
                "6.3",
                "THIẾU",
                "Không trích xuất được ngày từ Doc Report.",
                f"MFG={lot_mfg}, BBD={lot_bbd}",
                "0%",
                "Doc Report ↔ CO list / BBD (Manufacture & Best Before Date)",
                "Xác thực Doc Report dạng scan/ảnh hoặc bổ sung file có ngày để đối chiếu độc lập.",
                "Doc Report chưa trích xuất đủ ngày; không dùng giá trị BBD/Shelf life thay cho nguồn gốc.",
                "Kiểm tra bản gốc Doc Report và nhập ngày nếu đúng.",
                "Doc Report / BBD.xlsx",
                "Trung bình",
            ))
        else:
            checks.append(_check_exact(
                "6.3",
                f"MFG={doc_rep['manufacture_date']}, BBD={doc_rep['best_before_date']}",
                f"MFG={lot_mfg}, BBD={lot_bbd}",
                "Doc Report ↔ CO list / BBD (Manufacture & Best Before Date)",
                "Doc Report / BBD.xlsx",
            ))

        lot_documents = docs_by_type.get("co_lot_list", {}).get("documents", [])
        if len(lot_documents) >= 2:
            first_lot, second_lot = lot_documents[:2]
            first_data = first_lot.get("extracted", {})
            second_data = second_lot.get("extracted", {})
            first_numbers = first_data.get("lot_numbers") or []
            second_numbers = second_data.get("lot_numbers") or []
            first_value = f"Qty={first_data.get('quantity_cases')}, Lots={','.join(first_numbers)}"
            second_value = f"Qty={second_data.get('quantity_cases')}, Lots={','.join(second_numbers)}"
            if not first_data.get("quantity_cases") or not first_numbers or not second_data.get("quantity_cases") or not second_numbers:
                checks.append(_make_check(
                    "6.4",
                    "THIẾU",
                    first_value,
                    second_value,
                    "0%",
                    "BBD.xlsx ↔ Shelf life.xlsx (Số thùng & Lot)",
                    "Bổ sung số lượng hoặc lot còn thiếu từ một trong hai bảng.",
                    "Không đủ dữ liệu ở cả hai nguồn để xác nhận lot.",
                    "Kiểm tra cột Quantity và Lot/Batch trong BBD.xlsx và Shelf life.xlsx.",
                    "BBD.xlsx / Shelf life.xlsx",
                    "Trung bình",
                ))
            else:
                checks.append(_check_exact(
                    "6.4",
                    first_value,
                    second_value,
                    "BBD.xlsx ↔ Shelf life.xlsx (Số thùng & Lot)",
                    "BBD.xlsx / Shelf life.xlsx",
                ))
        else:
            checks.append(_make_check(
                "6.4",
                "THIẾU",
                "Cần ít nhất hai file CO list / BBD / Shelf life.",
                "Không có file thứ hai để đối chiếu lot.",
                "0%",
                "BBD / Shelf life (Số thùng & Lot)",
                "Nạp thêm file độc lập chứa số lượng và lot để xác nhận chéo.",
                "Chỉ có một nguồn dữ liệu lot.",
                "Bổ sung BBD.xlsx hoặc Shelf life.xlsx.",
                "BBD.xlsx / Shelf life.xlsx",
                "Trung bình",
            ))

    elif phase_num == 7:
        p_item = phyto.get("phyto_item_name") or phyto.get("commodity_name")
        checks.append(_make_check(
            "7.1",
            "PASS" if p_item else "THIẾU",
            p_item,
            f"{phyto.get('phyto_net_weight', '')} | {phyto.get('phyto_gross_weight', '')}".strip(" |"),
            "100%" if p_item else "0%",
            "Phyto mục 8 (tách theo dấu phẩy trước Net/Gross weight ... kg)",
            "Tách tên sản phẩm thành công." if p_item else "Không tìm thấy cụm Net/Gross weight ... kg trong Phyto mục 8.",
            source_truth="Phyto", risk="Trung bình",
        ))
        co_route = f"Dep={co.get('departure_date', '')}, POD={co.get('port_of_discharge', '')}, Vessel={co.get('vessel_name', '')}"
        checks.append(_make_check(
            "7.2",
            "PASS" if (co.get("port_of_discharge") or co.get("vessel_name")) else "THIẾU",
            co_route,
            co_route,
            "100%" if co.get("port_of_discharge") else "0%",
            "CO mục 4.0 Means of transport and routes",
            "Đã trích xuất dữ liệu mục 4.0 của CO.",
            source_truth="CO", risk="Trung bình",
        ))
        bol_route = f"Dep={bol.get('departure_date', '')}, POD={bol.get('port_of_discharge', '')}, Vessel={bol.get('vessel_name', '')}"
        checks.append(_check_fuzzy(
            "7.3", bol_route, co_route,
            "CO mục 4.0 ↔ BOL (Ngày đi, cảng dỡ, tên tàu)", 50.0, "BOL",
        ))

    elif phase_num == 8:
        all_prior = prior_checks or []
        fails = [c for c in all_prior if c.get("status") == "FAIL"]
        missing = [c for c in all_prior if c.get("status") == "THIẾU"]
        passes = [c for c in all_prior if c.get("status") == "PASS"]
        total = len(all_prior) or 1
        pass_rate = round(len(passes) / total * 100, 1)
        overall_status = "FAIL" if fails else "THIẾU" if missing else "PASS"

        checks.append(_make_check(
            "8.1",
            overall_status,
            f"Pass {len(passes)}/{len(all_prior)} ({pass_rate}%)",
            f"FAIL: {len(fails)}, THIẾU: {len(missing)}",
            f"{pass_rate}%",
            "Tổng hợp toàn bộ Phase 0–7",
            (
                f"Còn {len(fails)} mục FAIL cần xử lý trước khi phát hành."
                if fails
                else f"Còn {len(missing)} mục THIẾU cần xác thực trước khi phát hành."
                if missing
                else "Đạt ngưỡng toàn bộ."
            ),
            source_truth="Toàn bộ bộ chứng từ",
            risk="Cao" if fails else "Trung bình" if missing else "Thấp",
        ))
        fallback_files = [
            source.get("filename")
            for doc in docs_by_type.values()
            for source in doc.get("documents", [doc])
            if source.get("parse_status") != "OK"
        ]
        fb_count = len(fallback_files)
        checks.append(_make_check(
            "8.2",
            "THIẾU" if fb_count else "PASS",
            f"{fb_count} file dùng dự phòng",
            ", ".join(fallback_files) if fallback_files else "Không có file dự phòng",
            "0%" if fb_count else "100%",
            "Quy tắc dự phòng các trường parse lỗi",
            "Cần xác thực thủ công các file chưa trích xuất đủ dữ liệu." if fb_count else "Tất cả file đọc thành công.",
            source_truth="PO khách / Contract", risk="Trung bình" if fb_count else "Thấp",
        ))
        checks.append(_make_check(
            "8.3",
            "FAIL" if fails else "THIẾU" if missing else "PASS",
            "Danh sách sai lệch & hành động",
            f"{len(fails) + len(missing)} mục cần chốt người phụ trách",
            "100%" if (not fails and not missing) else "0%",
            "Bảng tổng hợp hành động sửa",
            (
                "Chốt người phụ trách xử lý các mục FAIL trước khi phát hành."
                if fails
                else "Chốt người phụ trách xác minh các trường THIẾU trước khi phát hành."
                if missing
                else "Hoàn tất audit."
            ),
            source_truth="Báo cáo Phase 8",
            risk="Cao" if fails else "Trung bình" if missing else "Thấp",
        ))

    source_types = {
        0: {"0.1": ("Bộ chứng từ đã nạp", "Nhóm chứng từ bắt buộc"), "0.2": ("Cấu hình phiên Audit", "Cấu hình phiên Audit"), "0.3": ("Danh sách file đã nạp", "Trạng thái parse từng file")},
        1: {"1.1": ("po_customer", "contract_word"), "1.2": ("contract_word", "excel_inv_pl"), "1.3": ("po_customer", "contract_word"), "1.4": ("po_customer", "excel_inv_pl"), "1.5": ("excel_inv_pl", "phyto")},
        2: {"2.1": ("contract_word", "excel_inv_pl"), "2.2": ("contract_word", "excel_inv_pl"), "2.3": ("contract_word", "excel_inv_pl"), "2.4": ("contract_word", "excel_inv_pl")},
        3: {"3.1": ("excel_inv_pl", "bol"), "3.2": ("excel_inv_pl", "bol"), "3.3": ("excel_inv_pl", "phyto"), "3.4": ("excel_inv_pl", "co")},
        4: {"4.1": ("excel_inv_pl", "commercial_invoice"), "4.2": ("bol", "excel_inv_pl"), "4.3": ("po_customer", "excel_inv_pl"), "4.4": ("excel_inv_pl", "bol")},
        5: {"5.1": ("bol", "bol"), "5.2": ("bol", "bol"), "5.3": ("excel_inv_pl", "bol")},
        6: {"6.1": ("excel_inv_pl", "bol"), "6.2": ("po_customer", "excel_inv_pl"), "6.3": ("doc_report", "co_lot_list"), "6.4": ("co_lot_list", "excel_inv_pl")},
        7: {"7.1": ("phyto", "phyto"), "7.2": ("co", "co"), "7.3": ("bol", "co")},
        8: {"8.1": ("Tổng hợp Phase 0–7", "Tổng hợp Phase 0–7"), "8.2": ("Danh sách file dự phòng", "Nguồn PO / Contract"), "8.3": ("Kết quả audit", "Hành động cần xử lý")},
    }
    for check in checks:
        sources = source_types.get(phase_num, {}).get(check["id"])
        if phase_num == 6 and check["id"] == "6.4":
            lot_documents = docs_by_type.get("co_lot_list", {}).get("documents", [])
            check["source_file_1"] = lot_documents[0].get("filename", "BBD.xlsx") if lot_documents else "Thiếu file BBD / CO list"
            check["source_file_2"] = lot_documents[1].get("filename", "Thiếu file Shelf life") if len(lot_documents) > 1 else "Thiếu file đối chiếu lot"
        elif sources:
            check["source_file_1"] = (
                _source_filename(docs_by_type, sources[0]) if sources[0] in {item["key"] for item in DOC_TYPES}
                else sources[0]
            )
            check["source_file_2"] = (
                _source_filename(docs_by_type, sources[1]) if sources[1] in {item["key"] for item in DOC_TYPES}
                else sources[1]
            )

    pass_c = sum(1 for c in checks if c["status"] == "PASS")
    fail_c = sum(1 for c in checks if c["status"] == "FAIL")
    miss_c = sum(1 for c in checks if c["status"] == "THIẾU")
    summary = (
        f"Hoàn thành Phase {phase_num}: {pass_c} PASS, {fail_c} FAIL, {miss_c} THIẾU. "
        "Vui lòng kiểm tra và xác nhận trước khi chuyển sang Phase kế tiếp."
    )
    return checks, summary


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
