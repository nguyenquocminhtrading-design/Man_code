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

from .common_fields import (
    add_container_row,
    add_container_seal_pair,
    is_valid_seal,
    normalize_doc_ref,
    normalize_seal,
    warn_if_total_mismatch,
)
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


def _to_float(value: str) -> float | None:
    cleaned = value.replace(",", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    return float(m.group(0)) if m else None


def _parse_number_text(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"-?\d[\d,]*(?:\.\d+)?", text)
    if not match:
        return None
    return _to_float(match.group(0))


def _cell_own_text(cell: Any) -> str:
    """Join cell runs without inserting artificial spaces between runs."""
    paragraphs: list[str] = []
    for paragraph in cell.xpath("./w:p"):
        text = "".join(
            str(chunk) for chunk in paragraph.xpath(".//w:t/text()")
        )
        text = " ".join(text.replace("\xa0", " ").split())
        if text:
            paragraphs.append(text)
    return " ".join(paragraphs)


def _docx_paragraph_lines(document: Any) -> list[str]:
    """Reconstruct paragraphs with contiguous runs (fixes numbers split across runs)."""
    lines: list[str] = []
    for paragraph in document.element.xpath("//w:p"):
        text = "".join(
            str(chunk) for chunk in paragraph.xpath(".//w:t/text()")
        )
        text = " ".join(text.replace("\xa0", " ").split())
        if text:
            lines.append(text)
    return lines


def _docx_table_rows(document: Any) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    for table in document.element.xpath(".//w:tbl"):
        rows: list[list[str]] = []
        for row in table.xpath("./w:tr"):
            cells = [_cell_own_text(cell) for cell in row.xpath("./w:tc")]
            if any(cells):
                rows.append(cells)
        if rows:
            tables.append(rows)
    return tables


def _parse_number_from_row(row: list[str], col: int | None) -> float | None:
    if col is None or col >= len(row):
        return None
    return _parse_number_text(row[col])


def _parse_packing_list_tables(document: Any, data: dict[str, Any]) -> None:
    found_table = False

    for rows in _docx_table_rows(document):
        declared_qty: float | None = None
        declared_net: float | None = None
        declared_gross: float | None = None
        row_qty_sum = 0.0
        row_net_sum = 0.0
        row_gross_sum = 0.0
        has_row_qty = False
        has_row_net = False
        has_row_gross = False
        header_index: int | None = None
        columns: dict[str, int | None] = {}
        for index, row in enumerate(rows):
            upper_cells = [cell.upper() for cell in row]
            joined = " | ".join(upper_cells)
            if not (
                re.search(r"N\.?\s*W|NET\s*WEIGHT|NET\s*W", joined)
                and re.search(r"G\.?\s*W|GROSS\s*WEIGHT|GROSS\s*W", joined)
            ):
                continue
            if not re.search(r"QUANTITY|QTY|CARTON|CASE", joined):
                continue
            columns = {
                "container": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if re.search(r"CON(?:'|’|TAINER)|CNTR|SEAL", cell)
                    ),
                    None,
                ),
                "seal": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if "SEAL" in cell
                    ),
                    None,
                ),
                "description": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if re.search(r"DESCRIPTION|GOODS", cell)
                    ),
                    None,
                ),
                "quantity": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if re.search(r"QUANTITY|QTY|CARTON|CASE", cell)
                    ),
                    None,
                ),
                "net": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if re.search(r"N\.?\s*W|NET\s*WEIGHT|NET\s*W", cell)
                    ),
                    None,
                ),
                "gross": next(
                    (
                        i
                        for i, cell in enumerate(upper_cells)
                        if re.search(r"G\.?\s*W|GROSS\s*WEIGHT|GROSS\s*W", cell)
                    ),
                    None,
                ),
            }
            if columns["net"] is None or columns["gross"] is None:
                continue
            header_index = index
            break
        if header_index is None:
            continue
        found_table = True

        for row in rows[header_index + 1 :]:
            if not any(row):
                continue
            joined_upper = " | ".join(cell.upper() for cell in row)
            qty = _parse_number_from_row(row, columns["quantity"])
            net = _parse_number_from_row(row, columns["net"])
            gross = _parse_number_from_row(row, columns["gross"])
            if re.search(r"\bTOTAL\b|\bTỔNG\s*CỘNG\b", joined_upper):
                if qty is not None:
                    declared_qty = qty
                if net is not None:
                    declared_net = net
                if gross is not None:
                    declared_gross = gross
                continue
            if qty is not None and qty > 0:
                row_qty_sum += qty
                has_row_qty = True
            if net is not None and net > 0:
                row_net_sum += net
                has_row_net = True
            if gross is not None and gross > 0:
                row_gross_sum += gross
                has_row_gross = True

            container_text = (
                row[columns["container"]]
                if columns["container"] is not None
                and columns["container"] < len(row)
                else ""
            )
            seal_text = (
                row[columns["seal"]]
                if columns["seal"] is not None and columns["seal"] < len(row)
                else ""
            )
            if columns["seal"] == columns["container"]:
                seal_text = ""
            container_match = re.search(
                r"\b([A-Z]{4}\d{7})\b", container_text.upper()
            )
            container = container_match.group(1) if container_match else ""
            seal = ""
            if container:
                remaining = container_text.upper()[container_match.end() :]
                seal_match = re.search(r"[A-Z0-9][A-Z0-9-]{4,19}", remaining)
                if seal_match and is_valid_seal(seal_match.group(0)):
                    seal = normalize_seal(seal_match.group(0))
            if not seal and seal_text:
                seal_match = re.search(r"[A-Z0-9][A-Z0-9-]{4,19}", seal_text.upper())
                if seal_match and is_valid_seal(seal_match.group(0)):
                    seal = normalize_seal(seal_match.group(0))

            description = (
                row[columns["description"]]
                if columns["description"] is not None
                and columns["description"] < len(row)
                else ""
            )
            if not description and columns["description"] is None:
                description = ""
            add_container_row(
                data,
                container_no=container,
                seal_no=seal,
                quantity_cases=qty,
                net_weight_kg=net,
                gross_weight_kg=gross,
                description=description,
            )
            if description and not data["commodity_name"]:
                data["commodity_name"] = description

        computed_qty = round(row_qty_sum, 2) if has_row_qty else None
        computed_net = round(row_net_sum, 2) if has_row_net else None
        computed_gross = round(row_gross_sum, 2) if has_row_gross else None
        warn_if_total_mismatch(data, "Quantity", declared_qty, computed_qty)
        warn_if_total_mismatch(data, "N.W.", declared_net, computed_net)
        warn_if_total_mismatch(data, "G.W.", declared_gross, computed_gross)

        def _declared_or_computed(
            declared: float | None, computed: float | None
        ) -> float | None:
            # Multi-container tables: trust the declared TOTAL row over row sums.
            if declared is not None and declared > 0:
                return round(declared, 2)
            return computed

        total_qty = _declared_or_computed(declared_qty, computed_qty)
        total_net = _declared_or_computed(declared_net, computed_net)
        total_gross = _declared_or_computed(declared_gross, computed_gross)
        if total_qty is not None:
            data["quantity_cases"] = total_qty
        if total_net is not None:
            data["net_weight_kg"] = total_net
        if total_gross is not None:
            data["gross_weight_kg"] = total_gross

    if not found_table:
        return


