"""Partner profiles defining document slots, phases, and sample folders."""

from __future__ import annotations

from typing import Any

from parsers.models import DOC_TYPES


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
        "subtitle": "Export Audit • P1 → P6",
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
                "name": "P1: Chuẩn bị & chứng từ",
                "desc": "Gom chứng từ Dollarama, kiểm tra số chứng từ và người bán/mua",
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ INV & PKL",
                "desc": "Đối chiếu Shipper, Buyer/Applicant, Tên hàng, Qty, N.W., Total và PO ↔ Invoice ↔ Packing List",
            },
            {
                "num": 3,
                "name": "P3: Cảng, lộ trình & tàu",
                "desc": "Đối chiếu cảng xếp/dỡ (HCMC → Montreal) và tên tàu",
            },
            {
                "num": 4,
                "name": "P4: BOL ↔ PKL / INV",
                "desc": "Đối chiếu Container/Seal, số thùng, tổng N.W./G.W. giữa Contract/PKL/BOL",
            },
            {
                "num": 5,
                "name": "P5: COA ↔ Lot Code List",
                "desc": "Đối chiếu số Invoice, Container, kết quả COA và Lot",
            },
            {
                "num": 6,
                "name": "P6: CO CPTPP ↔ INV / BOL",
                "desc": "Đối chiếu Exporter, Importer, Invoice# và mô tả hàng trên CO",
            },
        ],
        "default_thresholds": {1: 80.0, 2: 80.0, 3: 50.0, 4: 80.0, 5: 80.0, 6: 50.0},
    },
    "dan_d_food": {
        "id": "dan_d_food",
        "name": "LONDON DRUG",
        "short_name": "LONDON DRUG",
        "subtitle": "Export Audit • P1 → P5",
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
                "name": "P1: Chuẩn bị & Purchase Orders",
                "desc": "Gom chứng từ London Drug, kiểm tra PO# & Invoice#",
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ P Inv / INV / PKL",
                "desc": "Đối chiếu Shipper, Consignee, Qty, N.W. và Total Amount",
            },
            {
                "num": 3,
                "name": "P3: Cảng, lộ trình, tàu & PKL ↔ B/L",
                "desc": "Đối chiếu cảng, lộ trình, tàu và Seal No, PO Number, Ocean Vessel, Quantity giữa PKL với B/L",
            },
            {
                "num": 4,
                "name": "P4: Telex HBL ↔ PKL / INV",
                "desc": "Đối chiếu Container/Seal, Qty, tổng N.W./G.W. giữa Contract/P Inv/PKL/Telex HBL",
            },
            {
                "num": 5,
                "name": "P5: CO CPTPP ↔ INV / PO",
                "desc": "Đối chiếu PO#, Invoice#, Exporter và Importer trên CO",
            },
        ],
        "default_thresholds": {1: 80.0, 2: 80.0, 3: 50.0, 4: 80.0, 5: 50.0},
    },
    "loblaw": {
        "id": "loblaw",
        "name": "LOBLAWS INC.",
        "short_name": "LOBLAW",
        "subtitle": "Export Audit • P1 → P4",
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
                "name": "P1: Chuẩn bị & PO/Contract",
                "desc": "Kiểm tra số PO/số chứng từ hai chiều và người bán/mua",
            },
            {
                "num": 2,
                "name": "P2: Contract ↔ P Inv / INV / PKL",
                "desc": "Đối chiếu Shipper, Consignee, Tên hàng, Qty, N.W. và Total",
            },
            {
                "num": 3,
                "name": "P3: Cảng, lộ trình & FCR",
                "desc": "Đối chiếu cảng, Means of Transport, Gross Weight, ETD ↔ Onboard, PO# 2 chiều với FCR",
            },
            {
                "num": 4,
                "name": "P4: FCR ↔ PKL / INV",
                "desc": "Đối chiếu Container/Seal, PO# 2 chiều, Qty, tổng N.W./G.W., Means of Transport, ETD ↔ Onboard giữa PKL với FCR",
            },
        ],
        "default_thresholds": {1: 80.0, 2: 80.0, 3: 50.0, 4: 80.0},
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
