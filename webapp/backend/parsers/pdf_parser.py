"""Offline PDF parser for PO, CO (RCEP), Phyto, BOL, and Commercial Invoice."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, UnidentifiedImageError

from .models import empty_extracted
from .ocr import OCRUnavailableError, ocr_image


def _to_float(val: str) -> float | None:
    s = val.strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def _normalize_invoice_date(text: str) -> str:
    months = {
        "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
        "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    }
    separators = r"[\/\s-]+"
    patterns = (
        rf"([A-Za-z]{{3}}){separators}(\d{{1,2}}),?{separators}(\d{{4}})",
        rf"(\d{{1,2}}){separators}([A-Za-z]{{3}}){separators}(\d{{4}})",
    )
    labelled = re.search(r"(?:Invoice\s*)?Date\s*[:\-]?\s*(.{1,30})", text, re.I)
    candidates = [labelled.group(1) if labelled else text, text]
    for candidate in candidates:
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
            text, re.I,
        )
        if m_invoice:
            data["invoice_no"] = m_invoice.group(1).upper()
    if not data["invoice_no"]:
        m_invoice = re.search(r"\b(?:Invoice\s*)?No\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9./_-]*)", text, re.I)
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

    if not data["po_no"]:
        po_hits = re.findall(r"\b(4510\d{6}|48866\d{10,}|IPO\d{8,}|310845|303549)\b", text)
        if po_hits:
            data["po_numbers"] = list(dict.fromkeys(po_hits))
            data["po_no"] = "; ".join(data["po_numbers"])

    if not data["vessel_name"]:
        m_ves = re.search(r"(?:Means?\s+of\s+transport)\s*[:\n]+\s*:?\s*([^\n]+)", text, re.I)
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
        m_item = re.search(r"((?:Cashew|Mixed\s+Nuts?|Member'?s\s+Mark)[^\n]{4,80})", text, re.I)
        if m_item:
            data["commodity_name"] = m_item.group(1).strip()

    if data["total_amount"] is None:
        m_tot = re.search(r"TOTAL[^\n]*?\$\s*([\d,]+\.\d{2})", text, re.I)
        if m_tot:
            data["total_amount"] = _to_float(m_tot.group(1))

    m_container = re.search(
        r"(?:Container|Cont(?:ainer)?)(?:\s*(?:No\.?|Number|#)\s*[:#-]?\s*|\s*[:#-]\s*)([A-Z]{4}\d{7})",
        text,
        re.I,
    )
    if m_container:
        data["container_no"] = m_container.group(1).upper()
    if not data["container_no"]:
        m_container = re.search(r"\b([A-Z]{4}\d{7})\b", text, re.I)
        if m_container:
            data["container_no"] = m_container.group(1).upper()

    m_pair = re.search(
        r"\b([A-Z]{4}\d{7})\s*[/-]\s*([A-Z0-9][A-Z0-9\-]{4,19})\b",
        text,
        re.I,
    )
    if m_pair:
        data["container_no"] = m_pair.group(1).upper()
        data["seal_no"] = m_pair.group(2).upper()

    m_seal = re.search(
        r"Seal(?:\s*(?:No\.?|Number|#))?\s*[:#-]\s*([A-Z0-9][A-Z0-9\-]{4,19})",
        text,
        re.I,
    )
    if m_seal:
        data["seal_no"] = m_seal.group(1).upper()
    elif data["container_no"] and not data["seal_no"]:
        m_seal = re.search(
            rf"{re.escape(data['container_no'])}\s*[/-]\s*([A-Z0-9]{{5,20}})",
            text,
            re.I,
        )
        if m_seal:
            data["seal_no"] = m_seal.group(1).upper()

    m_weights = re.search(
        r"([0-9,]+\.\d{2})\s*\|\s*([0-9,]+\.\d{2})",
        text,
    )
    if m_weights:
        data["net_weight_kg"] = _to_float(m_weights.group(1))
        data["gross_weight_kg"] = _to_float(m_weights.group(2))

    m_quantity = re.search(r"([0-9,]+\.\d{2})\s+[0-9,]+\.\d{2}\s*\|\s*[0-9,]+\.\d{2}", text)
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


def _extract_pdf_text(path: Path) -> tuple[str, list[str]]:
    pages: list[str] = []
    warnings: list[str] = []
    with pymupdf.open(str(path)) as doc:
        for page_number, page in enumerate(doc, start=1):
            page_text = page.get_text("text")
            native_char_count = len("".join(page_text.split()))
            if native_char_count >= 20:
                pages.append(page_text)
                continue

            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            try:
                ocr_text, dpi, confidence = ocr_image(image)
            except OCRUnavailableError as exc:
                warnings.append(f"Trang {page_number}: {exc}")
                pages.append(page_text)
                continue

            pages.append("\n".join(part for part in (page_text, ocr_text) if part.strip()))
            warnings.append(f"OCR trang {page_number}: {dpi} DPI, độ tin cậy {confidence:.1f}%.")
            if confidence < 40.0 or len("".join(ocr_text.split())) < 20:
                warnings.append(f"OCR trang {page_number} có kết quả thấp; cần đối chiếu bản gốc.")

    return "\n".join(pages), warnings


def _parse_po(text: str, data: dict[str, Any]) -> None:
    m_po = re.search(r"(?:PO\s*Number|Order\s*#|Purchase\s*Order\s*#|P\.?O\.?#)\s*[:#\s]*([A-Z0-9\-]{5,})", text, re.I)
    if m_po:
        data["po_no"] = m_po.group(1).strip()
        data["contract_no"] = m_po.group(1).strip()
    if not data["po_no"]:
        po_hits = re.findall(r"\b(4510\d{6}|48866\d{10,}|2609\.\d+|310845|303549)\b", text)
        if po_hits:
            data["po_numbers"] = list(dict.fromkeys(po_hits))
            data["po_no"] = "; ".join(data["po_numbers"])
    m_dt = re.search(r"(?:PO|Order)\s*Date[:\s]+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text, re.I)
    if m_dt:
        data["po_date"] = m_dt.group(1).strip()
    m_vendor = re.search(r"(?:Vendor\s*Name|DAN ON FOODS[^\n]+)\s*\n?\s*(.+)?", text, re.I)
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
        m_buy = re.search(r"(?:DOLLARAMA\s+L\.?P\.?|London\s+Drugs\s+Limited|DAN-D\s+FOODS[^\n]*|Loblaws?\s+Inc\.?)", text, re.I)
        if m_buy:
            data["buyer_name"] = m_buy.group(0).strip()
            data["consignee"] = data["buyer_name"]
    m_qty = re.search(r"([\d,]+)\s*(?:CTN|CS|CASE|Carton)", text, re.I)
    if m_qty:
        data["quantity_cases"] = _to_float(m_qty.group(1))
    m_amt = re.search(r"Total\s*(?:Amount|Value)?[:\s]*\$?\s*([\d,]+\.\d{2})", text, re.I)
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
                i for i in range(description_header + 1, len(lines))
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
    m_po = re.search(r"(IPO\d{8,}|4510\d{6}|48866\d{10,}|310845)", text, re.I)
    if m_po:
        data["contract_no"] = m_po.group(1).strip()
        data["po_no"] = m_po.group(1).strip()
    m_hs = re.search(r"\b(\d{6,8})\b", text)
    if m_hs and "200819" in text:
        data["hs_code"] = "200819"

    if not data["invoice_date"]:
        data["invoice_date"] = _normalize_invoice_date(text)

    # Section 4.0 Means of transport and routes
    m_dep = re.search(r"Departure\s*date[:\s]*([0-9A-Za-z\s,./-]+?)(?:\n|Port|Vessel|$)", text, re.I)
    if m_dep:
        data["departure_date"] = m_dep.group(1).strip()
    m_pod = re.search(r"Port\s*of\s*discharge[:\s]*([A-Za-z\s,.-]+?)(?:\n|Vessel|$)", text, re.I)
    if m_pod:
        data["port_of_discharge"] = m_pod.group(1).strip()
    m_ves = re.search(r"Vessel\s*(?:name|'s\s*name)?[:\s]*([A-Za-z0-9\s\-/]+?)(?:\n|$)", text, re.I)
    if m_ves:
        data["vessel_name"] = m_ves.group(1).strip()

    # Fallback search for known vessel/port patterns if labels are split across lines
    if not data["vessel_name"]:
        m_v2 = re.search(r"(EVER\s+WORLD[^\n]*)", text, re.I)
        if m_v2:
            data["vessel_name"] = m_v2.group(1).strip()
    if not data["port_of_discharge"]:
        m_p2 = re.search(r"(SHEKOU\s*,?\s*CHINA|SHEKOU)", text, re.I)
        if m_p2:
            data["port_of_discharge"] = m_p2.group(1).strip()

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


def _parse_phyto(text: str, data: dict[str, Any]) -> None:
    m_exp = re.search(r"DAN ON FOODS[^\n]+", text, re.I)
    if m_exp:
        data["seller_name"] = m_exp.group(0).strip()
    m_imp = re.search(r"SAM'S\s*\(SHANGHAI\)[^\n]+", text, re.I)
    if m_imp:
        data["buyer_name"] = m_imp.group(0).strip()
    m_po = re.search(r"(IPO\d{8,}|EX\d{4}-\d+(?:/MP\d)?)", text, re.I)
    if m_po:
        data["contract_no"] = m_po.group(1).strip()
    m_pod = re.search(r"(?:Port\s*of\s*discharge|Point\s*of\s*entry)[:\s]*([A-Za-z\s,.-]+?)(?:\n|$)", text, re.I)
    if m_pod:
        data["port_of_discharge"] = m_pod.group(1).strip()
    elif "SHEKOU" in text.upper():
        data["port_of_discharge"] = "SHEKOU, CHINA"

    item_match = re.search(r"([^\n]+?)\s+N\.?\s*W\.?\s*:", text, re.I)
    if item_match:
        data["phyto_item_name"] = item_match.group(1).strip(" \t:-")
        data["commodity_name"] = data["phyto_item_name"]

    weight_matches = (
        ("net", r"N\.?\s*W\.?\s*:\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?\b)"),
        ("gross", r"G\.?\s*W\.?\s*:\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?\b)"),
    )
    for kind, pattern in weight_matches:
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        value = _to_float(match.group(1))
        if value is None:
            continue
        if kind == "net":
            data["net_weight_kg"] = value
            data["phyto_net_weight"] = f"{match.group(1)} KGS"
        else:
            data["gross_weight_kg"] = value
            data["phyto_gross_weight"] = f"{match.group(1)} KGS"


def _normalize_bol_date(raw: str) -> str:
    months = {
        "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
        "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
    }
    m = re.search(r"(\d{1,2})\s+([A-Z]{3})\.?,?\s+(\d{4})", raw, re.I)
    if m:
        month = months.get(m.group(2).upper())
        if month:
            return f"{int(m.group(1)):02d}/{month:02d}/{int(m.group(3)):04d}"
    return raw.strip()


def _extract_bol_from_pdf_words(path: Path, data: dict[str, Any]) -> None:
    try:
        with pymupdf.open(path) as doc:
            if len(doc) == 0:
                return
            words = doc[0].get_text("words")
    except Exception:
        return

    containers: list[str] = []
    seals: list[str] = []
    for x0, y0, _x1, _y1, word, *_ in words:
        m_c = re.fullmatch(r"([A-Z]{4}\d{7})/?", word.strip().upper())
        if not m_c:
            continue
        c_num = m_c.group(1)
        if c_num not in containers:
            containers.append(c_num)
        # Look for seal directly below at the same x-column
        candidates = [
            (wy0, wtext.strip().upper())
            for wx0, wy0, _wx1, _wy1, wtext, *_ in words
            if 0 < (wy0 - y0) <= 25
            and abs(wx0 - x0) <= 25
            and re.fullmatch(r"[A-Z0-9\-]{5,20}", wtext.strip().upper())
            and not re.fullmatch(r"\d+", wtext.strip())
            and not re.fullmatch(r"[A-Z]{4}\d{7}/?", wtext.strip().upper())
        ]
        if candidates:
            candidates.sort(key=lambda item: item[0])
            seal_val = candidates[0][1]
            if seal_val not in seals:
                seals.append(seal_val)

    if containers:
        data["container_no"] = "; ".join(containers)
    if seals:
        data["seal_no"] = "; ".join(seals)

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


def _parse_bol(text: str, data: dict[str, Any]) -> None:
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
    if "HO CHI MINH" in text.upper() or "SAIGON" in text.upper():
        data["port_of_loading"] = "HO CHI MINH CITY"
    if "SHEKOU" in text.upper():
        data["port_of_discharge"] = "SHEKOU"
        data["place_of_delivery"] = "SHEKOU"
        data["destination"] = "SHEKOU"
    elif "MONTREAL" in text.upper():
        data["port_of_discharge"] = "MONTREAL, CANADA"
        data["place_of_delivery"] = "MONTREAL, CANADA"
        data["destination"] = "MONTREAL, CANADA"
    elif "VANCOUVER" in text.upper():
        data["port_of_discharge"] = "VANCOUVER, CANADA"
        data["place_of_delivery"] = "VANCOUVER, CANADA"
        data["destination"] = "VANCOUVER, CANADA"
    if not data["vessel_name"]:
        m_ves_line = re.search(r"\b(YM\s+WIND\s+\w+|MSC\s+ROMA\s+\w+|ONE\s+MILLAU\s+\w+)\b", text, re.I)
        if m_ves_line:
            data["vessel_name"] = " ".join(m_ves_line.group(1).split())
    if not data["departure_date"]:
        m_onboard = re.search(r"(?:ONBOARD\s*DATE|LADEN\s*ON\s*BOARD)\s*[:\s]*([A-Z]{3}\s+\d{1,2}\s+\d{4}|\d{1,2}\s+[A-Z]{3}\.?,?\s+\d{4})", text, re.I)
        if m_onboard:
            data["departure_date"] = m_onboard.group(1).strip()

    if not data["container_no"]:
        cntrs = list(dict.fromkeys(re.findall(r"\b([A-Z]{4}\d{7})\b", text)))
        if cntrs:
            data["container_no"] = "; ".join(cntrs)
    if not data["seal_no"]:
        m_seal = re.search(r"SEAL(?:\s*NO\.?)?[:\s]*([A-Z0-9\-]{5,})", text, re.I)
        if m_seal:
            data["seal_no"] = m_seal.group(1)
        else:
            line_seals = re.findall(
                r"\b[A-Z]{4}\d{7}/[^\n]*\n\s*([A-Z0-9\-]{5,20})\b",
                text,
            )
            valid_seals = [
                s for s in dict.fromkeys(line_seals) if not re.fullmatch(r"\d+", s)
            ]
            if valid_seals:
                data["seal_no"] = "; ".join(valid_seals)
    m_pal = re.search(r"(\d+)\s*PALLET", text, re.I)
    if m_pal:
        data["pallet_count"] = int(m_pal.group(1))
    m_pkg = re.search(r"\b[A-Z]{4}\d{7}/\s*([\d,]+)", text, re.I)
    if not m_pkg:
        m_pkg = re.search(r"([\d,]+)\s*(?:CARTONS|CTNS|BAGS|CASES)", text, re.I)
    if m_pkg:
        data["quantity_cases"] = _to_float(m_pkg.group(1))
    m_gw = re.search(r"\bCASE\b.{0,300}?([\d,]+\.\d+)\s+([\d,]+\.\d+)", text, re.I | re.S)
    if m_gw:
        data["gross_weight_kg"] = _to_float(m_gw.group(1))
    if data["gross_weight_kg"] is None:
        m_gw = re.search(r"([\d,]+\.\d+)\s*KGS?\b", text, re.I)
    if m_gw:
        data["gross_weight_kg"] = _to_float(m_gw.group(1))

    m_voyage = re.search(r"VOYAGE#\s*([A-Z0-9-]+)", text, re.I)
    if m_voyage and data["vessel_name"]:
        data["vessel_name"] = f"{data['vessel_name']} {m_voyage.group(1)}"

    # Phase 5.1 / 5.2: Attempt JSON block extraction if embedded, else mark table fallback
    m_json = re.search(r"(\[\s*\{.*?\}\s*\])", text, re.S)
    if m_json:
        try:
            data["bol_table_rows"] = json.loads(m_json.group(1))
        except json.JSONDecodeError:
            data["parse_warnings"].append("BOL JSON parse lỗi; cần dùng nguồn dự phòng (Contract/Excel PL).")
    else:
        data["bol_table_rows"] = [
            {
                "mark_number": data["container_no"] or "N/M",
                "number_of_packages": data["quantity_cases"],
                "description_of_goods": "MIXED NUTS / ROASTED UNSALTED" if "NUT" in text.upper() else "",
                "gross_weight": data["gross_weight_kg"],
                "measurement": "",
            }
        ]


def _parse_packing_list(text: str, data: dict[str, Any]) -> None:
    _parse_commercial_invoice(text, data)
    m_cs = re.search(r"\b([A-Z]{4}\d{7})\s*/\s*([A-Z0-9\-]{5,20})", text, re.I)
    if m_cs:
        data["container_no"] = m_cs.group(1).upper()
        data["seal_no"] = m_cs.group(2).upper()


def _parse_coa(text: str, data: dict[str, Any]) -> None:
    m_inv = re.search(r"\b(EX\d{4}-\d+(?:/MP\d+)?)\b", text, re.I)
    if m_inv:
        data["invoice_no"] = m_inv.group(1).upper()
    m_c = re.search(r"\b([A-Z]{4}\d{7})\b", text)
    if m_c:
        data["container_no"] = m_c.group(1).upper()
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
        _parse_bol(text, data)
    elif doc_type == "packing_list":
        _parse_packing_list(text, data)
    elif doc_type == "coa":
        _parse_coa(text, data)
    else:
        _parse_po(text, data)
        _parse_co(text, data)
        if doc_type == "commercial_invoice":
            _parse_commercial_invoice(text, data)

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
            "Tài liệu đọc được nhưng chưa trích xuất đủ trường: " + ", ".join(missing_fields)
        )
        return data, "PARSE_PARTIAL", text[:2500]

    if any(
        "độ tin cậy thấp" in warning or "kết quả thấp" in warning
        for warning in data["parse_warnings"]
    ):
        return data, "PARSE_PARTIAL", text[:2500]

    return data, "OK", text[:2500]


def parse_pdf_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]:
    data = empty_extracted()
    try:
        text, warnings = _extract_pdf_text(path)
    except Exception as exc:
        data["parse_warnings"].append(f"Lỗi đọc PDF: {exc}")
        return data, "PARSE_ERROR", ""
    if doc_type == "bol":
        _extract_bol_from_pdf_words(path, data)
    return _parse_document_text(doc_type, text, data, warnings)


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
