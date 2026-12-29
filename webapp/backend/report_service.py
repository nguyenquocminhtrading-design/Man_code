"""Final audit report generator (summary, risk matrix, RPA suggestions, Excel export)."""
from __future__ import annotations

import io
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

RPA_SUGGESTIONS: list[dict[str, str]] = [
    {
        "check_group": "Phase 1 & 2 (Số Contract, PO, Giá, Tổng tiền)",
        "rpa_action": "Tự động đối chiếu XML/PDF PO của Walmart với Excel Pack-Inv 1 ngay khi kế toán tạo file.",
        "tool": "Python (xlrd/openpyxl + pymupdf) chạy hook khi lưu file",
        "impact": "Giảm 90% lỗi sai số tiền, số hợp đồng và đơn giá.",
    },
    {
        "check_group": "Phase 3 & 7 (Cảng, Tên tàu, Ngày chạy CO ↔ BOL)",
        "rpa_action": "Trích xuất tự động mục 4.0 CO và BOL để cảnh báo trước khi nộp C/O RCEP.",
        "tool": "FastAPI Watcher + RapidFuzz ≥80%",
        "impact": "Tránh chi phí sửa C/O hoặc lưu bãi container.",
    },
    {
        "check_group": "Phase 6 (Manufacture Date, Best Before Date, Lot)",
        "rpa_action": "Đồng bộ bảng BBD.xlsx và Shelf life.xlsx từ hệ thống QC (Report50001) thay vì file Word chứa ảnh.",
        "tool": "Template Excel chuẩn hoặc OCR Tesseract cho Report ảnh",
        "impact": "Loại bỏ hoàn toàn bước nhập tay 126 cột ngày sản xuất.",
    },
]


def build_final_report(session: dict[str, Any], phases: list[dict[str, Any]]) -> dict[str, Any]:
    all_checks: list[dict[str, Any]] = []
    for p in phases:
        for c in p.get("checks", []):
            all_checks.append({**c, "phase_num": p["phase_num"], "phase_name": p["phase_name"]})

    total = len(all_checks)
    passed = sum(1 for c in all_checks if c["status"] == "PASS")
    failed = [c for c in all_checks if c["status"] == "FAIL"]
    missing = [c for c in all_checks if c["status"] == "THIẾU"]
    na = sum(1 for c in all_checks if c["status"] == "NA")
    scoreable = passed + len(failed)

    # THIẾU/NA là cờ cảnh báo thiếu dữ liệu, không kéo điểm cuối xuống.
    pass_rate = round((passed / scoreable * 100.0), 1) if scoreable else 0.0
    completeness_rate = (
        round(((total - len(missing) - na) / total) * 100.0, 1) if total else 0.0
    )
    unconfirmed_phases = [p["phase_num"] for p in phases if not p.get("confirmed")]
    if total == 0 or missing or na or unconfirmed_phases:
        overall_status = "INCOMPLETE"
    elif failed:
        overall_status = "REVIEW"
    else:
        overall_status = "PASS"

    risk_groups: dict[str, list[dict[str, Any]]] = {"Cao": [], "Trung bình": [], "Thấp": []}
    for c in failed + missing:
        r = c.get("rủi_ro") or "Trung bình"
        risk_groups.setdefault(r, []).append(c)

    return {
        "session_id": session["id"],
        "title": session["title"],
        "po_number": session.get("po_number", ""),
        "contract_no": session.get("contract_no", ""),
        "total_checks": total,
        "scoreable_total": scoreable,
        "passed": passed,
        "failed_count": len(failed),
        "missing_count": len(missing),
        "na_count": na,
        "pass_rate": pass_rate,
        "completeness_rate": completeness_rate,
        "overall_status": overall_status,
        "unconfirmed_phases": unconfirmed_phases,
        "logic_version": str(
            (session.get("source_of_truth") or {}).get("profile_version") or ""
        ),
        "phase_fuzzy_thresholds": (
            (session.get("source_of_truth") or {}).get("phase_fuzzy_thresholds") or {}
        ),
        "risk_groups": risk_groups,
        "rpa_suggestions": RPA_SUGGESTIONS,
        "all_checks": all_checks,
    }


def export_report_excel(report: dict[str, Any]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Audit Summary"

    navy_fill = PatternFill("solid", fgColor="1B2E59")
    crimson_fill = PatternFill("solid", fgColor="C82829")
    header_font = Font(bold=True, color="FFFFFF")

    ws.append(["DAN ON FOODS - EXPORT DOCUMENT AUDIT REPORT"])
    ws["A1"].font = Font(bold=True, size=14, color="1B2E59")
    ws.append(["Phiên Audit:", report["title"], "PO:", report["po_number"], "Contract:", report["contract_no"]])
    ws.append([
        "Tỉ lệ PASS (không tính THIẾU/NA):",
        f"{report['pass_rate']}%",
        f"PASS/Chấm điểm: {report['passed']}/{report.get('scoreable_total', report['total_checks'])}",
        "FAIL:",
        report["failed_count"],
        "THIẾU:",
        report["missing_count"],
    ])
    ws.append([
        "Độ đầy đủ dữ liệu:",
        f"{report.get('completeness_rate', 0)}%",
        "Trạng thái tổng:",
        report.get("overall_status", ""),
        "Logic version:",
        report.get("logic_version", ""),
    ])
    ws.append([])

    headers = [
        "Phase", "ID", "Trạng thái", "Rủi ro", "File chứng từ gốc", "Giá trị trích xuất",
        "File đối chiếu", "Giá trị đối chiếu", "Độ giống", "Bằng chứng", "Hành động", "Nguồn gốc",
    ]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=6, column=col_idx)
        cell.fill = navy_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for c in report["all_checks"]:
        ws.append([
            f"Phase {c.get('phase_num')}",
            c.get("id"),
            c.get("status"),
            c.get("rủi_ro", ""),
            c.get("source_file_1", ""),
            c.get("giá_trị_A", ""),
            c.get("source_file_2", ""),
            c.get("giá_trị_B", ""),
            c.get("độ_giống", ""),
            c.get("bằng_chứng", ""),
            c.get("hành_động", ""),
            c.get("nguồn_gốc", ""),
        ])

    ws_rpa = wb.create_sheet("RPA Suggestions")
    ws_rpa.append(["Nhóm Check", "Đề xuất tự động hóa", "Công cụ", "Tác động"])
    for col_idx in range(1, 5):
        cell = ws_rpa.cell(row=1, column=col_idx)
        cell.fill = crimson_fill
        cell.font = header_font
    for r in report["rpa_suggestions"]:
        ws_rpa.append([r["check_group"], r["rpa_action"], r["tool"], r["impact"]])

    for sheet in (ws, ws_rpa):
        for col in sheet.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=12)
            sheet.column_dimensions[col[0].column_letter].width = min(max_len + 4, 48)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
