"""Shared normalization and aggregation helpers for parsed document fields."""

from __future__ import annotations

import re
from typing import Any

CONTAINER_RE = re.compile(r"^[A-Z]{4}\d{7}$")
SEAL_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{4,19}$")
_IPO_REF_RE = re.compile(r"\bIPO\s*(\d{8,})\b", re.I)

SEAL_STOPWORDS = {
    "MARKS",
    "NUMBERS",
    "SHIPPED",
    "RECEIVED",
    "ONBOARD",
    "BOARD",
    "DESCRIPTION",
    "GOODS",
    "CNTR",
    "SEAL",
    "VOYAGE",
    "VESSEL",
    "CARTONS",
    "CARGO",
    "FCL",
    "CY",
    "ONLY",
    "DRAFT",
    "NON",
    "NEGOTIABLE",
    "AGENT",
    "SIGNED",
    "OCEAN",
    "NETWORK",
    "EXPRESS",
    "LIMITED",
    "TYPE",
    "MOVEMENT",
    "NOS",
    "AND",
    "THE",
    "FOR",
    "WITH",
    "PLACEHOLDER",
    "N/A",
    "NA",
    "NONE",
    "N/M",
    "TBD",
}


def is_container_number(token: Any) -> bool:
    return bool(CONTAINER_RE.fullmatch(str(token or "").strip().upper()))


def normalize_doc_ref(value: Any) -> str:
    """Normalize document references such as 'IPO 26110500046' to 'IPO26110500046'."""
    text = str(value or "").strip()
    if not text:
        return ""
    return _IPO_REF_RE.sub(lambda match: f"IPO{match.group(1)}", text)


def normalize_seal(token: Any) -> str:
    return str(token or "").strip().lstrip("/").strip().upper()


def is_valid_seal(token: Any) -> bool:
    value = normalize_seal(token)
    if not SEAL_RE.fullmatch(value):
        return False
    if value in SEAL_STOPWORDS or re.fullmatch(r"\d+", value):
        return False
    if CONTAINER_RE.fullmatch(value):
        return False
    return any(ch.isalpha() for ch in value) and any(ch.isdigit() for ch in value)


def sync_container_seal_legacy(data: dict[str, Any]) -> None:
    pairs = data.get("container_seal_pairs") or []
    if not pairs:
        return
    containers = [
        pair["container_no"]
        for pair in pairs
        if pair.get("container_no")
    ]
    seals = [
        pair["seal_no"]
        for pair in pairs
        if pair.get("seal_no")
    ]
    if containers:
        data["container_no"] = "; ".join(dict.fromkeys(containers))
    if seals:
        data["seal_no"] = "; ".join(dict.fromkeys(seals))


def add_container_seal_pair(
    data: dict[str, Any], container: Any, seal: Any = ""
) -> None:
    container_value = str(container or "").strip().upper()
    seal_value = normalize_seal(seal)
    if not is_container_number(container_value):
        return
    if seal_value and not is_valid_seal(seal_value):
        seal_value = ""

    pairs = data.setdefault("container_seal_pairs", [])
    existing = next(
        (pair for pair in pairs if pair.get("container_no") == container_value),
        None,
    )
    if existing is None:
        pairs.append({"container_no": container_value, "seal_no": seal_value})
    elif seal_value and not existing.get("seal_no"):
        existing["seal_no"] = seal_value
    elif seal_value and existing.get("seal_no") != seal_value:
        if not any(
            pair.get("container_no") == container_value
            and pair.get("seal_no") == seal_value
            for pair in pairs
        ):
            pairs.append({"container_no": container_value, "seal_no": seal_value})
    sync_container_seal_legacy(data)


def add_lot_row(
    data: dict[str, Any],
    *,
    lot: str = "",
    manufacture_date: str = "",
    best_before_date: str = "",
    quantity_cases: float | None = None,
    description: str = "",
) -> None:
    lot_value = str(lot or "").strip()
    mfg_value = str(manufacture_date or "").strip()
    bbd_value = str(best_before_date or "").strip()
    description_value = str(description or "").strip()
    if not any((lot_value, mfg_value, bbd_value, quantity_cases)):
        return

    row = {
        "lot": lot_value,
        "manufacture_date": mfg_value,
        "best_before_date": bbd_value,
        "quantity_cases": round(quantity_cases, 2)
        if isinstance(quantity_cases, (int, float))
        else None,
        "description": description_value,
    }
    rows = data.setdefault("lot_rows", [])
    if row not in rows:
        rows.append(row)

    if lot_value:
        lots = data.setdefault("lot_numbers", [])
        if lot_value not in lots:
            lots.append(lot_value)
    if mfg_value and not data.get("manufacture_date"):
        data["manufacture_date"] = mfg_value
    if bbd_value and not data.get("best_before_date"):
        data["best_before_date"] = bbd_value


def sum_lot_rows(rows: list[dict[str, Any]]) -> float | None:
    values = [
        float(row["quantity_cases"])
        for row in rows
        if isinstance(row.get("quantity_cases"), (int, float))
        and row["quantity_cases"] > 0
    ]
    if not values:
        return None
    return round(sum(values), 2)


def _numeric_or_none(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def add_container_row(
    data: dict[str, Any],
    *,
    container_no: Any = "",
    seal_no: Any = "",
    quantity_cases: Any = None,
    net_weight_kg: Any = None,
    gross_weight_kg: Any = None,
    description: Any = "",
) -> None:
    container_value = str(container_no or "").strip().upper()
    seal_value = normalize_seal(seal_no)
    if container_value and not is_container_number(container_value):
        container_value = ""
    if seal_value and not is_valid_seal(seal_value):
        seal_value = ""
    quantity = _numeric_or_none(quantity_cases)
    net_weight = _numeric_or_none(net_weight_kg)
    gross_weight = _numeric_or_none(gross_weight_kg)
    description_value = str(description or "").strip()
    if not any(
        (container_value, seal_value, quantity, net_weight, gross_weight)
    ):
        return

    row = {
        "container_no": container_value,
        "seal_no": seal_value,
        "quantity_cases": round(quantity, 2) if quantity is not None else None,
        "net_weight_kg": round(net_weight, 2) if net_weight is not None else None,
        "gross_weight_kg": round(gross_weight, 2)
        if gross_weight is not None
        else None,
        "description": description_value,
    }
    rows = data.setdefault("container_rows", [])
    if row not in rows:
        rows.append(row)
    if container_value:
        add_container_seal_pair(data, container_value, seal_value)


def sum_container_row_field(data: dict[str, Any], field: str) -> float | None:
    rows = data.get("container_rows") or []
    values = [
        float(row[field])
        for row in rows
        if isinstance(row.get(field), (int, float)) and row[field] > 0
    ]
    if not values:
        return None
    return round(sum(values), 2)


def sync_totals_from_container_rows(data: dict[str, Any]) -> None:
    for field in ("quantity_cases", "net_weight_kg", "gross_weight_kg"):
        total = sum_container_row_field(data, field)
        if total is not None:
            data[field] = total


def warn_if_total_mismatch(
    data: dict[str, Any],
    label: str,
    declared: float | None,
    computed: float | None,
    tolerance: float = 0.01,
) -> None:
    if declared is None or computed is None:
        return
    if abs(float(declared) - float(computed)) > tolerance:
        data.setdefault("parse_warnings", []).append(
            f"Tổng TOTAL lệch tổng các dòng ({label}): "
            f"TOTAL={round(float(declared), 2)}, tổng dòng={round(float(computed), 2)}."
        )
