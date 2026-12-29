"""Offline Excel (.xls / .xlsx) parser for Contract, Invoice-PL, BBD, and Shelf Life."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl
import xlrd

from .common_fields import add_container_seal_pair, add_lot_row, normalize_doc_ref
from .models import empty_extracted


_MONTHS = {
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


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _strict_number(val: Any) -> float | None:
    """Parse only genuine numeric cells; ignore sentences like '2946 CTNS ...'."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not re.fullmatch(r"\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?", s):
        return None
    return float(s.replace(",", ""))


def _clean_po_number(token: str) -> str:
    value = token.strip().strip(".,;:|& ")
    value = re.sub(r"\.0+$", "", value)
    return value


def _extract_po_numbers(value: Any) -> list[str]:
    text = str(value or "")
    found: list[str] = []
    pattern = re.compile(
        r"(?:P\.?\s*O\.?\s*(?:#|NO\.?|NUMBER)?|PO#|P\.O\.#)"
        r"\s*(?:[:#|]\s*)*([0-9][0-9&,\-.\s|]*)",
        re.I,
    )
    for match in pattern.finditer(text):
        for token in re.findall(r"\d{5,}", match.group(1)):
            cleaned = _clean_po_number(token)
            if cleaned and cleaned not in found:
                found.append(cleaned)
    return found


def _next_cell_value(cell: str, cells: list[str], index: int) -> str:
    if ":" in cell:
        inline = cell.split(":", 1)[1].strip()
        if inline:
            return inline
    for candidate in cells[index + 1 :]:
        if candidate:
            return candidate
    return ""