def _parse_contract_fields(text: str, data: dict[str, Any]) -> None:
    """Extract Contract / IPO fields from Word contract documents (e.g. Report50001v10.docx)."""
    if not data["contract_no"]:
        m_c = re.search(
            r"CONTRACT\s*No\.?\s*[:\-]?\s*(IPO\s*\d{8,}|[A-Z0-9][A-Z0-9\-/]*)",
            text,
            re.I,
        )
        if not m_c:
            m_c = re.search(r"\b(IPO\s*\d{8,})\b", text, re.I)
        if m_c:
            data["contract_no"] = normalize_doc_ref(m_c.group(1))
            if not data["po_no"] and data["contract_no"].upper().startswith("IPO"):
                data["po_no"] = data["contract_no"]
    if not data["po_no"]:
        m_ipo = re.search(r"\b(IPO\s*\d{8,})\b", text, re.I)
        if m_ipo:
            data["po_no"] = normalize_doc_ref(m_ipo.group(1))
    if not data["contract_date"]:
        m_dt = re.search(r"Date\s*[:\-]?\s*\n?\s*(\d{1,2}[/-][A-Za-z]{3,9}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", text, re.I)
        if m_dt:
            data["contract_date"] = m_dt.group(1).strip()
    if not data["shipper"]:
        m_sh = re.search(r"SHIPPER\s*[:\-]?\s*([^\n]+)", text, re.I)
        if m_sh:
            data["shipper"] = m_sh.group(1).strip()
            data["seller_name"] = data["seller_name"] or data["shipper"]
    if not data["seller_phone"]:
        m_tel = re.search(r"Tel\s*[:\-]?\s*([0-9+\-\s()]{6,})", text, re.I)
        if m_tel:
            data["seller_phone"] = m_tel.group(1).strip()
    if not data["seller_fax"]:
        m_fax = re.search(r"FAX\s*[:\-]?\s*([0-9+\-\s()]{6,})", text, re.I)
        if m_fax:
            data["seller_fax"] = m_fax.group(1).strip()
    if not data["consignee"]:
        m_con = re.search(r"Co+nsignee\s*[:\-]?\s*\n?\s*([^\n]+)", text, re.I)
        if m_con:
            data["consignee"] = m_con.group(1).strip()
            data["buyer_name"] = data["buyer_name"] or data["consignee"]
    if not data["port_of_loading"]:
        m_fob = re.search(r"Terms\s+of\s+delivery\s*[:\-]?\s*(?:FOB|CIF|CFR)?\s*([^\n]+)", text, re.I)
        if m_fob:
            data["port_of_loading"] = m_fob.group(1).strip()
    if not data["destination"]:
        m_route = re.search(
            r"Loading\s*Port\s*&\s*Destination\s*[:\-]?\s*([^/\n]+)\s*/\s*([^\n]+)",
            text,
            re.I,
        )
        if m_route:
            data["port_of_loading"] = data["port_of_loading"] or m_route.group(1).strip()
            data["destination"] = m_route.group(2).strip()
            data["port_of_discharge"] = data["port_of_discharge"] or data["destination"]
    if not data.get("container_seal_pairs"):
        for m_container in re.finditer(
            r"(?:Cont(?:ainer)?\s*No\.?|Cont\s*No)\s*[:\-]?\s*([A-Z]{4}\d{7})",
            text,
            re.I,
        ):
            add_container_seal_pair(data, m_container.group(1))
    if not any(pair.get("seal_no") for pair in data.get("container_seal_pairs", [])):
        m_seal = re.search(r"Seal\s*No\.?\s*[:\-]?\s*([A-Z0-9\-]+)", text, re.I)
        if m_seal and is_valid_seal(m_seal.group(1)):
            candidate = normalize_seal(m_seal.group(1))
            first_container = next(
                (
                    pair["container_no"]
                    for pair in data.get("container_seal_pairs", [])
                    if pair.get("container_no")
                ),
                "",
            )
            if first_container:
                add_container_seal_pair(data, first_container, candidate)
            elif not data["seal_no"]:
                data["seal_no"] = candidate

    # Commodity & numeric table: Member's Mark ... | 21,621.60 | 3,276.00 | 77.40 | 253,562.40
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for idx, ln in enumerate(lines):
        if ("MIX NUT" in ln.upper() or "MEMBER" in ln.upper()) and not data["commodity_name"]:
            data["commodity_name"] = ln
            # Look at the next 6 lines for N.W., Quantity, Case Price, Total Amount
            nums: list[float] = []
            for nxt in lines[idx + 1 : idx + 7]:
                if re.fullmatch(r"[\d,]+(?:\.\d+)?", nxt):
                    val = _to_float(nxt)
                    if val is not None:
                        nums.append(val)
            if len(nums) >= 4:
                data["net_weight_kg"] = data["net_weight_kg"] or nums[0]
                data["quantity_cases"] = data["quantity_cases"] or nums[1]
                data["unit_price"] = data["unit_price"] or nums[2]
                data["total_amount"] = data["total_amount"] or nums[3]
            break


