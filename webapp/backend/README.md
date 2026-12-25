# Backend and Windows desktop app

Install the Python dependencies from this directory:

```powershell
python -m pip install -r requirements.txt
```

## Local OCR for scanned files

Scanned PDF pages, PNG/JPG/TIFF files, and images embedded in DOCX reports use local Tesseract. Documents are never sent to an external OCR or preview service. PDF pages are rendered at 300 DPI; if OCR returns fewer than 20 non-whitespace characters or confidence below 40%, the page is retried at 350 DPI. The parser reports OCR use and low-confidence results for manual verification.

On Windows, install Tesseract with English trained data:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact
tesseract --list-langs
```

The standalone desktop EXE bundles the local Tesseract executable, DLLs and English trained data. The build script finds the installation in the usual Program Files locations or `%LOCALAPPDATA%\Programs\Tesseract-OCR`; set `DOF_TESSERACT_CMD` to override it. The EXE does not bundle Vietnamese trained data; the current audited sample uses English-language forms. For a manually started API, set `DOF_OCR_LANG` only to languages installed in `tessdata`.

## Batch upload and filename classification

The import screen accepts multiple files in one selection. Before upload, the frontend calls `POST /api/classify-files`; the backend suggests a document type from filename markers such as `contract`, `PO`/`IPO`, `invoice`, `PHYTO`, `CO`/`RCEP`, `BOL`/`SGN`, `report`/`NSX`, `BBD`/`shelf life`, or `packing list`/`check list`. A contract-named XLS/XLSX is routed to the Excel invoice/packing-list parser; Word/PDF contract files are suggested as contracts. The user can review and change each suggestion. Names without a clear marker remain unclassified and must be assigned manually; they are not silently treated as invoices.

The confirmed batch is sent to `POST /api/sessions/{session_id}/upload-batch` as parallel `files` and `doc_types` form fields. The backend validates the whole batch's types, extensions, and duplicate filenames before saving and parsing its files. Each accepted document keeps the selected type and the original filename in the audit session.

## In-app document preview

- PDF: rendered locally in the app with PDF.js (all pages navigable).
- DOCX: rendered locally using `docx-preview` (full document).
- XLS/XLSX: worksheet cells shown in a scrollable, paginated grid using the existing local `xlrd`/`openpyxl` readers; the backend returns the full workbook without truncating rows or columns (the UI paginates large sheets).
- PNG/JPG/TIFF: shown locally; multi-page TIFF preview exposes every page.

Office previews are intended for side-by-side value checking. They do not promise pixel-perfect print/page layout, Excel styling, charts, or every Word feature. The original source file remains available for download. No OnlyOffice Document Server, Docker, LibreOffice or cloud converter is required.

## Build the standalone Windows desktop EXE

Install Node.js LTS, Python 3.10+, the Python dependencies, and Tesseract with English trained data. From the repository root, run in PowerShell:

```powershell
Set-Location .\webapp\backend
python -m pip install -r requirements.txt
python -m pip install -r ..\desktop\requirements-build.txt
Set-Location .\webapp\frontend
npm ci
npm run desktop:build
```

The build uses PyInstaller `--onefile --windowed` and creates `webapp\release\DOF-Export-Audit.exe`. Double-click the EXE to open the native PyWebView window; FastAPI starts on a temporary loopback-only port and stops when the window closes. The production frontend and English Tesseract engine are embedded. No Node.js, Python, or Tesseract installation is required on the machine that runs the EXE. Windows WebView2 Runtime is required for the native window.

The EXE stores the SQLite database and uploaded files under `%APPDATA%\DOF Export Audit\data`; startup logs go to `%APPDATA%\DOF Export Audit\desktop.log`. This keeps files out of the installation/source folder and preserves data from the previous Electron app. If startup fails, the app shows a Windows error dialog and records details in the log. The EXE is unsigned unless a code-signing certificate is configured.

The desktop app is self-contained and local, not an OnlyOffice client. A true OnlyOffice preview requires a separately deployed Document Server, which is intentionally excluded.

## Backend Python file map

The runtime flow is: [main.py](./main.py) receives the request, [parsers/\_\_init\_\_.py](./parsers/__init__.py) classifies or dispatches the document to a format parser, [database.py](./database.py) persists the extracted result, [audit_engine.py](./audit_engine.py) compares documents phase by phase, and [report_service.py](./report_service.py) builds the final report and Excel export.

In Step 2, users can review phases individually or run and confirm P1–P7 sequentially with one action before opening the final report. P3.4 checks the IPO reference between the Contract workbook and IPO PDF; P4 uses Shelf Life data without BBD; P5 checks the item name from the IPO PDF and keeps the workbook-to-Phyto weight comparison separate.

### Document role rotation, missing files and final score

- For every partner, the audit engine resolves document roles with automatic fallback between equivalent files: `commercial_invoice ↔ packing_list ↔ excel_inv_pl ↔ report.docx/contract_word/doc_report`. A role only falls back when its preferred document is missing; if both sides of a check would resolve to the same single file, the check is marked `THIẾU` instead of comparing a file with itself.
- Missing files never block a phase from running or being confirmed. When CO/Phyto are not uploaded, dependent checks are still created and flagged with status `THIẾU` (not `FAIL`).
- Final score `pass_rate = PASS / (PASS + FAIL)`; `THIẾU` and `NA` checks remain visible as warnings but are excluded from the scoring denominator.

| Python file | Responsibility |
| --- | --- |
| [main.py](./main.py) | FastAPI routes and application orchestration: sessions, single/batch uploads, filename classification, parse invocation, previews, sequential phase execution, check updates, reports, and static frontend serving. |
| [database.py](./database.py) | SQLite data directory and schema for sessions, uploaded-document metadata/extracted fields, and Phase 0–8 results; converts database rows and JSON columns into API dictionaries. |
| [audit_engine.py](./audit_engine.py) | Phase definitions and comparison rules. Normalizes values, calculates fuzzy similarity, compares numbers/weights, creates evidence/status fields, and returns each phase's checks and summary. |
| [report_service.py](./report_service.py) | Aggregates confirmed phase checks, risk groups, pass/fail/missing counts and automation suggestions; generates the downloadable Excel report. |
| [standalone_launcher.py](./standalone_launcher.py) | Direct-launch PyWebView entry point: resolves PyInstaller resources, configures per-user data and local Tesseract, starts FastAPI on loopback, waits for health readiness, opens the native window, and shuts the API down on exit. |
| [parsers/\_\_init\_\_.py](./parsers/__init__.py) | Filename-based document-type suggestions and parser dispatcher for XLS/XLSX, DOCX, PDF, and image files. Unknown filenames stay unclassified. |
| [parsers/models.py](./parsers/models.py) | Canonical document-type metadata and the common empty extracted-field structure used by all parsers. |
| [parsers/excel_parser.py](./parsers/excel_parser.py) | Reads legacy XLS with `xlrd` and XLSX with `openpyxl`; extracts invoice/packing-list, contract, BBD and shelf-life fields, and provides bounded worksheet previews. |
| [parsers/docx_parser.py](./parsers/docx_parser.py) | Reads Word paragraphs, tables and drawing/textbox runs; extracts manufacture/best-before dates and locally OCRs embedded images when those dates are missing. |
| [parsers/pdf_parser.py](./parsers/pdf_parser.py) | Extracts searchable PDF text or rasterizes scanned pages for OCR; parses PO, CO, Phyto, BOL and invoice fields, and handles standalone image documents. |
| [parsers/ocr.py](./parsers/ocr.py) | Configures local Tesseract and language data, performs OCR with confidence scoring, and retries low-quality results at 350 DPI after the 300 DPI pass. |
| [test_audit.py](./test_audit.py) | Pytest regression/integration coverage for fuzzy matching, OCR, document previews, filename classification, batch upload, and the complete sample Phase 0–8 workflow. |
