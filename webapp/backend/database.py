"""SQLite persistence layer for Export Document Audit sessions and Phase 0-8 results."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Optional

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR = Path(os.environ.get("DOF_DATA_DIR", DEFAULT_DATA_DIR)).expanduser().resolve()
DB_PATH = DATA_DIR / "audit.db"


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS audit_sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                po_number TEXT DEFAULT '',
                contract_no TEXT DEFAULT '',
                source_of_truth_json TEXT NOT NULL DEFAULT '{}',
                current_phase INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'IN_PROGRESS',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                doc_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                parse_status TEXT NOT NULL DEFAULT 'OK',
                fallback_used INTEGER NOT NULL DEFAULT 0,
                extracted_json TEXT NOT NULL DEFAULT '{}',
                raw_preview TEXT DEFAULT '',
                FOREIGN KEY (session_id) REFERENCES audit_sessions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS phase_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                phase_num INTEGER NOT NULL,
                phase_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                confirmed INTEGER NOT NULL DEFAULT 0,
                summary_text TEXT DEFAULT '',
                checks_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                UNIQUE(session_id, phase_num),
                FOREIGN KEY (session_id) REFERENCES audit_sessions(id) ON DELETE CASCADE
            );
            """
        )


def dict_from_row(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    d = dict(row)
    for key in ("source_of_truth_json", "extracted_json", "checks_json"):
        if key in d and isinstance(d[key], str):
            try:
                d[key[:-5]] = json.loads(d[key])
            except json.JSONDecodeError:
                d[key[:-5]] = {} if key != "checks_json" else []
    return d