def _parse_commercial_invoice_section(text: str, data: dict[str, Any]) -> None:
    commercial_index = re.search(r"COMMERCIAL\s+INVOICE", text, re.I)
    if not commercial_index:
        return
    commercial_text = text[commercial_index.start():]

    if not data["invoice_no"]:
        match = re.search(
            r"(?:INVOICE\s*(?:No\.?|Number|#)|Invoice\s*No\.?)\s*[:\-]?\s*(EX\d{4}-\d+(?:/MP\d+)?)",
            commercial_text,
            re.I,
        )
        if match:
            data["invoice_no"] = match.group(1).upper()

    if not data["invoice_date"]:
        match = re.search(
            r"DATE\s*[:\-]?\s*([A-Za-z]{3}\s+\d{1,2}[,/]\s*\d{4}|"
            r"\d{1,2}[/-][A-Za-z]{3}[/-]\d{4}|"
            r"\d{1,2}\s+[A-Za-z]{3}\s+\d{4})",
            commercial_text,
            re.I,
        )
        if match:
            raw_date = match.group(1).strip()
            months = {
                "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
                "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
            }
            month_first = re.search(r"([A-Za-z]{3})\s+(\d{1,2})[,/]\s*(\d{4})", raw_date, re.I)
            day_first = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})", raw_date, re.I)
            slash_date = re.search(r"(\d{1,2})[/-]([A-Za-z]{3})[/-](\d{4})", raw_date, re.I)
            if month_first:
                month = months.get(month_first.group(1).upper())
                if month:
                    data["invoice_date"] = f"{month_first.group(3)}-{month:02d}-{int(month_first.group(2)):02d}"
            elif day_first:
                month = months.get(day_first.group(2).upper())
                if month:
                    data["invoice_date"] = f"{day_first.group(3)}-{month:02d}-{int(day_first.group(1)):02d}"
            elif slash_date:
                month = months.get(slash_date.group(2).upper())
                if month:
                    data["invoice_date"] = f"{slash_date.group(3)}-{month:02d}-{int(slash_date.group(1)):02d}"

    for match in re.finditer(
        r"(?:CONTAINER|CONT(?:AINER)?)(?:\s*(?:No\.?|Number|#))?\s*[:\-]?\s*([A-Z]{4}\d{7})",
        commercial_text,
        re.I,
    ):
        add_container_seal_pair(data, match.group(1))

    if not any(pair.get("seal_no") for pair in data.get("container_seal_pairs", [])):
        match = re.search(
            r"SEAL(?:\s*(?:No\.?|Number|#))?\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-]{4,19})",
            commercial_text,
            re.I,
        )
        if match and is_valid_seal(match.group(1)):
            candidate = normalize_seal(match.group(1))
            first_container = next(
                (
                    pair["container_no"]
                    for pair in data.get("container_seal_pairs", [])
                    if pair.get("container_no")
                ),
                "",
            )
            if first_container:
                add_container_seal_pair(data, first_container, candidate)
            elif not data["seal_no"]:
                data["seal_no"] = candidate


