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


def _parse_generic_trade_workbook(sheets: dict[str, list[list[Any]]], data: dict[str, Any]) -> None:
    """Extract trade fields from Dollarama / Dan-D Food / Loblaw Contract, PKL, and P Inv workbooks."""
    preferred_order = [
        "Invoice TP", "Invoice  ", "Inv", "Pack-Inv", "plist", "Plist", "CONTRACT", "Contract", "BK-HD", "BK-HD "
    ]
    ordered_sheets = [sheets[s] for s in preferred_order if s in sheets]
    for sname, rows in sheets.items():
        if sname not in preferred_order and "plist (3)" not in sname.lower():
            ordered_sheets.append(rows)

    for rows in ordered_sheets:
        for row in rows:
            cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if not cells:
                continue
            joined = " | ".join(cells)

            if not data["invoice_no"]:
                m_inv = re.search(r"\b(?:No\.\s*)?(EX\d{4}-\d+(?:/MP\d+)?)\b", joined, re.I)
                if m_inv:
                    data["invoice_no"] = m_inv.group(1).upper()

            if not data["contract_no"]:
                m_sodo = re.search(r"\b((?:SODO|SO)\s*\d{4}\.\d+)\b", joined, re.I)
                if m_sodo:
                    data["contract_no"] = m_sodo.group(1).replace(" ", "")

            for idx, c in enumerate(cells):
                cu = c.upper()
                if cu in ("P.O.#", "P.O#", "PO#", "PO NO", "PO NO.") and idx + 1 < len(cells):
                    po_val = cells[idx + 1]
                    if po_val and po_val not in data["po_numbers"] and re.search(r"\d{4,}", po_val):
                        data["po_numbers"].append(po_val)
                if any(k in cu for k in ("SHIPPER", "BENIFICIARY", "BENEFICIARY", "SELLER")) and not data["seller_name"]:
                    for candidate in cells[idx + 1 :]:
                        if "DAN ON" in candidate.upper():
                            data["seller_name"] = candidate
                            break
                if any(k in cu for k in ("APPLICANT", "CONSIGNEE", "BUYER")) and not data["buyer_name"]:
                    for candidate in cells[idx + 1 :]:
                        if any(k in candidate.upper() for k in ("DOLLARAMA", "DAN-D", "LONDON DRUGS", "LOBLAW", "SAM")):
                            data["buyer_name"] = candidate
                            break
                if "CONSIGNEE" in cu and not data["consignee"]:
                    for candidate in cells[idx + 1 :]:
                        if len(candidate) > 3:
                            data["consignee"] = candidate
                            break
                if ("MEANS OF TRANSPORT" in cu or "MEAN OF TRANSPORT" in cu) and not data["vessel_name"] and idx + 1 < len(cells):
                    data["vessel_name"] = cells[idx + 1].lstrip(": ").strip()
                if cu in ("FROM", "FROM:") and not data["port_of_loading"] and idx + 1 < len(cells):
                    data["port_of_loading"] = cells[idx + 1].lstrip(": ").strip()
                if cu in ("TO", "TO:") and not data["port_of_discharge"] and idx + 1 < len(cells):
                    val = cells[idx + 1].lstrip(": ").strip()
                    data["port_of_discharge"] = val
                    data["destination"] = val
                if "CONTAINER/SEAL" in cu and idx + 1 < len(cells):
                    m_cs = re.search(r"\b([A-Z]{4}\d{7})\s*/\s*([A-Z0-9\-]{5,20})", cells[idx + 1], re.I)
                    if m_cs:
                        data["container_no"] = m_cs.group(1).upper()
                        data["seal_no"] = m_cs.group(2).upper()

        # Find tabular totals / lines
        header_idx = next(
            (
                i for i, row in enumerate(rows)
                if _find_column(row, r"Quantity|Qty\s*\(cs\)") is not None
                and (_find_column(row, r"Description") is not None or _find_column(row, r"Amount|N\.W\.|Net weight") is not None)
            ),
            None,
        )
        if header_idx is not None:
            header = rows[header_idx]
            qty_col = _find_column(header, r"Quantity|Qty\s*\(cs\)")
            desc_col = _find_column(header, r"Description")
            price_col = _find_column(header, r"Unit\s*Price|USD/Case|Price")
            amt_col = _find_column(header, r"Total\s*Amount|Amount")
            nw_col = _find_column(header, r"Net\s*weight|N\.W\.")
            gw_col = _find_column(header, r"Gross\s*weight|G\.W\.")
            po_col = _find_column(header, r"P\.?O\.?#?")

            qty_sum = 0.0
            amt_sum = 0.0
            nw_sum = 0.0
            gw_sum = 0.0
            names: list[str] = []
            for row in rows[header_idx + 1 :]:
                row_txt = " ".join(str(v or "") for v in row).upper()
                if "TOTAL" in row_txt:
                    if qty_col is not None and qty_col < len(row):
                        t_q = _to_float(row[qty_col])
                        if t_q:
                            qty_sum = t_q
                    if amt_col is not None and amt_col < len(row):
                        t_a = _to_float(row[amt_col])
                        if t_a:
                            amt_sum = t_a
                    if nw_col is not None and nw_col < len(row):
                        t_n = _to_float(row[nw_col])
                        if t_n:
                            nw_sum = t_n
                    if gw_col is not None and gw_col < len(row):
                        t_g = _to_float(row[gw_col])
                        if t_g:
                            gw_sum = t_g
                    break
                q_val = _to_float(row[qty_col]) if qty_col is not None and qty_col < len(row) else None
                if q_val is None or q_val <= 0:
                    continue
                qty_sum += q_val
                if amt_col is not None and amt_col < len(row):
                    a_val = _to_float(row[amt_col])
                    if a_val:
                        amt_sum += a_val
                if nw_col is not None and nw_col < len(row):
                    n_val = _to_float(row[nw_col])
                    if n_val:
                        nw_sum += n_val
                if gw_col is not None and gw_col < len(row):
                    g_val = _to_float(row[gw_col])
                    if g_val:
                        gw_sum += g_val
                if price_col is not None and price_col < len(row) and data["unit_price"] is None:
                    data["unit_price"] = _to_float(row[price_col])
                if desc_col is not None and desc_col < len(row) and row[desc_col]:
                    d_str = str(row[desc_col]).strip()
                    if len(d_str) > 4 and d_str not in names:
                        names.append(d_str)
                if po_col is not None and po_col < len(row) and row[po_col]:
                    p_str = str(row[po_col]).strip()
                    if re.search(r"\d{5,}", p_str) and p_str not in data["po_numbers"]:
                        data["po_numbers"].append(p_str)

            if qty_sum > 0 and data["quantity_cases"] is None:
                data["quantity_cases"] = round(qty_sum, 2)
            if amt_sum > 0 and data["total_amount"] is None:
                data["total_amount"] = round(amt_sum, 2)
            if nw_sum > 0 and data["net_weight_kg"] is None:
                data["net_weight_kg"] = round(nw_sum, 2)
            if gw_sum > 0 and data["gross_weight_kg"] is None:
                data["gross_weight_kg"] = round(gw_sum, 2)
            if names and not data["commodity_name"]:
                data["commodity_name"] = "; ".join(names)

    if data["po_numbers"] and not data["po_no"]:
        data["po_no"] = "; ".join(data["po_numbers"])
    if not data["contract_no"] and data["invoice_no"]:
        data["contract_no"] = data["invoice_no"]
    if not data["shipper"] and data["seller_name"]:
        data["shipper"] = data["seller_name"]
    if not data["consignee"] and data["buyer_name"]:
        data["consignee"] = data["buyer_name"]


