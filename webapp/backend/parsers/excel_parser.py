"""Offline Excel (.xls / .xlsx) parser for Contract, Invoice-PL, BBD, and Shelf Life."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl
import xlrd

from .models import empty_extracted


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _find_column(row: list[Any], pattern: str) -> int | None:
    for index, value in enumerate(row):
        if re.search(pattern, str(value or ""), re.I):
            return index
    return None


def _date_from_columns(row: list[Any], start: int | None) -> str:
    if start is None or start + 2 >= len(row):
        return ""
    parts = [_to_float(row[index]) for index in range(start, start + 3)]
    if any(part is None for part in parts):
        return ""
    year, month, day = (int(part) for part in parts if part is not None)
    if not (1900 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year}-{month:02d}-{day:02d}"


def _date_from_value(value: Any) -> str:
    match = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", str(value or ""))
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    if not (1900 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year}-{month:02d}-{day:02d}"


def _date_from_day_month_year(value: Any) -> str:
    match = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(value or ""))
    if not match:
        return ""
    day, month, year = (int(part) for part in match.groups())
    if not (1900 <= year <= 2200 and 1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year}-{month:02d}-{day:02d}"


def _read_xls_sheets(path: Path) -> dict[str, list[list[Any]]]:
    wb = xlrd.open_workbook(str(path))
    out: dict[str, list[list[Any]]] = {}
    for name in wb.sheet_names():
        sh = wb.sheet_by_name(name)
        rows = [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
        out[name] = rows
    return out


def _read_xlsx_sheets(path: Path) -> dict[str, list[list[Any]]]:
    wb = openpyxl.load_workbook(str(path), data_only=True)
    out: dict[str, list[list[Any]]] = {}
    for name in wb.sheetnames:
        ws = wb[name]
        rows = [[ws.cell(r, c).value for c in range(1, ws.max_column + 1)] for r in range(1, ws.max_row + 1)]
        out[name] = rows
    return out


def read_excel_preview(path: Path, row_limit: int = 1500, column_limit: int = 80) -> dict[str, Any]:
    """Read a bounded, local-only workbook preview, including legacy XLS files."""
    sheets: list[dict[str, Any]] = []
    truncated = False

    if path.suffix.lower() == ".xls":
        workbook = xlrd.open_workbook(str(path), on_demand=True)
        try:
            for sheet in workbook.sheets():
                row_count = min(sheet.nrows, row_limit)
                column_count = min(sheet.ncols, column_limit)
                rows = [
                    [sheet.cell_value(row_index, col_index) for col_index in range(column_count)]
                    for row_index in range(row_count)
                ]
                sheets.append({"name": sheet.name, "rows": rows})
                truncated = truncated or sheet.nrows > row_limit or sheet.ncols > column_limit
        finally:
            workbook.release_resources()
        return {"sheets": sheets, "truncated": truncated, "row_limit": row_limit, "column_limit": column_limit}

    workbook = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        for sheet in workbook.worksheets:
            actual_rows = sheet.max_row or 0
            actual_columns = sheet.max_column or 0
            row_count = min(actual_rows, row_limit)
            column_count = min(actual_columns, column_limit)
            rows = [
                [cell.value for cell in row]
                for row in sheet.iter_rows(
                    min_row=1,
                    max_row=row_count,
                    min_col=1,
                    max_col=column_count,
                )
            ] if row_count and column_count else []
            sheets.append({"name": sheet.title, "rows": rows})
            truncated = truncated or actual_rows > row_limit or actual_columns > column_limit
    finally:
        workbook.close()
    return {"sheets": sheets, "truncated": truncated, "row_limit": row_limit, "column_limit": column_limit}


def parse_excel_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    """Return (extracted_dict, parse_status, raw_preview)."""
    data = empty_extracted()
    try:
        sheets = _read_xls_sheets(path) if path.suffix.lower() == ".xls" else _read_xlsx_sheets(path)
    except Exception as exc:
        data["parse_warnings"].append(f"Lỗi đọc Excel: {exc}")
        return data, "PARSE_ERROR", ""

    preview_lines: list[str] = []
    for sname, rows in sheets.items():
        preview_lines.append(f"[Sheet: {sname}]")
        for r_idx, row in enumerate(rows[:40], start=1):
            vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if vals:
                preview_lines.append(f"R{r_idx}: " + " | ".join(vals[:10]))

    # Parse Contract / Invoice-PL workbook (Pack-Inv 1, CHECK LIST, BK-HD)
    if "Pack-Inv 1" in sheets or "CHECK LIST" in sheets:
        pack_sheet = sheets.get("Pack-Inv 1") or next(iter(sheets.values()))
        for r_idx, row in enumerate(pack_sheet, start=1):
            joined = " ".join(str(v).strip() for v in row if v is not None and str(v).strip())
            if not joined:
                continue
            if r_idx == 5 and not data["invoice_date"]:
                m = re.search(r"(\d{1,2}\s+[A-Z]{3,9}\s+\d{4})", joined, re.I)
                if m:
                    data["invoice_date"] = m.group(1)
            if "No.:" in joined and not data["invoice_no"]:
                m = re.search(r"No\.:\s*([^\s|]+)", joined)
                if m:
                    data["invoice_no"] = m.group(1)
            if "SELLER:" in joined.upper() and not data["seller_name"]:
                for cell in row:
                    cs = str(cell or "").strip()
                    if "DAN ON" in cs.upper():
                        data["seller_name"] = cs
                        break
            if "BUYER:" in joined.upper() and not data["buyer_name"]:
                for cell in row:
                    cs = str(cell or "").strip()
                    if "SAM" in cs.upper() or "INVESTMENT" in cs.upper():
                        data["buyer_name"] = cs
                        break
            if "Contract No" in joined:
                for i, cell in enumerate(row):
                    cs = str(cell or "").strip()
                    if "IPO" in cs.upper() or (i > 0 and "Contract No" in str(row[i - 1] or "") and cs):
                        if "DATE" not in cs.upper():
                            data["contract_no"] = cs
                            data["po_no"] = cs
                    m_dt = re.search(r"DATE:\s*(.+)", cs, re.I)
                    if m_dt:
                        data["contract_date"] = m_dt.group(1).strip()
            if "Vessel:" in joined:
                for cell in row:
                    cs = str(cell or "").strip()
                    if cs and "Vessel" not in cs:
                        data["vessel_name"] = cs
                        break
            if "From:" in joined:
                for cell in row:
                    cs = str(cell or "").strip()
                    if cs and "From" not in cs:
                        data["port_of_loading"] = cs
                        break
            if "To:" in joined:
                for cell in row:
                    cs = str(cell or "").strip()
                    if cs and "To" not in cs:
                        data["port_of_discharge"] = cs
                        data["destination"] = cs
                        break

        header_idx = next(
            (
                i for i, row in enumerate(pack_sheet)
                if _find_column(row, r"Number of bags|Quantity")
                and _find_column(row, r"Unit Price")
                and _find_column(row, r"Total Amount")
            ),
            None,
        )
        if header_idx is not None:
            header = pack_sheet[header_idx]
            quantity_col = _find_column(header, r"Number of bags|Quantity")
            price_col = _find_column(header, r"Unit Price")
            total_col = _find_column(header, r"Total Amount")
            net_col = gross_col = None
            for subheader in pack_sheet[header_idx + 1 : min(header_idx + 4, len(pack_sheet))]:
                net_col = net_col if net_col is not None else _find_column(subheader, r"Net\.?\s*W")
                gross_col = gross_col if gross_col is not None else _find_column(subheader, r"Gross\.?\s*W")

            for row in pack_sheet[header_idx + 1 :]:
                quantity = _to_float(row[quantity_col]) if quantity_col is not None and quantity_col < len(row) else None
                total = _to_float(row[total_col]) if total_col is not None and total_col < len(row) else None
                if quantity is None or total is None:
                    continue
                data["quantity_cases"] = quantity
                data["unit_price"] = (
                    _to_float(row[price_col])
                    if price_col is not None and price_col < len(row)
                    else None
                )
                data["total_amount"] = total
                data["net_weight_kg"] = (
                    _to_float(row[net_col]) if net_col is not None and net_col < len(row) else None
                )
                data["gross_weight_kg"] = (
                    _to_float(row[gross_col]) if gross_col is not None and gross_col < len(row) else None
                )
                product_names = [
                    str(cell).strip()
                    for cell in row
                    if isinstance(cell, str)
                    and len(cell.strip()) > 5
                    and any(word in cell.upper() for word in ("MIX", "NUT", "MEMBER"))
                ]
                if product_names:
                    data["commodity_name"] = max(product_names, key=len)
                break

        data["shipper"] = data["seller_name"]
        data["consignee"] = data["buyer_name"]

    # TKX sheet: "Ngày phát hành" is the commercial invoice issue date.
    tkx_sheet = sheets.get("TKX") or []
    for row in tkx_sheet:
        joined = " ".join(str(v).strip() for v in row if v is not None and str(v).strip())
        if re.search(r"ngày\s*phát\s*hành", joined, re.I):
            data["invoice_date"] = _date_from_day_month_year(joined)
            if data["invoice_date"]:
                break

    # Parse BBD.xlsx and Shelf life.xlsx (CO list theo lot).
    if "Sheet4" in sheets or "Shelf Life List" in sheets or doc_type == "co_lot_list":
        for sname, rows in sheets.items():
            header_row_idx = next(
                (
                    i for i, row in enumerate(rows)
                    if _find_column(row, r"Manufacture Date|Product Date")
                    and _find_column(row, r"Best Before Date")
                ),
                None,
            )
            header = rows[header_row_idx] if header_row_idx is not None else []
            manufacture_col = _find_column(header, r"Manufacture Date|Product Date")
            best_before_col = _find_column(header, r"Best Before Date")
            lot_col = _find_column(header, r"Lot(?:/Batch)?(?:\s*Number)?")
            quantity_col = _find_column(header, r"Vendor Pack Sold|Quantity")
            description_col = _find_column(header, r"Description of Goods|Description")

            for r_idx, row in enumerate(rows, start=1):
                joined = " | ".join(str(v).strip() for v in row if v is not None and str(v).strip())
                if not joined:
                    continue
                if "PO#:" in joined:
                    m = re.search(r"PO#:\s*\|\s*([^\s|]+)", joined)
                    if m:
                        data["po_no"] = m.group(1)
                if "Seller:" in joined and not data["seller_name"]:
                    data["seller_name"] = joined.split("Seller:", 1)[1].strip()
                if "Buyer:" in joined and not data["buyer_name"]:
                    data["buyer_name"] = joined.split("Buyer:", 1)[1].strip()
                if header_row_idx is not None and r_idx - 1 > header_row_idx:
                    if manufacture_col is not None and not data["manufacture_date"]:
                        data["manufacture_date"] = _date_from_columns(row, manufacture_col) or _date_from_value(
                            row[manufacture_col] if manufacture_col < len(row) else ""
                        )
                    if best_before_col is not None and not data["best_before_date"]:
                        data["best_before_date"] = _date_from_columns(row, best_before_col) or _date_from_value(
                            row[best_before_col] if best_before_col < len(row) else ""
                        )
                    if lot_col is not None and lot_col < len(row) and row[lot_col]:
                        lot = str(row[lot_col]).strip()
                        data["lot_numbers"] = list(dict.fromkeys([*data["lot_numbers"], lot]))
                    if (
                        description_col is not None
                        and description_col < len(row)
                        and row[description_col]
                        and not data["commodity_name"]
                    ):
                        data["commodity_name"] = str(row[description_col]).strip()
                    if quantity_col is not None and quantity_col < len(row):
                        quantity = _to_float(row[quantity_col])
                        if quantity is not None:
                            data["quantity_cases"] = quantity

                if "Shelf" in sname:
                    for cell in row:
                        cs = str(cell or "").strip()
                        m_ctns = re.search(r"([\d,]+)\s*CTNS", cs, re.I)
                        if m_ctns:
                            data["quantity_cases"] = _to_float(m_ctns.group(1))
                        m_inv = re.search(r"(EX\d{4}-\d+(?:/MP\d)?)", cs, re.I)
                        if m_inv and not data["invoice_no"]:
                            data["invoice_no"] = m_inv.group(1)
                        m_container = re.search(r"\b[A-Z]{4}\d{7}\b", cs, re.I)
                        if m_container:
                            data["container_no"] = m_container.group(0).upper()
                        if re.search(r"^Vessel$", cs, re.I):
                            data["vessel_name"] = str(row[row.index(cell) + 1] or "").strip()
                        if re.search(r"^ETD:?$", cs, re.I):
                            data["departure_date"] = str(row[row.index(cell) + 1] or "").strip()

    expected_fields = {
        "excel_inv_pl": ("contract_no", "invoice_no", "quantity_cases", "unit_price", "total_amount", "commodity_name"),
        "co_lot_list": ("manufacture_date", "best_before_date", "lot_numbers", "quantity_cases"),
    }.get(doc_type, ())
    missing_fields = [key for key in expected_fields if not data.get(key)]
    if missing_fields:
        data["parse_warnings"].append(
            "Workbook đọc được nhưng chưa trích xuất đủ trường: " + ", ".join(missing_fields)
        )
        return data, "PARSE_PARTIAL", "\n".join(preview_lines[:60])
    return data, "OK", "\n".join(preview_lines[:60])