def _to_iso_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 20000 <= float(value) <= 80000:
            return (date(1899, 12, 30) + timedelta(days=float(value))).isoformat()
        return ""
    text = str(value or "").strip()
    if not text:
        return ""
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        serial = float(text)
        if 20000 <= serial <= 80000:
            return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()
        return ""
    m = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    m = re.search(r"(\d{1,2})[\s/-]+([A-Za-z]{3})[A-Za-z]*\.?[\s,/-]+(\d{2,4})", text)
    if m:
        month = _MONTHS.get(m.group(2).upper())
        year = int(m.group(3))
        if year < 100:
            year += 2000
        day = int(m.group(1))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    m = re.search(r"([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2}),?\s+(\d{2,4})", text)
    if m:
        month = _MONTHS.get(m.group(1).upper())
        year = int(m.group(3))
        if year < 100:
            year += 2000
        day = int(m.group(2))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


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
        rows = [
            [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            for r in range(1, ws.max_row + 1)
        ]
        out[name] = rows
    return out


def _trim_empty_preview_edges(rows: list[list[Any]]) -> list[list[Any]]:
    while rows and all(value in (None, "") for value in rows[-1]):
        rows.pop()
    width = 0
    for row in rows:
        last = len(row)
        while last > 0 and row[last - 1] in (None, ""):
            last -= 1
        width = max(width, last)
    return [row[:width] for row in rows]


def read_excel_preview(path: Path) -> dict[str, Any]:
    """Read the full local-only workbook preview, including legacy XLS files."""
    sheets: list[dict[str, Any]] = []

    if path.suffix.lower() == ".xls":
        workbook = xlrd.open_workbook(str(path), on_demand=True)
        try:
            for sheet in workbook.sheets():
                rows = [
                    [
                        sheet.cell_value(row_index, col_index)
                        for col_index in range(sheet.ncols)
                    ]
                    for row_index in range(sheet.nrows)
                ]
                sheets.append(
                    {"name": sheet.name, "rows": _trim_empty_preview_edges(rows)}
                )
        finally:
            workbook.release_resources()
        return {
            "sheets": sheets,
            "truncated": False,
            "row_limit": None,
            "column_limit": None,
        }

    workbook = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        for sheet in workbook.worksheets:
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            sheets.append(
                {"name": sheet.title, "rows": _trim_empty_preview_edges(rows)}
            )
    finally:
        workbook.close()
    return {
        "sheets": sheets,
        "truncated": False,
        "row_limit": None,
        "column_limit": None,
    }


def _parse_generic_trade_workbook(
    sheets: dict[str, list[list[Any]]], data: dict[str, Any]
) -> None:
    """Extract trade fields from Dollarama / Dan-D Food / Loblaw Contract, PKL, and P Inv workbooks."""
    preferred_order = [
        "Invoice TP",
        "Invoice  ",
        "Inv",
        "Pack-Inv",
        "plist",
        "Plist",
        "CONTRACT",
        "Contract",
        "BK-HD",
        "BK-HD ",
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
            for po_value in _extract_po_numbers(joined):
                if po_value not in data["po_numbers"]:
                    data["po_numbers"].append(po_value)

            if not data["invoice_no"]:
                m_inv = re.search(
                    r"\b(?:No\.\s*)?(EX\d{4}-\d+(?:/MP\d+)?)\b", joined, re.I
                )
                if m_inv:
                    data["invoice_no"] = m_inv.group(1).upper()

            if not data["contract_no"]:
                m_sodo = re.search(r"\b((?:SODO|SO)\s*\d{4}\.\d+)\b", joined, re.I)
                if m_sodo:
                    data["contract_no"] = m_sodo.group(1).replace(" ", "")

            for idx, c in enumerate(cells):
                cu = c.upper()
                if cu in ("P.O.#", "P.O#", "PO#", "PO NO", "PO NO.") and idx + 1 < len(
                    cells
                ):
                    po_val = _clean_po_number(cells[idx + 1])
                    if (
                        po_val
                        and po_val not in data["po_numbers"]
                        and re.search(r"\d{4,}", po_val)
                    ):
                        data["po_numbers"].append(po_val)
                if "APPLICANT" in cu and not data["applicant"]:
                    applicant = _next_cell_value(c, cells, idx)
                    if applicant:
                        data["applicant"] = applicant
                if (
                    any(
                        k in cu
                        for k in ("SHIPPER", "BENIFICIARY", "BENEFICIARY", "SELLER")
                    )
                    and not data["seller_name"]
                ):
                    for candidate in cells[idx + 1 :]:
                        if "DAN ON" in candidate.upper():
                            data["seller_name"] = candidate
                            break
                if (
                    any(k in cu for k in ("APPLICANT", "CONSIGNEE", "BUYER"))
                    and not data["buyer_name"]
                ):
                    for candidate in cells[idx + 1 :]:
                        if any(
                            k in candidate.upper()
                            for k in (
                                "DOLLARAMA",
                                "DAN-D",
                                "LONDON DRUGS",
                                "LONDON DRUG",
                                "LOBLAW",
                                "SAM",
                            )
                        ):
                            data["buyer_name"] = candidate
                            break
                if "CONSIGNEE" in cu and not data["consignee"]:
                    for candidate in cells[idx + 1 :]:
                        if len(candidate) > 3:
                            data["consignee"] = candidate
                            break
                if "MEANS OF TRANSPORT" in cu or "MEAN OF TRANSPORT" in cu:
                    transport = _next_cell_value(c, cells, idx).lstrip(": ").strip()
                    if transport:
                        data["means_of_transport"] = transport
                        if not data["vessel_name"]:
                            data["vessel_name"] = transport
                if cu in ("VESSEL:", "VESSEL") or cu.startswith("VESSEL:"):
                    vessel = _next_cell_value(c, cells, idx).strip()
                    if vessel and not data["vessel_name"]:
                        data["vessel_name"] = vessel
                    if vessel and not data["means_of_transport"]:
                        data["means_of_transport"] = vessel
                if re.search(r"\bETD\b", cu) and not data["etd"]:
                    etd_date = _to_iso_date(_next_cell_value(c, cells, idx))
                    if etd_date:
                        data["etd"] = etd_date
                if (
                    cu in ("FROM", "FROM:")
                    and not data["port_of_loading"]
                    and idx + 1 < len(cells)
                ):
                    data["port_of_loading"] = cells[idx + 1].lstrip(": ").strip()
                if (
                    cu in ("TO", "TO:")
                    and not data["port_of_discharge"]
                    and idx + 1 < len(cells)
                ):
                    val = cells[idx + 1].lstrip(": ").strip()
                    data["port_of_discharge"] = val
                    data["destination"] = val
                if (
                    "CONTAINER/SEAL" in cu or "CONTAINER NO" in cu or "CNTR" in cu
                ) and idx + 1 < len(cells):
                    for m_cs in re.finditer(
                        r"\b([A-Z]{4}\d{7})\s*(?:/|\s+)\s*([A-Z0-9][A-Z0-9\-]{4,19})\b",
                        cells[idx + 1],
                        re.I,
                    ):
                        add_container_seal_pair(
                            data, m_cs.group(1), m_cs.group(2)
                        )
            for m_pair_any in re.finditer(
                r"\b([A-Z]{4}\d{7})\s*/\s*([A-Z0-9][A-Z0-9\-]{4,19})\b",
                joined,
                re.I,
            ):
                add_container_seal_pair(
                    data, m_pair_any.group(1), m_pair_any.group(2)
                )

        # Find tabular totals / lines
        header_idx = next(
            (
                i
                for i, row in enumerate(rows)
                if _find_column(row, r"Quantity|Qty\s*\(cs\)|Number\s+of\s+case")
                is not None
                and (
                    _find_column(row, r"Description") is not None
                    or _find_column(row, r"Amount|N\.W\.|Net weight") is not None
                )
            ),
            None,
        )
        if header_idx is not None:
            header = rows[header_idx]
            header_rows = [
                rows[i] for i in range(header_idx, min(header_idx + 4, len(rows)))
            ]

            def _find_header_col(pattern: str) -> int | None:
                for header_row in header_rows:
                    index = _find_column(header_row, pattern)
                    if index is not None:
                        return index
                return None

            qty_col = _find_column(header, r"Quantity|Qty\s*\(cs\)|Number\s+of\s+case")
            desc_col = _find_column(header, r"Description")
            price_col = _find_header_col(
                r"Unit\s*Price|USD\s*/?\s*Case|USD\s*/?\s*Each|USD\s*/?\s*Piece"
            )
            amt_col = _find_header_col(r"Total\s*Amount|^Amount$|^USD$")
            if amt_col is not None and price_col is not None and amt_col == price_col:
                for header_row in header_rows:
                    for c_idx in range(price_col + 1, len(header_row)):
                        if str(header_row[c_idx] or "").strip().upper() == "USD":
                            amt_col = c_idx
                            break
                    if amt_col != price_col:
                        break
            nw_col = _find_header_col(r"Net\.?\s*W|Net\s*weight|N\.W\.")
            gw_col = _find_header_col(r"Gross\.?\s*W|Gross\s*weight|G\.W\.")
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
                        t_q = _strict_number(row[qty_col])
                        if t_q:
                            qty_sum = t_q
                    if amt_col is not None and amt_col < len(row):
                        t_a = _strict_number(row[amt_col])
                        if t_a:
                            amt_sum = t_a
                    if nw_col is not None and nw_col < len(row):
                        t_n = _strict_number(row[nw_col])
                        if t_n:
                            nw_sum = t_n
                    if gw_col is not None and gw_col < len(row):
                        t_g = _strict_number(row[gw_col])
                        if t_g:
                            gw_sum = t_g
                    break
                if desc_col is not None and desc_col < len(row):
                    row_desc = ""
                    for c_idx in range(desc_col, min(len(row), desc_col + 3)):
                        candidate = str(row[c_idx] or "").strip()
                        if (
                            len(candidate) > 4
                            and not re.match(r"^\d[\w./-]*$", candidate)
                            and any(ch.islower() for ch in candidate)
                        ):
                            row_desc = candidate
                            break
                    if not row_desc:
                        continue
                else:
                    row_desc = ""
                q_val = (
                    _strict_number(row[qty_col])
                    if qty_col is not None and qty_col < len(row)
                    else None
                )
                if q_val is None or q_val <= 0:
                    continue
                qty_sum += q_val
                if amt_col is not None and amt_col < len(row):
                    a_val = _strict_number(row[amt_col])
                    if a_val:
                        amt_sum += a_val
                if nw_col is not None and nw_col < len(row):
                    n_val = _strict_number(row[nw_col])
                    if n_val:
                        nw_sum += n_val
                if gw_col is not None and gw_col < len(row):
                    g_val = _strict_number(row[gw_col])
                    if g_val:
                        gw_sum += g_val
                if (
                    price_col is not None
                    and price_col < len(row)
                    and data["unit_price"] is None
                ):
                    data["unit_price"] = _strict_number(row[price_col])
                if row_desc:
                    if row_desc not in names:
                        names.append(row_desc)
                if po_col is not None and po_col < len(row) and row[po_col]:
                    p_str = _clean_po_number(str(row[po_col]))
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

    if data["po_numbers"]:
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
        joined = " | ".join(
            str(v).strip() for v in row if v is not None and str(v).strip()
        )
        if not joined:
            continue
        m_inv = re.search(r"\b(EX\d{4}-\d+(?:/MP\d+)?)\b", joined, re.I)
        if m_inv and not data["invoice_no"]:
            data["invoice_no"] = m_inv.group(1).upper()
        m_c = re.search(r"\b([A-Z]{4}\d{7})\b", joined)
        if m_c:
            add_container_seal_pair(data, m_c.group(1))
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
        sheets = (
            _read_xls_sheets(path)
            if path.suffix.lower() == ".xls"
            else _read_xlsx_sheets(path)
        )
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
            joined = " ".join(
                str(v).strip() for v in row if v is not None and str(v).strip()
            )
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
                    if "IPO" in cs.upper() or (
                        i > 0 and "Contract No" in str(row[i - 1] or "") and cs
                    ):
                        if "DATE" not in cs.upper():
                            contract_value = normalize_doc_ref(cs)
                            data["contract_no"] = contract_value
                            data["po_no"] = contract_value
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

        header_pattern = r"Number of (?:bags|cartons|ctns|cases)|Quantity|Qty"
        header_idx = next(
            (
                i
                for i, row in enumerate(pack_sheet)
                if _find_column(row, header_pattern)
                and _find_column(row, r"Unit Price")
                and _find_column(row, r"Total Amount")
            ),
            None,
        )
        if header_idx is not None:
            header = pack_sheet[header_idx]
            quantity_col = _find_column(header, header_pattern)
            price_col = _find_column(header, r"Unit Price")
            total_col = _find_column(header, r"Total Amount")
            description_col = _find_column(header, r"Description")
            net_col = gross_col = None
            for subheader in pack_sheet[
                header_idx + 1 : min(header_idx + 4, len(pack_sheet))
            ]:
                net_col = (
                    net_col
                    if net_col is not None
                    else _find_column(subheader, r"Net\.?\s*W")
                )
                gross_col = (
                    gross_col
                    if gross_col is not None
                    else _find_column(subheader, r"Gross\.?\s*W")
                )

            quantity_sum = 0.0
            total_sum = 0.0
            net_sum = 0.0
            gross_sum = 0.0
            total_row_values: dict[str, float] = {}
            product_names: list[str] = []

            for row in pack_sheet[header_idx + 1 :]:
                joined = " ".join(
                    str(cell).strip() for cell in row if cell is not None and str(cell).strip()
                )
                if not joined:
                    continue
                row_cells = [
                    str(cell).strip() for cell in row if cell is not None and str(cell).strip()
                ]
                is_total_row = any(
                    cell.casefold() in {"total", "tổng cộng", "tong cong"}
                    for cell in row_cells[:2]
                )
                if is_total_row:
                    for key, col in (
                        ("quantity", quantity_col),
                        ("total", total_col),
                        ("net", net_col),
                        ("gross", gross_col),
                    ):
                        if col is not None and col < len(row):
                            value = _strict_number(row[col])
                            if value is None:
                                value = _to_float(row[col])
                            if value is not None:
                                total_row_values[key] = value
                    break

                quantity = (
                    _strict_number(row[quantity_col])
                    if quantity_col is not None and quantity_col < len(row)
                    else None
                )
                total = (
                    _strict_number(row[total_col])
                    if total_col is not None and total_col < len(row)
                    else None
                )
                price = (
                    _strict_number(row[price_col])
                    if price_col is not None and price_col < len(row)
                    else None
                )
                net = (
                    _strict_number(row[net_col])
                    if net_col is not None and net_col < len(row)
                    else None
                )
                gross = (
                    _strict_number(row[gross_col])
                    if gross_col is not None and gross_col < len(row)
                    else None
                )
                if quantity is not None and quantity > 0:
                    quantity_sum += quantity
                if total is not None and total > 0:
                    total_sum += total
                if net is not None and net > 0:
                    net_sum += net
                if gross is not None and gross > 0:
                    gross_sum += gross
                if price is not None and data["unit_price"] is None:
                    data["unit_price"] = price

                description = ""
                if description_col is not None and description_col < len(row):
                    description = " ".join(str(row[description_col] or "").split())
                if not description or not any(
                    word in description.upper() for word in ("MIX", "NUT", "MEMBER")
                ):
                    candidates = [
                        " ".join(str(cell).split())
                        for cell in row
                        if isinstance(cell, str)
                        and len(str(cell).strip()) > 5
                        and any(
                            word in str(cell).upper()
                            for word in (
                                "MIX",
                                "NUT",
                                "MEMBER",
                                "CASHEW",
                                "PISTACHIO",
                            )
                        )
                    ]
                    if candidates:
                        description = max(candidates, key=len)
                if (
                    len(description) > 5
                    and any(
                        word in description.upper()
                        for word in ("MIX", "NUT", "MEMBER", "CASHEW", "PISTACHIO")
                    )
                    and description not in product_names
                ):
                    product_names.append(description)

            if total_row_values:
                for key, label, row_sum, data_key in (
                    ("quantity", "quantity_cases", quantity_sum, "quantity_cases"),
                    ("total", "total_amount", total_sum, "total_amount"),
                    ("net", "net_weight_kg", net_sum, "net_weight_kg"),
                    ("gross", "gross_weight_kg", gross_sum, "gross_weight_kg"),
                ):
                    declared = total_row_values.get(key)
                    if declared is None:
                        continue
                    if row_sum > 0 and abs(declared - row_sum) > 0.01:
                        data["parse_warnings"].append(
                            f"Dòng TOTAL lệch tổng các dòng hàng ({label}): "
                            f"TOTAL={declared}, tổng dòng={round(row_sum, 2)}."
                        )
            # Multi-container workbooks: trust declared TOTAL row over line sums.
            if total_row_values.get("quantity", 0) > 0:
                data["quantity_cases"] = round(float(total_row_values["quantity"]), 2)
            elif quantity_sum > 0:
                data["quantity_cases"] = round(quantity_sum, 2)
            if total_row_values.get("total", 0) > 0:
                data["total_amount"] = round(float(total_row_values["total"]), 2)
            elif total_sum > 0:
                data["total_amount"] = round(total_sum, 2)
            if total_row_values.get("net", 0) > 0:
                data["net_weight_kg"] = round(float(total_row_values["net"]), 2)
            elif net_sum > 0:
                data["net_weight_kg"] = round(net_sum, 2)
            if total_row_values.get("gross", 0) > 0:
                data["gross_weight_kg"] = round(float(total_row_values["gross"]), 2)
            elif gross_sum > 0:
                data["gross_weight_kg"] = round(gross_sum, 2)
            if product_names and not data["commodity_name"]:
                data["commodity_name"] = "; ".join(product_names)

        data["shipper"] = data["seller_name"]
        data["consignee"] = data["buyer_name"]

    # TKX sheet: "Ngày phát hành" is the commercial invoice issue date.
    tkx_sheet = sheets.get("TKX") or []
    for row in tkx_sheet:
        joined = " ".join(
            str(v).strip() for v in row if v is not None and str(v).strip()
        )
        if re.search(r"ngày\s*phát\s*hành", joined, re.I):
            data["invoice_date"] = _date_from_day_month_year(joined)
            if data["invoice_date"]:
                break

    if not data["invoice_no"] and (
        "Pack-Inv" in sheets
        or "Plist" in sheets
        or "plist" in sheets
        or "Inv" in sheets
        or "Invoice TP" in sheets
        or "Invoice  " in sheets
        or "CONTRACT" in sheets
        or "Contract" in sheets
    ):
        _parse_generic_trade_workbook(sheets, data)

    # Parse BBD.xlsx and Shelf life.xlsx (CO list theo lot).
    if (
        "Sheet4" in sheets
        or "Shelf Life List" in sheets
        or "LOT CODE LIST" in sheets
        or doc_type == "co_lot_list"
    ):
        lot_row_quantity_sum = 0.0
        has_lot_row_quantity = False
        for sname, rows in sheets.items():
            header_row_idx = next(
                (
                    i
                    for i, row in enumerate(rows)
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
                joined = " | ".join(
                    str(v).strip() for v in row if v is not None and str(v).strip()
                )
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
                    mfg = (
                        _date_from_columns(row, manufacture_col)
                        or _date_from_value(
                            row[manufacture_col] if manufacture_col < len(row) else ""
                        )
                        if manufacture_col is not None
                        else ""
                    )
                    bbd = (
                        _date_from_columns(row, best_before_col)
                        or _date_from_value(
                            row[best_before_col] if best_before_col < len(row) else ""
                        )
                        if best_before_col is not None
                        else ""
                    )
                    lot = (
                        str(row[lot_col]).strip()
                        if lot_col is not None and lot_col < len(row) and row[lot_col]
                        else ""
                    )
                    quantity = (
                        _to_float(row[quantity_col])
                        if quantity_col is not None and quantity_col < len(row)
                        else None
                    )
                    description = (
                        str(row[description_col]).strip()
                        if description_col is not None
                        and description_col < len(row)
                        and row[description_col]
                        else ""
                    )
                    if not description:
                        shelf_ctns = next(
                            (
                                _to_float(match.group(1))
                                for cell in row
                                if (match := re.search(r"([\d,]+)\s*CTNS", str(cell or ""), re.I))
                            ),
                            None,
                        )
                        if shelf_ctns is not None:
                            quantity = shelf_ctns

                    if any((mfg, bbd, lot)) or (
                        quantity is not None and quantity > 0
                    ):
                        add_lot_row(
                            data,
                            lot=lot,
                            manufacture_date=mfg,
                            best_before_date=bbd,
                            quantity_cases=quantity,
                            description=description,
                        )
                        if quantity is not None and quantity > 0:
                            lot_row_quantity_sum += quantity
                            has_lot_row_quantity = True
                        if description and not data["commodity_name"]:
                            data["commodity_name"] = description

                if "Shelf" in sname:
                    for cell in row:
                        cs = str(cell or "").strip()
                        m_inv = re.search(r"(EX\d{4}-\d+(?:/MP\d)?)", cs, re.I)
                        if m_inv and not data["invoice_no"]:
                            data["invoice_no"] = m_inv.group(1)
                        for container_match in re.finditer(
                            r"\b([A-Z]{4}\d{7})\b", cs, re.I
                        ):
                            add_container_seal_pair(
                                data, container_match.group(1)
                            )
                        if re.search(r"^Vessel$", cs, re.I):
                            data["vessel_name"] = str(
                                row[row.index(cell) + 1] or ""
                            ).strip()
                        if re.search(r"^ETD:?$", cs, re.I):
                            data["departure_date"] = str(
                                row[row.index(cell) + 1] or ""
                            ).strip()

        if has_lot_row_quantity and lot_row_quantity_sum > 0:
            data["quantity_cases"] = round(lot_row_quantity_sum, 2)

    if "LOT CODE LIST" in sheets and doc_type == "co_lot_list":
        _parse_lot_code_list(sheets["LOT CODE LIST"], data)

    if data["contract_no"]:
        data["contract_no"] = normalize_doc_ref(data["contract_no"])
    if data["po_no"]:
        data["po_no"] = normalize_doc_ref(data["po_no"])

    expected_fields = {
        "excel_inv_pl": (
            "contract_no",
            "invoice_no",
            "quantity_cases",
            "unit_price",
            "total_amount",
            "commodity_name",
        ),
        "co_lot_list": (
            "manufacture_date",
            "best_before_date",
            "lot_numbers",
            "quantity_cases",
        ),
    }.get(doc_type, ())
    if doc_type == "contract_word":
        expected_fields = ("contract_no", "seller_name", "buyer_name")
    missing_fields = [key for key in expected_fields if not data.get(key)]
    if missing_fields:
        data["parse_warnings"].append(
            "Workbook đọc được nhưng chưa trích xuất đủ trường: "
            + ", ".join(missing_fields)
        )
        return data, "PARSE_PARTIAL", "\n".join(preview_lines[:60])
    if any("Dòng TOTAL lệch" in warning for warning in data.get("parse_warnings", [])):
        return data, "PARSE_PARTIAL", "\n".join(preview_lines[:60])
    return data, "OK", "\n".join(preview_lines[:60])