def _parse_lot_code_list(rows: list[list[Any]], data: dict[str, Any]) -> None:
    lots: list[str] = list(data.get("lot_numbers") or [])
    qty_sum = 0.0
    for row in rows:
        joined = " | ".join(str(v).strip() for v in row if v is not None and str(v).strip())
        if not joined:
            continue
        m_inv = re.search(r"\b(EX\d{4}-\d+(?:/MP\d+)?)\b", joined, re.I)
        if m_inv and not data["invoice_no"]:
            data["invoice_no"] = m_inv.group(1).upper()
        m_c = re.search(r"\b([A-Z]{4}\d{7})\b", joined)
        if m_c and not data["container_no"]:
            data["container_no"] = m_c.group(1).upper()
        for cell in row:
            cs = str(cell or "").strip()
            if re.fullmatch(r"\d{7,10}", cs) and cs not in lots:
                lots.append(cs)
            if not data["manufacture_date"]:
                d = _date_from_value(cs) or _date_from_day_month_year(cs)
                if d and d.startswith("2026"):
                    data["manufacture_date"] = d
            if not data["best_before_date"]:
                d = _date_from_value(cs) or _date_from_day_month_year(cs)
                if d and (d.startswith("2027") or d.startswith("2028")):
                    data["best_before_date"] = d
    if lots:
        data["lot_numbers"] = lots
    if qty_sum > 0 and data["quantity_cases"] is None:
        data["quantity_cases"] = qty_sum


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

    if not data["invoice_no"] and ("Pack-Inv" in sheets or "Plist" in sheets or "plist" in sheets or "Inv" in sheets or "Invoice TP" in sheets or "Invoice  " in sheets or "CONTRACT" in sheets or "Contract" in sheets):
        _parse_generic_trade_workbook(sheets, data)

    # Parse BBD.xlsx and Shelf life.xlsx (CO list theo lot).
    if "Sheet4" in sheets or "Shelf Life List" in sheets or "LOT CODE LIST" in sheets or doc_type == "co_lot_list":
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

    if "LOT CODE LIST" in sheets and doc_type == "co_lot_list":
        _parse_lot_code_list(sheets["LOT CODE LIST"], data)

    expected_fields = {
        "excel_inv_pl": ("contract_no", "invoice_no", "quantity_cases", "unit_price", "total_amount", "commodity_name"),
        "co_lot_list": ("manufacture_date", "best_before_date", "lot_numbers", "quantity_cases"),
    }.get(doc_type, ())
    if doc_type == "contract_word":
        expected_fields = ("contract_no", "seller_name", "buyer_name")
    missing_fields = [key for key in expected_fields if not data.get(key)]
    if missing_fields:
        data["parse_warnings"].append(
            "Workbook đọc được nhưng chưa trích xuất đủ trường: " + ", ".join(missing_fields)
        )
        return data, "PARSE_PARTIAL", "\n".join(preview_lines[:60])
    return data, "OK", "\n".join(preview_lines[:60])
