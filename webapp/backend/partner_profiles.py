"""Partner profiles defining document slots, phases, and sample folders."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from parsers.models import DOC_TYPES

AUDIT_LOGIC_VERSION = "2026-12-blindspots-v2"


def _doc_meta(
    key: str, label: str | None = None, required: str | None = None
) -> dict[str, str]:
    base = next(
        (d for d in DOC_TYPES if d["key"] == key),
        {"key": key, "label": key, "required": "false"},
    )
    return {
        "key": key,
        "label": label or base["label"],
        "required": required if required is not None else base["required"],
    }


PARTNER_PROFILES: dict[str, dict[str, Any]] = {
    "sam": {
        "id": "sam",
        "name": "SAM'S CLUB",
        "short_name": "SAM",
        "subtitle": "Export Audit • P1 → P10",
        "sample_folder": "SAM document",
        "sample_title": "Audit Xuất Khẩu SAM • IPO26102600008",
        "doc_types": [
            _doc_meta("contract_word"),
            _doc_meta("po_customer"),
            _doc_meta("excel_inv_pl"),
            _doc_meta("commercial_invoice"),
            _doc_meta("phyto"),
            _doc_meta("co"),
            _doc_meta("bol"),
            _doc_meta("doc_report"),
            _doc_meta("co_lot_list"),
        ],
        "phases": [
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
                "desc": "Đối chiếu Container/Seal giữa Commercial Invoice và BOL (không fallback sang Report/Contract)",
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
                "has_fuzzy": False,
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
        ],
        "default_thresholds": {
            1: 80.0,
            2: 80.0,
            3: 80.0,
            4: 50.0,
            5: 50.0,
            6: 80.0,
            7: 80.0,
            8: 80.0,
            9: 80.0,
            10: 50.0,
        },
    },
    "dollarama": {
        "id": "dollarama",
        "name": "DOLLARAMA L.P.",
        "short_name": "DOLLARAMA",
        "subtitle": "Export Audit • P1 → P8",
        "sample_folder": r"Dolarrama\EX2611-33, PO#4510559492 & 4510559493",
        "sample_title": "Audit Xuất Khẩu DOLLARAMA • EX2611-33",
        "doc_types": [
            _doc_meta("contract_word", "Contract (Excel)", "true"),
            _doc_meta("po_customer", "SO / PO khách hàng (PDF)", "false"),
            _doc_meta("excel_inv_pl", "Excel Packing List / Inv", "true"),
            _doc_meta("commercial_invoice", "Commercial Invoice (PDF)", "false"),
            _doc_meta("packing_list", "Packing List (PDF)", "true"),
            _doc_meta("co", "CO CPTPP (PDF / Excel)", "true"),
            _doc_meta("bol", "BOL Draft (ONE Line)", "false"),
            _doc_meta("coa", "COA (Certificate of Analysis)", "false"),
            _doc_meta("co_lot_list", "Lot Code List (Excel)", "false"),
        ],
        "phases": [
            {
                "num": 1,
                "name": "P1: Contract ↔ Commercial Invoice",
                "desc": "Đủ bộ chứng từ, SoT, Parser, Số chứng từ/Invoice, Người bán & Người mua, Shipper",
                "has_fuzzy": True,
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ Excel Packing List / Inv",
                "desc": "Buyer ↔ Applicant, Tên hàng, Qty & Total, Tổng N.W. & G.W.",
                "has_fuzzy": True,
            },
            {
                "num": 3,
                "name": "P3: SO/PO ↔ Excel Packing List / Inv",
                "desc": "Đối chiếu PO# (2 chiều) giữa SO/PO và Excel Packing List/Inv",
                "has_fuzzy": False,
            },
            {
                "num": 4,
                "name": "P4: Commercial Invoice ↔ BOL",
                "desc": "Đối chiếu cảng xếp/dỡ và tên tàu giữa Commercial Invoice và BOL",
                "has_fuzzy": True,
            },
            {
                "num": 5,
                "name": "P5: Packing List ↔ BOL",
                "desc": "Đối chiếu Container & Seal, Qty & G.W. giữa Packing List và BOL",
                "has_fuzzy": False,
            },
            {
                "num": 6,
                "name": "P6: Excel Packing List ↔ Packing List",
                "desc": "Đối chiếu Qty và tổng N.W./G.W. giữa Excel Packing List và Packing List",
                "has_fuzzy": False,
            },
            {
                "num": 7,
                "name": "P7: COA ↔ Lot Code List",
                "desc": "Đối chiếu Invoice & Container với Lot Code List và kết quả COA",
                "has_fuzzy": False,
            },
            {
                "num": 8,
                "name": "P8: CO ↔ Commercial Invoice",
                "desc": "Đối chiếu Exporter & Importer và Số Invoice giữa CO và Commercial Invoice",
                "has_fuzzy": True,
            },
        ],
        "default_thresholds": {
            1: 80.0,
            2: 80.0,
            3: 80.0,
            4: 50.0,
            5: 80.0,
            6: 80.0,
            7: 80.0,
            8: 50.0,
        },
    },
    "dan_d_food": {
        "id": "dan_d_food",
        "name": "LONDON DRUG",
        "short_name": "LONDON DRUG",
        "subtitle": "Export Audit • P1 → P7",
        "sample_folder": r"London drug\EX2611-34, PO#310845",
        "sample_title": "Audit Xuất Khẩu LONDON DRUG • EX2611-34",
        "doc_types": [
            _doc_meta("contract_word", "Contract (Excel)", "true"),
            _doc_meta("po_customer", "Purchase Order (PDF)", "false"),
            _doc_meta("excel_inv_pl", "P Inv (Excel)", "true"),
            _doc_meta("commercial_invoice", "Commercial Invoice (PDF)", "false"),
            _doc_meta("packing_list", "Packing List (PDF)", "true"),
            _doc_meta("co", "CO CPTPP (PDF / Excel)", "true"),
            _doc_meta("bol", "Telex HBL (Bill of Lading)", "false"),
        ],
        "phases": [
            {
                "num": 1,
                "name": "P1: Contract ↔ Commercial Invoice",
                "desc": "Đủ bộ chứng từ, SoT, Parser, Số chứng từ/Invoice, Người bán & Người mua, Shipper, Consignee",
                "has_fuzzy": True,
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ Excel P Inv",
                "desc": "Đối chiếu Tên hàng, Qty và tổng N.W. & G.W. giữa Contract và Excel P Inv",
                "has_fuzzy": True,
            },
            {
                "num": 3,
                "name": "P3: PO ↔ Contract",
                "desc": "Đối chiếu PO# (2 chiều) giữa Purchase Order và Contract",
                "has_fuzzy": False,
            },
            {
                "num": 4,
                "name": "P4: Commercial Invoice ↔ Telex HBL",
                "desc": "Đối chiếu cảng xếp/dỡ và tên tàu/MoT giữa Commercial Invoice và Telex HBL",
                "has_fuzzy": True,
            },
            {
                "num": 5,
                "name": "P5: Packing List ↔ Telex HBL",
                "desc": "Đối chiếu Container & Seal, Qty & G.W. và nhóm Seal/PO/Vessel/Qty giữa Packing List và Telex HBL",
                "has_fuzzy": False,
            },
            {
                "num": 6,
                "name": "P6: Excel P Inv ↔ Packing List",
                "desc": "Đối chiếu Qty và tổng N.W./G.W. giữa Excel P Inv và Packing List",
                "has_fuzzy": False,
            },
            {
                "num": 7,
                "name": "P7: CO ↔ Commercial Invoice",
                "desc": "Đối chiếu Exporter & Importer và Số Invoice giữa CO và Commercial Invoice",
                "has_fuzzy": True,
            },
        ],
        "default_thresholds": {
            1: 80.0,
            2: 80.0,
            3: 80.0,
            4: 50.0,
            5: 80.0,
            6: 80.0,
            7: 50.0,
        },
    },
    "loblaw": {
        "id": "loblaw",
        "name": "LOBLAWS INC.",
        "short_name": "LOBLAW",
        "subtitle": "Export Audit • P1 → P5",
        "sample_folder": r"Loblaw\EX2612-11, PO#488665675635261002, SODO2610.111, loaded Dec 07",
        "sample_title": "Audit Xuất Khẩu LOBLAW • EX2612-11",
        "doc_types": [
            _doc_meta("contract_word", "Contract (Excel)", "true"),
            _doc_meta("excel_inv_pl", "Copy of P Inv (Excel)", "true"),
            _doc_meta("commercial_invoice", "Commercial Invoice (PDF)", "false"),
            _doc_meta("packing_list", "Packing List (PDF)", "true"),
            _doc_meta("bol", "FCR (Forwarder's Cargo Receipt)", "false"),
        ],
        "phases": [
            {
                "num": 1,
                "name": "P1: Contract ↔ Commercial Invoice",
                "desc": "Đủ bộ chứng từ, SoT, Parser, DOC NO, Người bán & Người mua, Shipper, Consignee, Tên hàng",
                "has_fuzzy": True,
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ Excel P Inv",
                "desc": "Đối chiếu PO# (2 chiều), Qty & Total, tổng N.W. & G.W. giữa Contract và Excel P Inv",
                "has_fuzzy": False,
            },
            {
                "num": 3,
                "name": "P3: Excel P Inv ↔ FCR",
                "desc": "Đối chiếu cảng xếp/dỡ, PO# 2 chiều, Means of Transport, Gross Weight, ETD ↔ Onboard",
                "has_fuzzy": True,
            },
            {
                "num": 4,
                "name": "P4: Packing List ↔ FCR",
                "desc": "Đối chiếu Container & Seal, PO# 2 chiều, Qty, G.W., Means of Transport, ETD ↔ Onboard",
                "has_fuzzy": False,
            },
            {
                "num": 5,
                "name": "P5: Contract ↔ Packing List",
                "desc": "Đối chiếu Qty và tổng N.W. & G.W. giữa Contract và Packing List",
                "has_fuzzy": False,
            },
        ],
        "default_thresholds": {1: 80.0, 2: 80.0, 3: 50.0, 4: 80.0, 5: 80.0},
    },
}


def get_partner_profile(partner_id: str | None) -> dict[str, Any]:
    key = (partner_id or "sam").strip().lower()
    return PARTNER_PROFILES.get(key, PARTNER_PROFILES["sam"])


def get_partner_phase_definitions(partner_id: str | None) -> list[dict[str, Any]]:
    return list(get_partner_profile(partner_id)["phases"])


def get_partner_active_phase_nums(partner_id: str | None) -> list[int]:
    return [int(p["num"]) for p in get_partner_phase_definitions(partner_id)]


def get_partner_doc_types(partner_id: str | None) -> list[dict[str, str]]:
    return list(get_partner_profile(partner_id)["doc_types"])


def get_partner_profile_version(partner_id: str | None) -> str:
    phases = [
        {"num": p["num"], "name": p["name"], "desc": p["desc"]}
        for p in get_partner_phase_definitions(partner_id)
    ]
    payload = json.dumps(
        {"logic": AUDIT_LOGIC_VERSION, "phases": phases},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
