# DOF Export Document Audit — Hệ thống Đối chiếu Chứng từ Xuất khẩu

Ứng dụng Desktop / Web offline hỗ trợ kiểm tra, đối chiếu tự động bộ chứng từ xuất khẩu cho **4 đối tác**:
- **SAM'S CLUB** (`sam`) — `Docs IPO26102600008` (P1 → P10)
- **DOLLARAMA L.P.** (`dollarama`) — `EX2611-33` (P1 → P8)
- **DAN-D FOODS / LONDON DRUGS** (`dan_d_food`) — `EX2611-34` (P1 → P7)
- **LOBLAWS INC.** (`loblaw`) — `EX2612-11` (P1 → P5)

---

## 1. Kiến trúc tổng quan hệ thống

```mermaid
flowchart LR
    subgraph UI["Frontend (React + Vite + Tailwind)"]
        SB["Sidebar\n(Chọn Đối tác & Theme)"]
        S1["Step 1: Nạp & Phân loại File"]
        S2["Step 2: Đối chiếu từng Phase\n+ Ngưỡng Fuzzy % + Preview"]
        S3["Step 3: Báo cáo & Xuất Excel"]
        HIS["Lịch sử Audit"]
    end

    subgraph API["Backend FastAPI (webapp/backend/main.py)"]
        EP["REST Endpoints\n/api/partners, /api/sessions,\n/api/classify-files, /run, /report"]
        PP["partner_profiles.py\n(Cấu hình 4 đối tác)"]
        AE["audit_engine.py\n(So khớp Exact / Fuzzy / Weight)"]
        RS["report_service.py\n(Tổng hợp & Xuất Excel)"]
    end

    subgraph PARSE["Offline Parsers (webapp/backend/parsers/)"]
        DISP["__init__.py\n(guess_doc_type + dispatch)"]
        XLS["excel_parser.py\n(.xls / .xlsx)"]
        PDF["pdf_parser.py\n(PyMuPDF + Coordinates)"]
        DOC["docx_parser.py\n(.docx + embedded OCR)"]
        OCR["ocr.py\n(Local Tesseract 300/350 DPI)"]
    end

    DB[("SQLite\naudit.db")]

    SB --> S1 --> S2 --> S3
    SB --> HIS
    UI <--> EP
    EP --> PP
    EP --> DISP
    DISP --> XLS & PDF & DOC
    PDF --> OCR
    DOC --> OCR
    EP --> AE
    EP --> RS
    EP <--> DB
```

---

## 2. Luồng xử lý theo Đối tác & Phase

```mermaid
flowchart TD
    A["Người dùng chọn Đối tác trên Sidebar\n(SAM / DOLLARAMA / DAN-D FOOD / LOBLAW)"] --> B["Sidebar đổi màu, tiêu đề,\nquy trình Phase & nút Nạp Mẫu"]
    B --> C["Step 1: Tạo phiên mới hoặc Nạp Mẫu\n+ Upload Batch / Phân loại tự động"]
    C --> D["Backend Parse toàn bộ chứng từ\n(Excel / PDF Text / OCR / DOCX)"]
    D --> E{"Nhánh Đối tác"}

    E -->|SAM| S["P1: Chuẩn bị -> P2: Contract/INV -> P3: Cảng/IPO\n-> P4: Report/Shelf Life (1 hoặc 2 file)\n-> P5: Phyto -> P6: CO/BOL -> P7: CO/Contract"]
    E -->|DOLLARAMA| DL["P1: PO/SO -> P2: Contract/INV/PKL -> P3: Cảng/Tàu\n-> P4: BOL/PKL -> P5: COA/Lot -> P6: CO CPTPP"]
    E -->|DAN-D FOOD| DD["P1: POs -> P2: Contract/P Inv/INV -> P3: Cảng/Tàu\n-> P4: Telex HBL/PKL -> P5: CO CPTPP"]
    E -->|LOBLAW| LB["P1: PO/SODO -> P2: Contract/P Inv/INV\n-> P3: Cảng/Tàu -> P4: FCR/PKL"]

    S & DL & DD & LB --> F["Step 2: Chạy tuần tự hoặc Chạy toàn bộ\n(Cho phép chỉnh ngưỡng Fuzzy % từng Phase)"]
    F --> G["Step 3: Tổng hợp Báo cáo & Xuất Excel"]
```

---

## 3. Cấu trúc thư mục chính

- `setup.bat`: Cài đặt môi trường tự động (Python packages, Node.js `npm ci`, kiểm tra Tesseract OCR) an toàn trên mọi máy.
- `push_to_github.bat`: Đẩy code + Git LFS lên GitHub an toàn (không ghi đè cứng `origin`).
- `webapp/backend/`: FastAPI server, `partner_profiles.py`, `audit_engine.py`, `report_service.py`, `parsers/`, `standalone_launcher.py`, `test_audit.py`.
- `webapp/frontend/`: React + TypeScript + Tailwind UI (`src/config/partners.ts`, `Sidebar.tsx`, `Step1Import.tsx`, `Step2AuditPhases.tsx`, `Step3Report.tsx`, `HistoryView.tsx`).
- `webapp/release/DOF-Export-Audit.exe`: Bản đóng gói Desktop Windows độc lập (PyWebView + FastAPI + Tesseract).
- `webapp/README_EXTRACTION.md`: Giải thích chi tiết cơ chế trích xuất dữ liệu từng loại file, data model và đối chiếu tổng N.W./G.W./Container/Seal.

---

## 4. Hướng dẫn cài đặt & chạy

1. **Cài đặt môi trường lần đầu**:
   ```powershell
   .\setup.bat
   ```
2. **Chạy chế độ phát triển (Dev)**:
   ```powershell
   powershell -ExecutionPolicy Bypass -File webapp\start_dev.ps1
   ```
3. **Chạy kiểm thử Backend**:
   ```powershell
   cd webapp\backend
   python -m pytest -q
   ```
4. **Đóng gói file `.exe` độc lập**:
   ```powershell
   cd webapp\frontend
   npm.cmd run desktop:build
   ```
