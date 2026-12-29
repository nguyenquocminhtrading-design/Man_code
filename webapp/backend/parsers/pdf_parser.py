"""Offline PDF parser for PO, CO (RCEP), Phyto, BOL, and Commercial Invoice."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, UnidentifiedImageError

from .common_fields import (
    SEAL_STOPWORDS,
    add_container_seal_pair,
    is_container_number,
    is_valid_seal,
    normalize_doc_ref,
    normalize_seal,
    sync_container_seal_legacy,
)
from .models import empty_extracted
from .ocr import OCRUnavailableError, ocr_image, ocr_image_layout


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

_SEAL_STOPWORDS = SEAL_STOPWORDS


def _to_float(val: str) -> float | None:
    s = val.strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _is_valid_seal(token: str) -> bool:
    return is_valid_seal(token)


def _clean_po_number(token: str) -> str:
    return re.sub(r"\.0+$", "", token.strip().strip(".,;:|& "))


def _collect_po_tokens(text: str) -> list[str]:
    """Collect PO numbers from labels and known trade-document patterns."""
    tokens: list[str] = []
    label_pattern = re.compile(
        r"(?:P\.?\s*O\.?\s*(?:#|NO\.?|NUMBER)?|PO#|P\.O\.#)"
        r"\s*(?:[:#|]\s*)*([0-9][0-9&,\-.]{3,}(?:\s*[&,]\s*[0-9][0-9&,\-.]{3,})*)",
        re.I,
    )
    for match in label_pattern.finditer(text):
        for raw in re.findall(r"\d{5,}", match.group(1)):
            cleaned = _clean_po_number(raw)
            if cleaned and cleaned not in tokens:
                tokens.append(cleaned)
    for match in re.finditer(
        r"\b(4510\d{6}|48866\d{10,}|IPO\s*\d{8,}|310845|303549)\b", text, re.I
    ):
        cleaned = normalize_doc_ref(_clean_po_number(match.group(1).upper()))
        if cleaned and cleaned not in tokens:
            tokens.append(cleaned)
    return tokens


def _normalize_date_iso(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    match = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", text)
    if match:
        year, month, day = (int(part) for part in match.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(
        r"(\d{1,2})[\s/-]+([A-Za-z]{3})[A-Za-z]*\.?[\s,/-]+(\d{2,4})", text
    )
    if match:
        month = _MONTHS.get(match.group(2).upper())
        year = int(match.group(3))
        if year < 100:
            year += 2000
        day = int(match.group(1))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    match = re.search(r"([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{1,2}),?\s+(\d{2,4})", text)
    if match:
        month = _MONTHS.get(match.group(1).upper())
        year = int(match.group(3))
        if year < 100:
            year += 2000
        day = int(match.group(2))
        if month and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


def _extract_label_value(text: str, label_pattern: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    rx = re.compile(rf"^(?:{label_pattern})\s*:?\s*(.*)$", re.I)
    for index, line in enumerate(lines):
        match = rx.match(line)
        if not match:
            continue
        value = match.group(1).strip().lstrip(": ").strip()
        if value:
            return value
        for next_line in lines[index + 1 :]:
            if next_line:
                return next_line.lstrip(": ").strip()
    return ""


def _extract_container_seal_pairs(text: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    patterns = (
        r"\b([A-Z]{4}\d{7})\s*/\s*([A-Z0-9][A-Z0-9-]{4,19})\b",
        r"\b([A-Z]{4}\d{7})\s*\n\s*/\s*([A-Z0-9][A-Z0-9-]{4,19})\b",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            container = match.group(1).upper()
            seal = normalize_seal(match.group(2))
            if (
                is_container_number(container)
                and is_valid_seal(seal)
                and (container, seal) not in pairs
            ):
                pairs.append((container, seal))
    return pairs


def _apply_common_document_fields(text: str, data: dict[str, Any]) -> None:
    applicant = _extract_label_value(text, r"Applicant")
    if applicant and not data["applicant"]:
        data["applicant"] = applicant

    means = _extract_label_value(text, r"Means?\s+of\s+transport")
    if means:
        means = means.lstrip(": ").strip()
        if means:
            data["means_of_transport"] = data["means_of_transport"] or means
            data["vessel_name"] = data["vessel_name"] or means

    etd_raw = _extract_label_value(text, r"ETD(?:\s+[A-Z]+)?")
    etd = _normalize_date_iso(etd_raw)
    if etd and not data["etd"]:
        data["etd"] = etd

    for container, seal in _extract_container_seal_pairs(text):
        add_container_seal_pair(data, container, seal)


def _normalize_invoice_date(text: str) -> str:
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
    separators = r"[\/\s-]+"
    patterns = (
        rf"([A-Za-z]{{3}}){separators}(\d{{1,2}}),?{separators}(\d{{4}})",
        rf"(\d{{1,2}}){separators}([A-Za-z]{{3}}){separators}(\d{{4}})",
    )
    labelled = re.search(r"(?:Invoice\s*)?Date\s*[:\-]?\s*(.{1,30})", text, re.I)
    candidates = [labelled.group(1) if labelled else text, text]
    for candidate in candidates:
        iso = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", candidate)
        if iso:
            year, month, day = (int(part) for part in iso.groups())
            if 1 <= month <= 12 and 1 <= day <= 31:
                return f"{year:04d}-{month:02d}-{day:02d}"
        dmy = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", candidate)
        if dmy:
            day, month, year = (int(part) for part in dmy.groups())
            if 1 <= month <= 12 and 1 <= day <= 31:
                return f"{year:04d}-{month:02d}-{day:02d}"
        for pattern_index, pattern in enumerate(patterns):
            match = re.search(pattern, candidate, re.I)
            if not match:
                continue
            if pattern_index == 0:
                month = months.get(match.group(1).upper())
                day = int(match.group(2))
            else:
                day = int(match.group(1))
                month = months.get(match.group(2).upper())
            year = int(match.group(3))
            if month:
                return f"{year}-{month:02d}-{day:02d}"
    return ""


def _parse_commercial_invoice(text: str, data: dict[str, Any]) -> None:
    if not data["invoice_no"]:
        m_invoice = re.search(
            r"(?:Commercial\s+)?Invoice\s*(?:No\.?|Number|#)\s*[:#-]?\s*([A-Z0-9][A-Z0-9./_-]*)",
            text,
            re.I,
        )
        if m_invoice:
            data["invoice_no"] = m_invoice.group(1).upper()
    if not data["invoice_no"]:
        m_invoice = re.search(
            r"\b(?:Invoice\s*)?No\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9./_-]*)", text, re.I
        )
        if m_invoice:
            data["invoice_no"] = m_invoice.group(1).upper()
    if not data["invoice_no"]:
        m_invoice = re.search(
            r"\b(EX\d{4}-\d+(?:/MP\d+)?)\b",
            text,
            re.I,
        )
        if m_invoice:
            data["invoice_no"] = m_invoice.group(1).upper()
    if not data["invoice_date"]:
        data["invoice_date"] = _normalize_invoice_date(text)

    if not data["seller_name"]:
        m_exp = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
        if m_exp:
            data["seller_name"] = m_exp.group(0).strip()
            data["shipper"] = data["seller_name"]
    if not data["buyer_name"]:
        m_buy = re.search(
            r"(?:SAM'S\s*\(SHANGHAI\)[^\n]+|DOLLARAMA\s+L\.?P\.?|LONDON\s+DRUGS\s+LIMITED|DAN-D\s+FOODS\s+LTD\.?|LOBLAWS\s+INC\.?)",
            text,
            re.I,
        )
        if m_buy:
            data["buyer_name"] = m_buy.group(0).strip()
            data["consignee"] = data["buyer_name"]

    po_tokens = _collect_po_tokens(text)
    if po_tokens:
        merged = list(dict.fromkeys([*data["po_numbers"], *po_tokens]))
        data["po_numbers"] = merged
        data["po_no"] = "; ".join(merged)

    if not data["vessel_name"]:
        m_ves = re.search(
            r"(?:Means?\s+of\s+transport)\s*[:\n]+\s*:?\s*([^\n]+)", text, re.I
        )
        if m_ves:
            data["vessel_name"] = m_ves.group(1).strip()
    if not data["port_of_loading"]:
        m_from = re.search(r"(?:^|\n)From\s*[:\n]+\s*:?\s*([^\n]+)", text, re.I)
        if m_from:
            data["port_of_loading"] = m_from.group(1).strip()
    if not data["port_of_discharge"]:
        m_to = re.search(r"(?:^|\n)To\s*[:\n]+\s*:?\s*([^\n]+)", text, re.I)
        if m_to:
            data["port_of_discharge"] = m_to.group(1).strip()
            data["destination"] = data["port_of_discharge"]

    if not data["commodity_name"]:
        m_item = re.search(
            r"((?:Cashew|Mixed\s+Nuts?|Member'?s\s+Mark)[^\n]{4,80})", text, re.I
        )
        if m_item:
            data["commodity_name"] = m_item.group(1).strip()

    if data["total_amount"] is None:
        m_tot = re.search(r"TOTAL[^\n]*?\$\s*([\d,]+\.\d{2})", text, re.I)
        if m_tot:
            data["total_amount"] = _to_float(m_tot.group(1))

    _apply_common_document_fields(text, data)

    for container, seal in _extract_container_seal_pairs(text):
        add_container_seal_pair(data, container, seal)

    if not data.get("container_seal_pairs"):
        for match in re.finditer(
            r"(?:Container|Cont(?:ainer)?)(?:\s*(?:No\.?|Number|#)\s*[:#-]?\s*|\s*[:#-]\s*)([A-Z]{4}\d{7})",
            text,
            re.I,
        ):
            add_container_seal_pair(data, match.group(1))
    if not data.get("container_seal_pairs"):
        for match in re.finditer(r"\b([A-Z]{4}\d{7})\b", text, re.I):
            add_container_seal_pair(data, match.group(1))

    if not any(pair.get("seal_no") for pair in data.get("container_seal_pairs", [])):
        m_seal = re.search(
            r"Seal(?:\s*(?:No\.?|Number|#))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\-]{4,19})",
            text,
            re.I,
        )
        if m_seal and _is_valid_seal(m_seal.group(1)):
            first_container = next(
                (
                    pair["container_no"]
                    for pair in data.get("container_seal_pairs", [])
                    if pair.get("container_no")
                ),
                "",
            )
            if first_container:
                add_container_seal_pair(data, first_container, m_seal.group(1))
            elif not data["seal_no"]:
                data["seal_no"] = normalize_seal(m_seal.group(1))
    if not any(pair.get("seal_no") for pair in data.get("container_seal_pairs", [])):
        for pair in list(data.get("container_seal_pairs", [])):
            container = pair.get("container_no", "")
            if not container:
                continue
            m_seal = re.search(
                rf"{re.escape(container)}\s*[/-]\s*([A-Z0-9]{{5,20}})",
                text,
                re.I,
            )
            if m_seal and _is_valid_seal(m_seal.group(1)):
                add_container_seal_pair(data, container, m_seal.group(1))

    m_weights = re.search(
        r"([0-9,]+\.\d{2})\s*\|\s*([0-9,]+\.\d{2})",
        text,
    )
    if m_weights:
        data["net_weight_kg"] = _to_float(m_weights.group(1))
        data["gross_weight_kg"] = _to_float(m_weights.group(2))

    m_quantity = re.search(
        r"([0-9,]+\.\d{2})\s+[0-9,]+\.\d{2}\s*\|\s*[0-9,]+\.\d{2}", text
    )
    if m_quantity:
        data["quantity_cases"] = _to_float(m_quantity.group(1))

    m_mfg = re.search(r"(20\d{2})\)?\s+(\d{1,2})\s+(\d{1,2})", text)
    if m_mfg:
        data["manufacture_date"] = (
            f"{m_mfg.group(1)}-{int(m_mfg.group(2)):02d}-{int(m_mfg.group(3)):02d}"
        )
    m_bbd = re.search(r"(20\d{2})\)?\s*\|\s*(\d{1,2})\s+(\d{1,2})", text)
    if m_bbd:
        data["best_before_date"] = (
            f"{m_bbd.group(1)}-{int(m_bbd.group(2)):02d}-{int(m_bbd.group(3)):02d}"
        )

    lot_matches = re.findall(r"\b\d{8}\b", text)
    if lot_matches:
        data["lot_numbers"] = list(dict.fromkeys(lot_matches))


def _extract_pdf_pages(path: Path) -> tuple[list[str], list[str]]:
    pages: list[str] = []
    warnings: list[str] = []
    with pymupdf.open(str(path)) as doc:
        for page_number, page in enumerate(doc, start=1):
            page_text = page.get_text("text")
            native_char_count = len("".join(page_text.split()))
            if native_char_count >= 20:
                pages.append(page_text)
                continue

            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(300 / 72, 300 / 72), alpha=False
            )
            image = Image.frombytes(
                "RGB", (pixmap.width, pixmap.height), pixmap.samples
            )
            try:
                ocr_text, dpi, confidence = ocr_image(image)
            except OCRUnavailableError as exc:
                warnings.append(f"Trang {page_number}: {exc}")
                pages.append(page_text)
                continue

            pages.append(
                "\n".join(part for part in (page_text, ocr_text) if part.strip())
            )
            warnings.append(
                f"OCR trang {page_number}: {dpi} DPI, độ tin cậy {confidence:.1f}%."
            )
            if confidence < 40.0 or len("".join(ocr_text.split())) < 20:
                warnings.append(
                    f"OCR trang {page_number} có kết quả thấp; cần đối chiếu bản gốc."
                )

    return pages, warnings


def _extract_pdf_text(path: Path) -> tuple[str, list[str]]:
    pages, warnings = _extract_pdf_pages(path)
    return "\n".join(pages), warnings


def _parse_po(text: str, data: dict[str, Any]) -> None:
    m_po = re.search(
        r"(?:PO\s*Number|Order\s*#|Purchase\s*Order\s*#|P\.?O\.?#)\s*[:#\s]*([A-Z0-9\-]{5,})",
        text,
        re.I,
    )
    if m_po:
        data["po_no"] = normalize_doc_ref(m_po.group(1).strip())
        data["contract_no"] = data["contract_no"] or data["po_no"]
    po_tokens = _collect_po_tokens(text)
    explicit_hits = re.findall(r"\b(2609\.\d+|310845|303549)\b", text)
    merged = list(dict.fromkeys([*data["po_numbers"], *po_tokens, *explicit_hits]))
    ipo_tokens = [token for token in merged if token.upper().startswith("IPO")]
    if ipo_tokens:
        data["po_numbers"] = ipo_tokens
        data["po_no"] = ipo_tokens[0]
    elif merged:
        data["po_numbers"] = merged
        data["po_no"] = "; ".join(merged)
    if data["contract_no"]:
        data["contract_no"] = normalize_doc_ref(data["contract_no"])
    if data["po_no"]:
        data["po_no"] = normalize_doc_ref(data["po_no"])
    m_dt = re.search(
        r"(?:PO|Order)\s*Date[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        text,
        re.I,
    )
    if m_dt:
        data["po_date"] = m_dt.group(1).strip()
    m_vendor = re.search(
        r"(?:Vendor\s*Name|DAN ON FOODS[^\n]+)\s*\n?\s*(.+)?", text, re.I
    )
    if "DAN ON" in text.upper():
        m_don = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
        if m_don:
            data["seller_name"] = m_don.group(0).strip()
            data["shipper"] = data["seller_name"]
    elif m_vendor and m_vendor.group(1):
        data["seller_name"] = m_vendor.group(1).strip()
        data["shipper"] = data["seller_name"]
    m_cons = re.search(r"Consignee:\s*\n\s*(.+)", text, re.I)
    if m_cons:
        data["buyer_name"] = m_cons.group(1).strip()
        data["consignee"] = data["buyer_name"]
    elif not data["buyer_name"]:
        m_buy = re.search(
            r"(?:DOLLARAMA\s+L\.?P\.?|London\s+Drugs\s+Limited|DAN-D\s+FOODS[^\n]*|Loblaws?\s+Inc\.?)",
            text,
            re.I,
        )
        if m_buy:
            data["buyer_name"] = m_buy.group(0).strip()
            data["consignee"] = data["buyer_name"]
    m_qty = re.search(r"([\d,]+)\s*(?:CTN|CS|CASE|Carton)", text, re.I)
    if m_qty:
        data["quantity_cases"] = _to_float(m_qty.group(1))
    m_amt = re.search(
        r"Total\s*(?:Amount|Value)?[:\s]*\$?\s*([\d,]+\.\d{2})", text, re.I
    )
    if m_amt:
        data["total_amount"] = _to_float(m_amt.group(1))

    lines = [line.strip() for line in text.splitlines()]
    description_header = next(
        (i for i, line in enumerate(lines) if line.lower() == "description"),
        None,
    )
    if description_header is not None:
        product_idx = next(
            (
                i
                for i in range(description_header + 1, len(lines))
                if re.search(r"\b(?:MEMBER|MIX\s+NUT|NUTS?)\b", lines[i], re.I)
                and len(lines[i]) > 12
            ),
            None,
        )
        if product_idx is not None:
            data["commodity_name"] = lines[product_idx]
            row_offsets = {
                "quantity_cases": 3,
                "unit_price": 7,
                "total_amount": 8,
            }
            for key, offset in row_offsets.items():
                value_idx = product_idx + offset
                if value_idx < len(lines):
                    data[key] = _to_float(lines[value_idx])

    m_loading = re.search(
        r"Port of Loading/Pick up Location:\s*\n?\s*([^\n]+)",
        text,
        re.I,
    )
    if m_loading:
        data["port_of_loading"] = m_loading.group(1).strip()
    m_discharge = re.search(r"Port of Discharge:\s*\n?\s*([^\n]+)", text, re.I)
    if m_discharge:
        data["port_of_discharge"] = m_discharge.group(1).strip()
        data["destination"] = data["port_of_discharge"]
    elif "SHEKOU" in text.upper():
        data["port_of_discharge"] = "SHEKOU"
        data["destination"] = "SHEKOU"


def _parse_co(text: str, data: dict[str, Any]) -> None:
    m_exp = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
    if m_exp:
        data["seller_name"] = m_exp.group(0).strip()
        data["shipper"] = data["seller_name"]
    m_imp = re.search(
        r"(?:SAM'S\s*\(SHANGHAI\)[^\n]+|DOLLARAMA\s+L\.?P\.?|DAN-D\s+FOODS[^\n]*|LONDON\s+DRUGS[^\n]*|LOBLAWS?\s+INC\.?)",
        text,
        re.I,
    )
    if m_imp:
        data["buyer_name"] = m_imp.group(0).strip()
        data["consignee"] = data["buyer_name"]
    m_inv = re.search(r"(EX\d{4}-\d+(?:/MP\d+)?)", text, re.I)
    if m_inv:
        data["invoice_no"] = m_inv.group(1).strip()
    m_po = re.search(r"(IPO\s*\d{8,}|4510\d{6}|48866\d{10,}|310845)", text, re.I)
    if m_po:
        po_value = normalize_doc_ref(m_po.group(1).strip())
        data["contract_no"] = po_value
        data["po_no"] = po_value
    m_hs = re.search(r"(?m)^\s*(\d{6})\s*$", text)
    if m_hs:
        data["hs_code"] = m_hs.group(1)

    if not data["invoice_date"]:
        m_inv_date = re.search(
            r"(?m)^\s*DATE\s*:\s*(\d{1,2}/\d{1,2}/\d{4})\s*$", text, re.I
        )
        if m_inv_date:
            data["invoice_date"] = _normalize_invoice_date(m_inv_date.group(1))
        if not data["invoice_date"]:
            data["invoice_date"] = _normalize_invoice_date(text)

    # Section 4.0 Means of transport and routes
    m_dep = re.search(
        r"Departure\s*date[:\s]*([0-9A-Za-z\s,./-]+?)(?:\n|Port|Vessel|$)", text, re.I
    )
    if m_dep:
        data["departure_date"] = m_dep.group(1).strip()
    m_pod = re.search(
        r"Port\s*of\s*discharge[:\s]*([^\n]+)", text, re.I
    )
    if m_pod:
        data["port_of_discharge"] = m_pod.group(1).strip()
    vessel_val = _extract_label_value(text, r"Vessel'?s?\s+name[^:]*")
    if vessel_val:
        data["vessel_name"] = " ".join(vessel_val.split())

    m_qty = re.search(r"([\d,]+(?:\.\d+)?)\s*CARTONS?\b", text, re.I)
    if m_qty:
        qty_value = _to_float(m_qty.group(1))
        if qty_value is not None:
            data["quantity_cases"] = qty_value

    m_gw = re.search(r"([\d,]+(?:\.\d+)?)\s*(?:KGS?\b|KILOGRAMS?\b)", text, re.I)
    if m_gw:
        data["gross_weight_kg"] = _to_float(m_gw.group(1))
    m_lot = re.findall(
        r"\b(?:LOT\s*(?:NO\.?|NUMBER|#)|BATCH\s*(?:NO\.?|NUMBER|#))\s*[:#-]?\s*([A-Z0-9_-]+)\b",
        text,
        re.I,
    )
    if m_lot:
        data["lot_numbers"] = list(dict.fromkeys(m_lot))


def _extract_kgs_value(raw: str) -> float | None:
    cleaned = re.sub(r"\s+", "", raw)
    cleaned = cleaned.rstrip(".,;:")
    match = re.search(r"-?\d[\d,]*(?:\.\d+)?", cleaned)
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def _collect_phyto_candidates(patterns: list[str], text: str) -> list[float]:
    values: list[float] = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            value = _extract_kgs_value(match.group(1))
            if value is not None and value > 0 and value not in values:
                values.append(value)
    return values


def _weight_label(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text} KGS"


def _parse_phyto_weights(text: str) -> tuple[float | None, float | None]:
    number = r"([\d][\d,\s]*(?:\.\s?\d+)?)"
    net_patterns = [
        rf"N\.?\s*W\.?[^0-9]{{0,15}}?{number}\s*KGS?\b",
        rf"Net\s*weight\s*[:\s;]*{number}\s*KGS?\b",
        rf"Net\s*weight\s*[:\-]?\s*{number}",
    ]
    gross_patterns = [
        rf"G\.?\s*W\.?[^0-9]{{0,15}}?{number}\s*KGS?\b",
        rf"Gross\s*weight\s*[:\s;]*{number}\s*KGS?\b",
        rf"Gross\s*weight\s*[:\-]?\s*{number}",
    ]
    net_candidates = _collect_phyto_candidates(net_patterns, text)
    gross_candidates = _collect_phyto_candidates(gross_patterns, text)
    net_value = net_candidates[0] if net_candidates else None
    gross_value: float | None = None
    if gross_candidates:
        if net_value is not None:
            valid = [value for value in gross_candidates if value >= net_value]
            gross_value = valid[0] if valid else None
        else:
            gross_value = gross_candidates[0]
    if gross_value is None:
        # OCR sometimes drops the "G.W." label but keeps "<number> KGS" on its own line.
        bare_candidates = _collect_phyto_candidates(
            [rf"(?:^|\n)\s*{number}\s*KGS?\b"], text
        )
        if net_value is not None:
            bare_candidates = [
                value
                for value in bare_candidates
                if abs(value - net_value) > 0.001 and value >= net_value
            ]
        if bare_candidates:
            gross_value = bare_candidates[0]
    return net_value, gross_value


def _parse_phyto(text: str, data: dict[str, Any]) -> None:
    m_exp = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
    if m_exp:
        data["seller_name"] = m_exp.group(0).strip()
    m_imp = re.search(r"SAM'S\s*\(SHANGHAI\)[^\n]+", text, re.I)
    if m_imp:
        data["buyer_name"] = m_imp.group(0).strip()
    m_po = re.search(r"(IPO\s*\d{8,}|EX\d{4}-\d+(?:/MP\d)?)", text, re.I)
    if m_po:
        data["contract_no"] = normalize_doc_ref(m_po.group(1).strip())
    m_pod = re.search(
        r"(?:Port\s*of\s*discharge|Point\s*of\s*entry)[:\s]*([A-Za-z\s,.-]+?)(?:\n|$)",
        text,
        re.I,
    )
    if m_pod:
        data["port_of_discharge"] = m_pod.group(1).strip()

    m_qty = re.search(
        r"Quantity\s*[:\s;]*\s*([\d,]+(?:\.\d+)?)\s*(?:CARTONS?|CTNS?|PACKAGES?)\b",
        text,
        re.I,
    )
    if not m_qty:
        m_qty = re.search(
            r"([\d,]+(?:\.\d+)?)\s*(?:CARTONS?|CTNS?|PACKAGES?)\b", text, re.I
        )
    if m_qty:
        qty_value = _to_float(m_qty.group(1))
        if qty_value is not None:
            data["quantity_cases"] = qty_value

    item_match = re.search(r"([^\n]+?)\s+N\.?\s*W\.?", text, re.I)
    if item_match:
        item_name = item_match.group(1).strip(" \t:-;")
        if item_name:
            data["phyto_item_name"] = item_name
            data["commodity_name"] = item_name

    net_value, gross_value = _parse_phyto_weights(text)
    if net_value is not None:
        data["net_weight_kg"] = net_value
        data["phyto_net_weight"] = _weight_label(net_value)
    if gross_value is not None:
        data["gross_weight_kg"] = gross_value
        data["phyto_gross_weight"] = _weight_label(gross_value)
    if net_value is None:
        m_net = re.search(
            r"Net\s*weight\s*[:\s;]*\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?)?", text, re.I
        )
        if m_net:
            value = _to_float(m_net.group(1))
            if value is not None:
                data["net_weight_kg"] = value
                data["phyto_net_weight"] = _weight_label(value)
    if gross_value is None:
        m_gross = re.search(
            r"Gross\s*weight\s*[:\s;]*\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?)?", text, re.I
        )
        if m_gross:
            value = _to_float(m_gross.group(1))
            if value is not None:
                data["gross_weight_kg"] = value
                data["phyto_gross_weight"] = _weight_label(value)


def _normalize_bol_date(raw: str) -> str:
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
    m = re.search(r"(\d{1,2})\s+([A-Z]{3})\.?,?\s+(\d{4})", raw, re.I)
    if m:
        month = months.get(m.group(2).upper())
        if month:
            return f"{int(m.group(1)):02d}/{month:02d}/{int(m.group(3)):04d}"
    return raw.strip()


_GRID_LABELS = (
    (("PORT", "OF", "LOADING"), "port_of_loading"),
    (("PORT", "OF", "DISCHARGE"), "port_of_discharge"),
    (("PLACE", "OF", "DELIVERY"), "place_of_delivery"),
)


def _group_pdf_lines(words: list[tuple[Any, ...]]) -> list[tuple[float, list[tuple[float, str]]]]:
    lines: list[tuple[float, list[tuple[float, str]]]] = []
    for x0, y0, _x1, _y1, word, *_rest in sorted(
        words, key=lambda item: (round(item[1], 1), item[0])
    ):
        text = str(word).strip()
        if not text:
            continue
        if lines and abs(lines[-1][0] - y0) <= 3:
            lines[-1][1].append((x0, text))
        else:
            lines.append((y0, [(x0, text)]))
    return [(y, sorted(items, key=lambda item: item[0])) for y, items in lines]


def _extract_grid_label_fields(words: list[tuple[Any, ...]], data: dict[str, Any]) -> None:
    lines = _group_pdf_lines(words)
    for index, (line_y, line_items) in enumerate(lines):
        tokens = [
            re.sub(r"[^A-Z]", "", text.upper()) for _x0, text in line_items
        ]
        matches: list[tuple[float, float, str]] = []
        for label_tokens, field in _GRID_LABELS:
            label_len = len(label_tokens)
            for start in range(0, max(0, len(tokens) - label_len + 1)):
                if tuple(tokens[start : start + label_len]) == label_tokens:
                    start_x = line_items[start][0]
                    end_x = line_items[start + label_len - 1][0]
                    matches.append((start_x, end_x, field))
                    break
        if not matches:
            continue
        matches.sort(key=lambda item: item[0])
        next_line = next(
            (
                (value_y, value_items)
                for value_y, value_items in lines[index + 1 :]
                if 0 < value_y - line_y <= 30
            ),
            None,
        )
        if not next_line:
            continue
        _value_y, value_items = next_line
        for match_index, (start_x, _end_x, field) in enumerate(matches):
            bound = (
                matches[match_index + 1][0] - 2
                if match_index + 1 < len(matches)
                else start_x + 250
            )
            value = " ".join(
                text
                for wx0, text in value_items
                if (start_x - 8) <= wx0 < bound
            ).strip()
            if value and not data.get(field):
                data[field] = value
                if field == "port_of_discharge" and not data.get("destination"):
                    data["destination"] = value


def _extract_word_container_seal_pairs(
    words: list[tuple[Any, ...]], data: dict[str, Any]
) -> None:
    ordered = sorted(words, key=lambda item: (round(item[1], 1), item[0]))
    for x0, y0, _x1, _y1, word, *_rest in ordered:
        raw = str(word).strip().upper()
        if not raw:
            continue
        combined = re.fullmatch(
            r"([A-Z]{4}\d{7})/([A-Z0-9][A-Z0-9-]{4,19})", raw
        )
        if combined:
            add_container_seal_pair(data, combined.group(1), combined.group(2))
            continue
        container_match = re.fullmatch(r"([A-Z]{4}\d{7})/?", raw)
        if not container_match:
            continue
        container = container_match.group(1)

        seal_value = ""
        same_row = sorted(
            (
                (wx0, wtext)
                for wx0, wy0, _wx1, _wy1, wtext, *_wrest in ordered
                if abs(wy0 - y0) <= 3
                and 0 < (wx0 - x0) <= 120
                and str(wtext).strip() not in {"/", "-"}
            ),
            key=lambda item: item[0],
        )
        for _wx0, wtext in same_row:
            candidate = normalize_seal(wtext)
            if is_valid_seal(candidate):
                seal_value = candidate
                break

        if not seal_value:
            candidates: list[tuple[float, float, str]] = []
            for wx0, wy0, _wx1, _wy1, wtext, *_wrest in ordered:
                if not (0 < (wy0 - y0) <= 30):
                    continue
                if abs(wx0 - x0) > 30:
                    continue
                candidate = normalize_seal(wtext)
                if is_valid_seal(candidate):
                    candidates.append((wy0, wx0, candidate))
            if candidates:
                candidates.sort(key=lambda item: (item[0], item[1]))
                seal_value = candidates[0][2]

        add_container_seal_pair(data, container, seal_value)


_WEIGHT_HEADER_KINDS = {
    "QUANTITY": "quantity",
    "QTY": "quantity",
    "PIECE": "piece",
    "PIECES": "piece",
    "PO": "po",
    "PONO": "po",
    "PONUMBER": "po",
    "DESCRIPTION": "description",
    "DESC": "description",
    "GOODS": "description",
    "PACK": "pack",
    "PACKING": "pack",
    "NET": "net",
    "NW": "net",
    "NETWEIGHT": "net",
    "GROSS": "gross",
    "GW": "gross",
    "GROSSWEIGHT": "gross",
    "MEASUREMENT": "measurement",
    "CBM": "measurement",
    "EXPIRY": "expiry",
}


def _weight_header_kind(token: str) -> str:
    cleaned = re.sub(r"[^A-Z0-9]", "", token.upper())
    return _WEIGHT_HEADER_KINDS.get(cleaned, "")


def _parse_pdf_number(token: str) -> float | None:
    text = token.strip().upper()
    text = re.sub(r"(?:KGS?|KG|CBM|M3)$", "", text).strip()
    if not re.fullmatch(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?", text):
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _extract_weight_totals_from_pdf_words(
    pages_words: list[list[tuple[Any, ...]]], data: dict[str, Any]
) -> None:
    row_values: list[dict[str, float]] = []
    declared: dict[str, float] = {}
    found_header = False

    for words in pages_words:
        header_tokens: list[tuple[float, float, float, str]] = []
        anchor_y: float | None = None
        for x0, y0, x1, _y1, word, *_rest in words:
            kind = _weight_header_kind(str(word))
            if kind in {"net", "gross"} and anchor_y is None:
                anchor_y = float(y0)
        if anchor_y is None:
            continue
        for x0, y0, x1, _y1, word, *_rest in words:
            if abs(float(y0) - anchor_y) > 15:
                continue
            kind = _weight_header_kind(str(word))
            if kind:
                header_tokens.append((float(x0), float(x1), float(y0), kind))
        if not header_tokens:
            continue
        gross_or_net = [item for item in header_tokens if item[3] in {"net", "gross"}]
        if not gross_or_net:
            continue
        header_tokens.sort(key=lambda item: item[0])
        # Remove duplicate kinds at nearly the same x position (e.g. repeated header).
        deduped: list[tuple[float, float, float, str]] = []
        for item in header_tokens:
            if deduped and item[3] == deduped[-1][3] and abs(item[0] - deduped[-1][0]) < 5:
                continue
            deduped.append(item)
        header_tokens = deduped
        # "GROSS MEASUREMENT" is the measurement column, not a second gross column.
        filtered_tokens: list[tuple[float, float, float, str]] = []
        for index, item in enumerate(header_tokens):
            if (
                item[3] == "gross"
                and index + 1 < len(header_tokens)
                and header_tokens[index + 1][3] == "measurement"
                and abs(header_tokens[index + 1][2] - item[2]) <= 5
                and (header_tokens[index + 1][0] - item[1]) <= 30
            ):
                continue
            filtered_tokens.append(item)
        header_tokens = filtered_tokens
        band_y = anchor_y

        band_words = [
            (float(x0), float(y0), float(x1), str(word))
            for x0, y0, x1, _y1, word, *_rest in words
            if abs(float(y0) - band_y) <= 15
        ]
        column_centers: list[tuple[float, str]] = []
        for index, (start_x, _end_x, _y, kind) in enumerate(header_tokens):
            next_start = (
                header_tokens[index + 1][0]
                if index + 1 < len(header_tokens)
                else start_x + 120
            )
            label_words = [
                (wx0, wx1, wtext)
                for wx0, _wy0, wx1, wtext in band_words
                if (start_x - 3) <= wx0 < (next_start - 2)
            ]
            if not label_words:
                center = (start_x + next_start) / 2
            else:
                center = (
                    min(item[0] for item in label_words)
                    + max(item[1] for item in label_words)
                ) / 2
            column_centers.append((center, kind))
        if not any(kind == "gross" for _center, kind in column_centers):
            continue
        found_header = True

        lines: list[tuple[float, list[tuple[float, float, str]]]] = []
        for x0, y0, x1, _y1, word, *_rest in words:
            if float(y0) <= band_y + 3:
                continue
            text = str(word).strip()
            if not text:
                continue
            if lines and abs(lines[-1][0] - float(y0)) <= 3.5:
                lines[-1][1].append((float(x0), float(x1), text))
            else:
                lines.append((float(y0), [(float(x0), float(x1), text)]))

        previous_line_y = band_y
        for line_y, line_words in lines:
            if line_y - previous_line_y > 120:
                break
            previous_line_y = line_y
            line_words.sort(key=lambda item: item[0])
            has_total_marker = any(
                re.search(r"\bTOTAL\b|\bT[ỔO]NG\b", text.upper())
                for _x0, _x1, text in line_words
            )
            values: dict[str, float] = {}
            for x0, x1, text in line_words:
                number = _parse_pdf_number(text)
                if number is None:
                    continue
                center = (x0 + x1) / 2
                nearest_kind = ""
                nearest_distance = 999.0
                for column_center, kind in column_centers:
                    distance = abs(center - column_center)
                    if distance < nearest_distance:
                        nearest_distance = distance
                        nearest_kind = kind
                if nearest_distance > 85:
                    continue
                if nearest_kind in {"quantity", "net", "gross"}:
                    values[nearest_kind] = number
            if not values:
                continue
            has_alpha = any(
                any(character.isalpha() for character in text)
                for _x0, _x1, text in line_words
            )
            if has_total_marker or (not has_alpha and row_values):
                for field, number in values.items():
                    declared[field] = number
                break
            row_values.append(values)

    if not found_header:
        return

    for field, data_field in (
        ("quantity", "quantity_cases"),
        ("net", "net_weight_kg"),
        ("gross", "gross_weight_kg"),
    ):
        computed_values = [
            row[field] for row in row_values if field in row and row[field] > 0
        ]
        computed = round(sum(computed_values), 2) if computed_values else None
        declared_value = declared.get(field)
        if declared_value is not None and computed is not None and abs(
            declared_value - computed
        ) > 0.01:
            data.setdefault("parse_warnings", []).append(
                f"Tổng TOTAL lệch tổng các dòng ({data_field}): "
                f"TOTAL={round(declared_value, 2)}, tổng dòng={computed}."
            )
        total = (
            declared_value
            if declared_value is not None and declared_value > 0
            else computed
        )
        if total is not None:
            data[data_field] = round(float(total), 2)


def _extract_package_quantity_from_pdf_words(
    words: list[tuple[Any, ...]], data: dict[str, Any]
) -> None:
    lines = _group_pdf_lines(words)
    header_index: int | None = None
    start_x = 0.0
    end_x = 0.0
    header_patterns = [
        ["NUMBER", "AND", "KIND", "OF", "PACKAGES"],
        ["NUMBER", "AND", "KIND", "OF", "PKGS"],
        ["NUMBER", "OF", "PACKAGES"],
        ["NO", "OF", "PACKAGES"],
        ["NUMBER", "OF", "PKGS"],
    ]
    for index, (_line_y, items) in enumerate(lines):
        tokens = [re.sub(r"[^A-Z0-9]", "", text.upper()) for _x, text in items]
        matched_start: int | None = None
        for pattern in header_patterns:
            for start in range(0, len(tokens) - len(pattern) + 1):
                if tokens[start : start + len(pattern)] == pattern:
                    matched_start = start
                    break
            if matched_start is not None:
                break
        if matched_start is None:
            continue
        header_index = index
        start_x = items[matched_start][0]
        next_header_x: list[float] = []
        for item_x, item_text in items:
            token = re.sub(r"[^A-Z]", "", item_text.upper())
            if item_x > start_x + 25 and token in {
                "DESCRIPTION",
                "GROSS",
                "MEASUREMENT",
                "MARKS",
            }:
                next_header_x.append(item_x)
        end_x = (
            min(next_header_x)
            if next_header_x
            else start_x + 160
        )
        break
    if header_index is None:
        return

    header_y = lines[header_index][0]
    row_values: list[float] = []
    total_value: float | None = None
    for line_y, items in lines[header_index + 1 :]:
        if line_y - header_y > 180:
            break
        line_text = " ".join(text for _x, text in items).upper()
        is_total = bool(re.search(r"\bTOTAL\b", line_text))
        candidates = [
            number
            for item_x, item_text in items
            if (start_x - 20) <= item_x <= end_x + 2
            and (number := _parse_pdf_number(item_text)) is not None
            and number > 0
        ]
        if not candidates:
            continue
        if is_total:
            total_value = candidates[0]
        else:
            row_values.append(candidates[0])

    quantity: float | None = None
    if total_value is not None:
        quantity = total_value
    elif row_values:
        if len(set(row_values)) == 1:
            quantity = row_values[0]
        else:
            quantity = round(sum(row_values), 2)
    if quantity is not None and quantity > 0:
        data["quantity_cases"] = round(float(quantity), 2)


def _extract_bol_from_pdf_words(path: Path, data: dict[str, Any]) -> None:
    try:
        with pymupdf.open(path) as doc:
            if len(doc) == 0:
                return
            pages_words = [page.get_text("words") for page in doc]
    except Exception:
        return

    for words in pages_words:
        _extract_grid_label_fields(words, data)
        _extract_word_container_seal_pairs(words, data)
        _extract_package_quantity_from_pdf_words(words, data)
    _extract_weight_totals_from_pdf_words(pages_words, data)
    sync_container_seal_legacy(data)

    words = pages_words[0]
    # Locate SAILING DATE label and extract the date directly underneath it
    sailing_anchor: tuple[float, float] | None = None
    for i, (x0, y0, _x1, _y1, word, *_rest) in enumerate(words):
        if word.strip().upper() == "SAILING":
            for nx0, ny0, _nx1, _ny1, nword, *_nrest in words[i + 1 : i + 5]:
                if nword.strip().upper().rstrip(":") == "DATE" and abs(ny0 - y0) <= 5:
                    sailing_anchor = (x0, y0)
                    break
        if sailing_anchor:
            break

    if sailing_anchor:
        sx0, sy0 = sailing_anchor
        date_words = [
            (wy0, wx0, wtext)
            for wx0, wy0, _wx1, _wy1, wtext, *_ in words
            if 0 < (wy0 - sy0) <= 35 and (sx0 - 15) <= wx0 <= (sx0 + 140)
        ]
        date_words.sort(key=lambda item: (round(item[0] / 4), item[1]))
        joined = " ".join(item[2] for item in date_words)
        m_date = re.search(r"(\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4})", joined, re.I)
        if m_date:
            data["departure_date"] = _normalize_bol_date(m_date.group(1))


def _parse_fcr(text: str, data: dict[str, Any]) -> None:
    m_shipper = re.search(r"(?:^|\n)SHIPPER\s*\n\s*([^\n]+)", text, re.I)
    if m_shipper:
        data["shipper"] = m_shipper.group(1).strip()
        data["seller_name"] = data["shipper"]
    m_consignee = re.search(r"(?:^|\n)CONSIGNEE\s*\n\s*([^\n]+)", text, re.I)
    if m_consignee:
        data["consignee"] = m_consignee.group(1).strip()
        data["buyer_name"] = data["consignee"]

    po_tokens = _collect_po_tokens(text)
    if po_tokens:
        data["po_numbers"] = list(dict.fromkeys(po_tokens))
        data["po_no"] = "; ".join(data["po_numbers"])

    for container, seal in _extract_container_seal_pairs(text):
        add_container_seal_pair(data, container, seal)
    vessel = _extract_label_value(text, r"VESSEL/VEHICLE")
    voyage = _extract_label_value(text, r"VOYAGE/TRIP")
    means = " ".join(part for part in (vessel, voyage) if part).strip()
    if means:
        data["means_of_transport"] = means
        data["vessel_name"] = means
    carrier = _extract_label_value(text, r"CARRIER")
    if carrier:
        data["carrier"] = carrier

    received = _normalize_date_iso(_extract_label_value(text, r"RECEIVED\s+ON"))
    onboard = _normalize_date_iso(_extract_label_value(text, r"ONBOARD\s+DATE"))
    if received:
        data["received_on"] = received
    if onboard:
        data["on_board_date"] = onboard

    m_qty = re.search(r"TOTAL\s+NO\.?\s+OF\s+PKGS\s*:\s*([\d,]+)", text, re.I)
    if not m_qty:
        m_qty = re.search(
            r"CARGO\s+DESCRIPTION\s*:\s*\n?\s*([\d,]+)\s+CASES", text, re.I
        )
    if m_qty:
        data["quantity_cases"] = _to_float(m_qty.group(1))
    m_gw = re.search(r"TOTAL\s+GROSS\s+WEIGHT\s*:\s*([\d,]+(?:\.\d+)?)", text, re.I)
    if m_gw and data["gross_weight_kg"] is None:
        data["gross_weight_kg"] = _to_float(m_gw.group(1))

    origin = _extract_label_value(text, r"ORIGIN")
    load = _extract_label_value(text, r"LOAD")
    discharge = _extract_label_value(text, r"DISCHARGE")
    destination = _extract_label_value(text, r"DESTINATION")
    if origin or load:
        data["port_of_loading"] = origin or load
    if discharge or destination:
        data["port_of_discharge"] = discharge or destination
        data["destination"] = discharge or destination
        data["place_of_delivery"] = discharge or destination


def _parse_telex_hbl(text: str, pages: list[str] | None, data: dict[str, Any]) -> None:
    page_text = text
    if pages:
        for page in pages:
            if "ATTACHED SHEET" in page.upper():
                page_text = page
                break
        else:
            if len(pages) > 1:
                page_text = pages[1]
    combined = f"{text}\n{page_text}"

    for container, seal in _extract_container_seal_pairs(combined):
        add_container_seal_pair(data, container, seal)

    po_tokens = _collect_po_tokens(combined)
    if po_tokens:
        data["po_numbers"] = list(dict.fromkeys(po_tokens))
        data["po_no"] = "; ".join(data["po_numbers"])

    m_qty = re.search(r"([\d,]+)\s*\n?\s*CARTONS", page_text, re.I)
    if m_qty:
        data["quantity_cases"] = _to_float(m_qty.group(1))
    m_weights = re.search(
        r"CARTONS\s*\n\s*([\d,]+\.\d+)\s*\n\s*([\d,]+\.\d+)",
        page_text,
        re.I,
    )
    if m_weights and data["gross_weight_kg"] is None:
        data["gross_weight_kg"] = _to_float(m_weights.group(1))

    vessel_match = re.search(
        r"Ocean\s*Vessel[^\n]*\n\s*([A-Z][A-Z0-9 .'/-]{3,60})",
        text,
        re.I,
    )
    if not vessel_match:
        vessel_match = re.search(r"\b(MSC\s+ROMA\s+V\.[A-Z0-9]+)\b", text, re.I)
    if vessel_match:
        vessel = " ".join(vessel_match.group(1).split())
        data["vessel_name"] = vessel
        data["means_of_transport"] = vessel

    onboard_match = re.search(
        r"SHIPPED\s+ON\s+BOARD\s*\n\s*([^\n]+)\n\s*(\d{1,2}-[A-Za-z]{3}-\d{4})",
        text,
        re.I,
    )
    if onboard_match:
        onboard = _normalize_date_iso(onboard_match.group(2))
        if onboard:
            data["on_board_date"] = onboard


def _parse_bol(text: str, data: dict[str, Any], pages: list[str] | None = None) -> None:
    if re.search(r"FCR\s*No\.", text, re.I) and "TOTAL GROSS WEIGHT" in text.upper():
        _parse_fcr(text, data)
        return
    m_exp = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
    if m_exp:
        data["shipper"] = m_exp.group(0).strip()
        data["seller_name"] = data["shipper"]
    m_imp = re.search(
        r"(?:SAM'S\s*\(SHANGHAI\)[^\n]+|DOLLARAMA\s+L\.?P\.?|DAN-D\s+FOODS[^\n]*|LONDON\s+DRUGS[^\n]*|LOBLAWS?\s+INC\.?)",
        text,
        re.I,
    )
    if m_imp:
        data["consignee"] = m_imp.group(0).strip()
        data["buyer_name"] = data["consignee"]
    if not data["vessel_name"]:
        m_ves = re.search(
            r"VESSEL\s*(?:&|AND)?\s*VOYAGE[^\n]*\n\s*([A-Z][A-Z0-9\s]{2,35}?)\s+\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4}",
            text,
            re.I,
        )
        if not m_ves:
            ves_matches = re.findall(
                r"^\s*([A-Z][A-Z0-9\s]{2,35}?)\s+\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4}",
                text,
                re.I | re.M,
            )
            non_port = [v for v in ves_matches if "HO CHI MINH" not in v.upper()]
            if non_port:
                data["vessel_name"] = " ".join(non_port[0].split())
        else:
            data["vessel_name"] = " ".join(m_ves.group(1).split())
    if not data["departure_date"]:
        m_sail = re.search(
            r"SAILING\s+DATE[^\n]*\n[^\n]*?(\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4})",
            text,
            re.I,
        )
        if m_sail:
            data["departure_date"] = _normalize_bol_date(m_sail.group(1))
        else:
            dates = re.findall(r"(\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4})", text, re.I)
            if dates:
                chosen = dates[1] if len(dates) >= 2 else dates[0]
                data["departure_date"] = _normalize_bol_date(chosen)
    if not data["vessel_name"]:
        m_ves = re.search(
            r"VESSEL\s*(?:&|AND)?\s*VOYAGE[^\n]*\n\s*([A-Z][A-Z0-9\s]{2,35}?)\s+\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4}",
            text,
            re.I,
        )
        if m_ves:
            data["vessel_name"] = " ".join(m_ves.group(1).split())
    if not data["departure_date"]:
        m_onboard = re.search(
            r"(?:ONBOARD\s*DATE|LADEN\s*ON\s*BOARD)\s*[:\s]*([A-Z]{3}\s+\d{1,2}\s+\d{4}|\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4})",
            text,
            re.I,
        )
        if m_onboard:
            data["departure_date"] = m_onboard.group(1).strip()

    po_tokens = _collect_po_tokens(text)
    if po_tokens:
        data["po_numbers"] = list(dict.fromkeys(po_tokens))
        data["po_no"] = "; ".join(data["po_numbers"])

    line_pair_pattern = (
        r"\b([A-Z]{4}\d{7})\s*/[^\n]*\n\s*/?([A-Z0-9][A-Z0-9-]{4,19})\b"
    )
    if not data.get("container_seal_pairs"):
        pairs_by_container: dict[str, str] = {}
        for match in re.finditer(line_pair_pattern, text):
            container = match.group(1).upper()
            seal = normalize_seal(match.group(2))
            if is_valid_seal(seal) and container not in pairs_by_container:
                pairs_by_container[container] = seal
        for container, seal in _extract_container_seal_pairs(text):
            if container not in pairs_by_container:
                pairs_by_container[container] = seal
        text_containers = list(
            dict.fromkeys(re.findall(r"\b([A-Z]{4}\d{7})\b", text))
        )
        if text_containers:
            for container in text_containers:
                add_container_seal_pair(
                    data, container, pairs_by_container.get(container, "")
                )
        else:
            for container, seal in pairs_by_container.items():
                add_container_seal_pair(data, container, seal)
    else:
        for container, seal in _extract_container_seal_pairs(text):
            add_container_seal_pair(data, container, seal)
        for match in re.finditer(line_pair_pattern, text):
            add_container_seal_pair(data, match.group(1), match.group(2))
    sync_container_seal_legacy(data)
    m_pal = re.search(r"(\d+)\s*PALLET", text, re.I)
    if m_pal:
        data["pallet_count"] = int(m_pal.group(1))
    m_pkg = re.search(r"\b[A-Z]{4}\d{7}/\s*([\d,]+)", text, re.I)
    if not m_pkg:
        m_pkg = re.search(
            r"([\d,]+)\s*(?:CARTONS?|CTNS?|CARTON|BAGS?|CASES?|CASE|PACKAGES?|PKGS?)\b",
            text,
            re.I,
        )
    if m_pkg and not data.get("quantity_cases"):
        data["quantity_cases"] = _to_float(m_pkg.group(1))
    if data["gross_weight_kg"] is None:
        m_gw = re.search(
            r"\b(?:CASES?|CARTONS?|CTNS?|BAGS?)\b.{0,300}?([\d,]+\.\d+)\s+([\d,]+\.\d+)",
            text,
            re.I | re.S,
        )
        if m_gw:
            data["gross_weight_kg"] = _to_float(m_gw.group(1))
    if data["gross_weight_kg"] is None:
        m_gw = re.search(r"([\d,]+\.\d+)\s*KGS?\b", text, re.I)
        if m_gw:
            data["gross_weight_kg"] = _to_float(m_gw.group(1))

    m_voyage = re.search(r"VOYAGE#\s*([A-Z0-9-]+)", text, re.I)
    if m_voyage and data["vessel_name"]:
        data["vessel_name"] = f"{data['vessel_name']} {m_voyage.group(1)}"

    is_telex = (
        (pages and any("ATTACHED SHEET" in page.upper() for page in pages))
        or "HBL NO" in text.upper()
        or "SCAC CODE" in text.upper()
    )
    if is_telex:
        _parse_telex_hbl(text, pages, data)

    # Phase 5.1 / 5.2: Attempt JSON block extraction if embedded, else mark table fallback
    m_json = re.search(r"(\[\s*\{.*?\}\s*\])", text, re.S)
    if m_json:
        try:
            data["bol_table_rows"] = json.loads(m_json.group(1))
        except json.JSONDecodeError:
            data["parse_warnings"].append(
                "BOL JSON parse lỗi; cần dùng nguồn dự phòng (Contract/Excel PL)."
            )
    else:
        data["bol_table_rows"] = [
            {
                "mark_number": data["container_no"] or "N/M",
                "number_of_packages": data["quantity_cases"],
                "description_of_goods": "MIXED NUTS / ROASTED UNSALTED"
                if "NUT" in text.upper()
                else "",
                "gross_weight": data["gross_weight_kg"],
                "measurement": "",
            }
        ]


def _parse_packing_table(text: str, data: dict[str, Any]) -> None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header_idx = next(
        (
            index
            for index, line in enumerate(lines)
            if re.search(r"^(?:Qty|Quantity)\b", line, re.I)
        ),
        -1,
    )
    qty_sum = 0.0
    nw_sum = 0.0
    gw_sum = 0.0
    index = header_idx + 1
    while index < len(lines):
        line = lines[index]
        if re.fullmatch(r"[\d,]+", line) and index + 4 < len(lines):
            qty = _to_float(line)
            # London-style row: qty, PO#, description, pack size, N.W., G.W.
            if (
                index + 5 < len(lines)
                and re.fullmatch(r"\d{5,}", lines[index + 1])
                and re.fullmatch(r"[\d,]+\.\d+", lines[index + 4])
                and re.fullmatch(r"[\d,]+\.\d+", lines[index + 5])
                and not re.fullmatch(r"[\d,.]+", lines[index + 2])
            ):
                qty_sum += qty or 0.0
                nw_sum += _to_float(lines[index + 4]) or 0.0
                gw_sum += _to_float(lines[index + 5]) or 0.0
                index += 6
                continue
            # Loblaw-style row: qty, description, pack size, N.W., G.W.
            if (
                re.fullmatch(r"[\d,]+\.\d+", lines[index + 3])
                and re.fullmatch(r"[\d,]+\.\d+", lines[index + 4])
                and not re.fullmatch(r"[\d,.]+", lines[index + 1])
                and re.search(r"\d", lines[index + 2])
                and "/" in lines[index + 2]
            ):
                qty_sum += qty or 0.0
                nw_sum += _to_float(lines[index + 3]) or 0.0
                gw_sum += _to_float(lines[index + 4]) or 0.0
                index += 5
                continue
        index += 1

    if qty_sum <= 0:
        total_match = re.search(
            r"([\d,]+)\s*\n\s*Total\s*\n\s*([\d,]+\.\d+)\s+([\d,]+\.\d+)",
            text,
            re.I,
        )
        if total_match:
            qty_sum = _to_float(total_match.group(1)) or 0.0
            nw_sum = _to_float(total_match.group(2)) or 0.0
            gw_sum = _to_float(total_match.group(3)) or 0.0
    if qty_sum > 0 and data.get("quantity_cases") is None:
        data["quantity_cases"] = round(qty_sum, 2)
    if nw_sum > 0 and data.get("net_weight_kg") is None:
        data["net_weight_kg"] = round(nw_sum, 2)
    if gw_sum > 0 and data.get("gross_weight_kg") is None:
        data["gross_weight_kg"] = round(gw_sum, 2)


def _parse_packing_list(text: str, data: dict[str, Any]) -> None:
    _parse_commercial_invoice(text, data)
    _parse_packing_table(text, data)
    for container, seal in _extract_container_seal_pairs(text):
        add_container_seal_pair(data, container, seal)


def _parse_coa(text: str, data: dict[str, Any]) -> None:
    m_inv = re.search(r"\b(EX\d{4}-\d+(?:/MP\d+)?)\b", text, re.I)
    if m_inv:
        data["invoice_no"] = m_inv.group(1).upper()
    for m_c in re.finditer(r"\b([A-Z]{4}\d{7})\b", text):
        add_container_seal_pair(data, m_c.group(1))
    m_buy = re.search(r"APPLICANT/BUYER:\s*\n?\s*([^\n]+)", text, re.I)
    if m_buy:
        data["buyer_name"] = m_buy.group(1).strip()
    if "PASS" in text.upper():
        data["coa_result"] = "Pass"
    lots = re.findall(r"\b\d{7,10}\b", text)
    if lots:
        data["lot_numbers"] = list(dict.fromkeys(lots[:10]))


def _parse_document_text(
    doc_type: str,
    text: str,
    data: dict[str, Any],
    parse_warnings: list[str] | None = None,
    pages: list[str] | None = None,
) -> tuple[dict[str, Any], str, str]:
    data["parse_warnings"].extend(parse_warnings or [])
    if not text.strip():
        data["parse_warnings"].append(
            "Không trích xuất được text. Xác thực cấu hình OCR hoặc dùng bản gốc có text layer."
        )
        return data, "PARSE_FALLBACK", ""

    if doc_type == "po_customer":
        _parse_po(text, data)
    elif doc_type == "co":
        _parse_co(text, data)
    elif doc_type == "phyto":
        _parse_phyto(text, data)
    elif doc_type == "bol":
        _parse_bol(text, data, pages=pages)
    elif doc_type == "packing_list":
        _parse_packing_list(text, data)
    elif doc_type == "coa":
        _parse_coa(text, data)
    else:
        _parse_po(text, data)
        _parse_co(text, data)
        if doc_type == "commercial_invoice":
            _parse_commercial_invoice(text, data)

    for field in ("contract_no", "po_no"):
        if data.get(field):
            data[field] = normalize_doc_ref(data[field])

    required_fields = {
        "po_customer": ("po_no", "seller_name", "buyer_name"),
        "co": ("invoice_no", "seller_name", "buyer_name"),
        "phyto": ("contract_no", "phyto_item_name", "net_weight_kg", "gross_weight_kg"),
        "bol": ("port_of_discharge",),
        "commercial_invoice": ("invoice_no",),
        "packing_list": ("invoice_no",),
        "coa": ("invoice_no", "container_no"),
    }.get(doc_type, ())
    missing_fields = [key for key in required_fields if not data.get(key)]
    if missing_fields:
        data["parse_warnings"].append(
            "Tài liệu đọc được nhưng chưa trích xuất đủ trường: "
            + ", ".join(missing_fields)
        )
        return data, "PARSE_PARTIAL", text[:2500]

    if any(
        "độ tin cậy thấp" in warning or "kết quả thấp" in warning
        for warning in data["parse_warnings"]
    ):
        return data, "PARSE_PARTIAL", text[:2500]

    return data, "OK", text[:2500]


def _refine_scanned_phyto(path: Path, data: dict[str, Any]) -> None:
    """Re-read scanned phyto page 1 at native 350 DPI with layout-aware OCR."""
    try:
        with pymupdf.open(path) as doc:
            if len(doc) == 0:
                return
            page = doc[0]
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(350 / 72, 350 / 72), alpha=False
            )
            image = Image.frombytes(
                "RGB", (pixmap.width, pixmap.height), pixmap.samples
            )
    except Exception:
        return
    try:
        layout_text, _confidence = ocr_image_layout(image, dpi=350, psm=4)
    except OCRUnavailableError:
        return
    net_value, gross_value = _parse_phyto_weights(layout_text)
    if net_value is not None:
        data["net_weight_kg"] = net_value
        data["phyto_net_weight"] = _weight_label(net_value)
    if gross_value is not None:
        data["gross_weight_kg"] = gross_value
        data["phyto_gross_weight"] = _weight_label(gross_value)


def parse_pdf_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    data = empty_extracted()
    try:
        pages, warnings = _extract_pdf_pages(path)
    except Exception as exc:
        data["parse_warnings"].append(f"Lỗi đọc PDF: {exc}")
        return data, "PARSE_ERROR", ""
    text = "\n".join(pages)
    if doc_type == "bol":
        _extract_bol_from_pdf_words(path, data)
    elif doc_type == "packing_list":
        try:
            with pymupdf.open(path) as doc:
                pages_words = [page.get_text("words") for page in doc]
            _extract_weight_totals_from_pdf_words(pages_words, data)
        except Exception:
            pass
    result = _parse_document_text(doc_type, text, data, warnings, pages)
    if doc_type == "phyto" and any("OCR trang" in warning for warning in warnings):
        _refine_scanned_phyto(path, result[0])
    return result


def parse_image_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    data = empty_extracted()
    try:
        with Image.open(path) as source_image:
            text, dpi, confidence = ocr_image(source_image)
    except OCRUnavailableError as exc:
        data["parse_warnings"].append(str(exc))
        return data, "PARSE_FALLBACK", ""
    except (OSError, UnidentifiedImageError) as exc:
        data["parse_warnings"].append(f"Lỗi đọc ảnh: {exc}")
        return data, "PARSE_ERROR", ""

    warnings = [f"OCR ảnh: {dpi} DPI, độ tin cậy {confidence:.1f}%."]
    if confidence < 40.0 or len("".join(text.split())) < 20:
        warnings.append("OCR có kết quả thấp; cần đối chiếu bản gốc.")
    return _parse_document_text(doc_type, text, data, warnings)