def _parse_packing_and_container_fields(text: str, data: dict[str, Any]) -> None:
    for pair_match in re.finditer(
        r"\b([A-Z]{4}\d{7})\s*/\s*([A-Z0-9][A-Z0-9\-]{4,19})\b",
        text,
        re.I,
    ):
        add_container_seal_pair(data, pair_match.group(1), pair_match.group(2))

    if not data.get("container_seal_pairs"):
        for container_match in re.finditer(
            r"(?:Con['’]?t(?:ainer)?|Container)\s*No\.?\s*/?\s*Seal\s*No\.?"
            r".*?\b([A-Z]{4}\d{7})\b",
            text,
            re.I | re.S,
        ):
            add_container_seal_pair(data, container_match.group(1))


def _normalize_docx_date(raw: str) -> str:
    months = {
        "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
        "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    }
    match = re.search(r"(\d{1,2})[/-]([A-Za-z]{3,9})[/-](\d{2,4})", raw)
    if match:
        month = months.get(match.group(2)[:3].upper())
        if month:
            year = int(match.group(3))
            if year < 100:
                year += 2000
            day = int(match.group(1))
            if 1 <= day <= 31:
                return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", raw)
    if match:
        month = months.get(match.group(1)[:3].upper())
        if month:
            day = int(match.group(2))
            if 1 <= day <= 31:
                return f"{int(match.group(3)):04d}-{month:02d}-{day:02d}"
    return ""


def _parse_etd_and_lots(text: str, text_nodes: list[str], data: dict[str, Any]) -> None:
    if not data["etd"]:
        match = re.search(
            r"ETD(?:\s+date)?\s*[:\-]?\s*(\d{1,2}[/-][A-Za-z]{3,9}[/-]\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})",
            text,
            re.I,
        )
        if match:
            etd = _normalize_docx_date(match.group(1))
            if etd:
                data["etd"] = etd
    if not data["lot_numbers"]:
        nodes = [value.strip() for value in text_nodes if value.strip()]
        for index in range(0, len(nodes) - 6):
            seq = nodes[index : index + 6]
            if not all(re.fullmatch(r"\d{1,4}", value) for value in seq):
                continue
            parts = [int(value) for value in seq]
            try:
                date(parts[0], parts[1], parts[2])
                date(parts[3], parts[4], parts[5])
            except ValueError:
                continue
            following = nodes[index + 6] if index + 6 < len(nodes) else ""
            if re.fullmatch(r"\d{6,12}", following) and not (
                len(following) == 4 and 1900 <= int(following) <= 2200
            ):
                data["lot_numbers"] = [following]
                break


def parse_docx_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    data = empty_extracted()
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        data["parse_warnings"].append(f"Lỗi đọc Word: {exc}")
        return data, "PARSE_ERROR", ""

    paragraph_lines = _docx_paragraph_lines(document)
    text_nodes = [
        value.strip()
        for value in document.element.xpath(".//w:t/text()")
        if value.strip()
    ]
    full_text = "\n".join(paragraph_lines) if paragraph_lines else "\n".join(text_nodes)
    _parse_contract_fields(full_text, data)
    _parse_commercial_invoice_section(full_text, data)
    _parse_packing_and_container_fields(full_text, data)
    _parse_packing_list_tables(document, data)
    _parse_labeled_dates(full_text, data)
    _parse_date_columns(text_nodes, data)
    _parse_etd_and_lots(full_text, text_nodes, data)

    if doc_type == "contract_word" and (data["contract_no"] or data["total_amount"]):
        return data, "OK", full_text[:2000]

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

        _parse_contract_fields(full_text, data)
        _parse_commercial_invoice_section(full_text, data)
        _parse_packing_list_tables(document, data)
        _parse_labeled_dates(full_text, data)

    data["parse_warnings"].extend(ocr_warnings)
    if not full_text.strip():
        data["parse_warnings"].append(
            "File Word không có text trích xuất được (có thể chứa ảnh nhúng). Dùng nguồn dự phòng / nhập tay."
        )
        return data, "PARSE_FALLBACK", ""

    if doc_type == "contract_word" and (data["contract_no"] or data["total_amount"]):
        return data, "OK", full_text[:2000]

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
