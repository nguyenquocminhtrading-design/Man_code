"""Canonical document types and extracted data structures."""

from __future__ import annotations

from typing import Any

DOC_TYPES: list[dict[str, str]] = [
    {"key": "contract_word", "label": "Contract (Word/PDF)", "required": "true"},
    {"key": "po_customer", "label": "PO khách hàng", "required": "false"},
    {"key": "excel_inv_pl", "label": "Excel Invoice-Packing List", "required": "true"},
    {"key": "commercial_invoice", "label": "Commercial Invoice", "required": "false"},
    {"key": "packing_list", "label": "Packing List (PDF)", "required": "false"},
    {"key": "phyto", "label": "Phyto (Phytosanitary Certificate)", "required": "true"},
    {"key": "co", "label": "CO (Certificate of Origin)", "required": "true"},
    {"key": "bol", "label": "BOL (Bill of Lading)", "required": "false"},
    {
        "key": "doc_report",
        "label": "File doc report (NSX / BBD) — tùy chọn nếu đã có Shelf life",
        "required": "false",
    },
    {"key": "coa", "label": "COA (Certificate of Analysis)", "required": "false"},
    {
        "key": "co_lot_list",
        "label": "CO list theo lot / Shelf life / BBD",
        "required": "false",
    },
]


def empty_extracted() -> dict[str, Any]:
    return {
        "contract_no": "",
        "po_no": "",
        "invoice_no": "",
        "invoice_date": "",
        "contract_date": "",
        "po_date": "",
        "seller_name": "",
        "seller_phone": "",
        "seller_fax": "",
        "buyer_name": "",
        "applicant": "",
        "shipper": "",
        "consignee": "",
        "commodity_name": "",
        "quantity_cases": None,
        "unit_price": None,
        "total_amount": None,
        "net_weight_kg": None,
        "gross_weight_kg": None,
        "port_of_loading": "",
        "port_of_discharge": "",
        "destination": "",
        "place_of_delivery": "",
        "vessel_name": "",
        "means_of_transport": "",
        "departure_date": "",
        "etd": "",
        "on_board_date": "",
        "received_on": "",
        "carrier": "",
        "container_no": "",
        "seal_no": "",
        "pallet_count": None,
        "shuttle_no": "",
        "lot_numbers": [],
        "manufacture_date": "",
        "best_before_date": "",
        "bol_table_rows": [],
        "phyto_item_name": "",
        "phyto_net_weight": "",
        "phyto_gross_weight": "",
        "hs_code": "",
        "booking_no": "",
        "po_numbers": [],
        "coa_result": "",
        "parse_warnings": [],
    }
