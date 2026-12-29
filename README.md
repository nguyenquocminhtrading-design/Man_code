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

    E -->|SAM| S["P1: Contract/Report ↔ PO/IPO -> P2: Contract ↔ Invoice/Excel\n-> P3: Commercial Invoice ↔ BOL -> P4: Contract/Excel ↔ BOL\n-> P5: Contract/Excel ↔ Phyto -> P6: Report ↔ Shelf Life/BBD\n-> P7: Report ↔ Contract/Excel -> P8: PO/IPO ↔ Phyto\n-> P9: CO ↔ BOL -> P10: CO ↔ Contract/Excel"]
    E -->|DOLLARAMA| DL["P1: Contract ↔ Invoice -> P2: Contract ↔ Excel PKL\n-> P3: SO/PO ↔ Excel PKL -> P4: Invoice ↔ BOL\n-> P5: PKL ↔ BOL -> P6: Excel PKL ↔ PKL\n-> P7: COA ↔ Lot Code List -> P8: CO ↔ Invoice"]
    E -->|DAN-D FOOD| DD["P1: Contract ↔ Invoice -> P2: Contract ↔ Excel P Inv\n-> P3: PO ↔ Contract -> P4: Invoice ↔ Telex HBL\n-> P5: PKL ↔ Telex HBL -> P6: Excel P Inv ↔ PKL\n-> P7: CO ↔ Invoice"]
    E -->|LOBLAW| LB["P1: Contract ↔ Invoice -> P2: Contract ↔ Excel P Inv\n-> P3: Excel P Inv ↔ FCR -> P4: PKL ↔ FCR\n-> P5: Contract ↔ PKL"]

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
5. **Chạy lại bộ 50 case fault-injection (EX2612-107)**:
   ```powershell
   python "Test\EX2612-107 fault injection 50\_tools\verify_cases.py"
   ```

---

## 5. Quy tắc audit & cập nhật kiểm chứng

### 5.1. Cấu trúc cặp cố định (Fixed Pair)
Mỗi phase chỉ đối chiếu đúng một cặp chứng từ cố định, không tự xoay sang loại chứng từ khác khi thiếu file:

| Phase | Cặp cố định A ↔ B | Check hiện có |
|---|---|---|
| SAM P1 | Contract/Report ↔ PO/IPO | `1.1–1.4` (bộ chứng từ, SoT, parser, IPO No), `1.5` tên hàng, `1.6` ngày PO/HĐ |
| SAM P2 | Contract/Report ↔ Excel Invoice-PL / Commercial Invoice | `2.1–2.4` Contract↔Excel, `2.5` ngày HĐ, `2.6` số HĐ/PO/Invoice, `2.7–2.9` Excel/Contract↔CI (`2.4`: Qty, N.W., Price, Total – không so G.W. vì Report không có G.W.) |
| SAM P3 | Commercial Invoice ↔ BOL | `3.1` Container/Seal, `3.2` Qty, `3.3` G.W., `3.4` cảng dỡ/nơi giao |
| SAM P4 | Contract/Excel ↔ BOL | `4.1–4.2` cảng, `4.3` G.W., `4.4` PO#, `4.5` Qty, `4.6` tên tàu |
| SAM P5 | Contract/Excel ↔ Phyto | `5.1` cảng dỡ, `5.2` N.W./G.W., `5.3` PO/Contract No, `5.4` Qty |
| SAM P6 | Report ↔ Shelf Life/BBD | `6.1` MFG, `6.2` Qty, `6.3` BBD (đã bỏ `6.4` Lot) |
| SAM P7 | Report ↔ Contract/Excel | `7.1` tổng N.W. (không so G.W. vì Report không có G.W.), `7.2` số HĐ/PO/Invoice/ngày HĐ |
| SAM P8 | PO/IPO ↔ Phyto | `8.1` tên hàng (giữ FAIL trên mẫu theo nghiệp vụ) — đã bỏ hoàn toàn `8.2` |
| SAM P9 | CO ↔ BOL | `9.1` ngày đi/cảng/tàu, `9.2` G.W., `9.3` Qty |
| SAM P10 | CO ↔ Contract/Excel | `10.1` cảng, `10.2` G.W., `10.3` Invoice No, `10.4` ngày HĐ, `10.5` Qty, `10.6` Exporter/Importer↔Seller/Buyer |

### 5.2. Quy tắc so sánh & điểm lưu ý
- **Số/trọng lượng:** không dùng fuzzy; cân nặng làm tròn 2 chữ số thập phân, dung sai `0.005 kg` (lệch `0.01 kg` bị FAIL).
- **Cảng:** chuẩn hóa bỏ quốc gia/thành phố (`SHEKOU (CHINA)` ≡ `SHEKOU, CHINA` ≡ `SHEKOU`) và so khớp chính xác, không còn fuzzy 50%.
- **Fuzzy text:** có chặn lệch token số (ví dụ `MY PHUOC 3` vs `4`, `1.1` vs `1.0`) dù độ giống chữ cao.
- **P6 single-file:** nếu thiếu 1 trong 2 nguồn Report/Shelf Life thì `6.1/6.2` vẫn giữ chế độ 1 file (PASS) và `6.3` chỉ chạy khi có đủ 2 nguồn.
- **Check `8.1`:** cố ý giữ FAIL trên bộ mẫu hiện tại (tên hàng PO và Phyto khác cách mô tả); không tự động normalize để thành PASS.
- **P8:** đã bỏ hoàn toàn `8.2`; P8 chỉ còn `8.1` tên hàng.
- **Parser:** đã bỏ hardcode cảng/HS code; CO parse đủ vessel/ngày HĐ/qty; Phyto parse thêm qty, chấp nhận OCR xấu (`N.W;`, `G.W:` tách dòng, `N.Wi`, số tách `21621. 60`) và fallback `Quantity:`/`Gross weight:` ở trang 2 (chứng thư fumigation); BOL parse thêm PO# và Qty theo cột `NUMBER AND KIND OF PACKAGES` (ưu tiên dòng TOTAL, hỗ trợ FCR không có chữ CARTONS); Report parse đủ Contract No/Invoice No/Date kể cả khi Word tách run; Excel lệch dòng `TOTAL` → `PARSE_PARTIAL` để `1.3` bắt.
- **Nhiều container:** khi bảng có dòng TOTAL, lấy đúng giá trị TOTAL (Qty/N.W./G.W.) thay vì cộng các dòng; áp dụng cho DOCX Report, Excel Pack-Inv và PDF; vẫn cảnh báo nếu TOTAL lệch tổng dòng.
- **Số/ngày/IPO:** so sánh ngày chấp nhận cả DD/MM/YYYY và MM/DD/YYYY (ví dụ `05/NOV/2026` ≡ `11/05/2026`); mã `IPO 26110500046` và `IPO26110500046` được chuẩn hóa tương đương; highlight preview bổ sung variant ngày US, IPO có/không khoảng trắng, mã có/không gạch nối, tên tàu tách token và số bỏ số 0 cuối.
- **Highlight preview:** khi chọn dòng check, cả 2 pane dùng hợp nhất terms A∪B; khi click field mà bên đối chiếu thiếu dữ liệu thì fallback tô theo giá trị đang chọn; PDF scan không có text layer được OCR boxes (`/ocr-boxes`) và tô overlay theo tọa độ.
- **File scan mờ / nhiều file cùng loại:** OCR retry 350 DPI khi confidence `< 62%`; riêng Phyto scan trang 1 đọc lại trực tiếp 350 DPI `psm 4` để lấy đúng N.W./G.W.; tên file kiểu `EX2612-110PHYTO SAM.pdf` vẫn nhận đúng `phyto`; khi có nhiều file cùng `doc_type`, field vô hướng chỉ bị ghi đè bởi file có `parse_status` tốt hơn (`OK` > `PARSE_PARTIAL` > `PARSE_FALLBACK`), file scan xấu không còn ghi đè N.W./G.W. đúng từ file text.
- **Báo cáo:** `report_service` trả thêm `completeness_rate`, `overall_status` (`PASS`/`REVIEW`/`INCOMPLETE`), `unconfirmed_phases`, `logic_version`; UI hiển thị cảnh báo đỏ/amber nếu còn `THIẾU` hoặc phase chưa xác nhận.
- **Session cũ:** `profile_version` gồm `AUDIT_LOGIC_VERSION` + định nghĩa phase → tự reset khi logic/phase thay đổi.

### 5.3. Kiểm chứng gần nhất
- Backend: `python -m pytest -q` → **42 passed**.
- Frontend: `npm.cmd run build` → pass.
- Desktop exe: `npm.cmd run desktop:build` → pass; file `webapp/release/DOF-Export-Audit.exe`.
- Bộ 50 case `Test\EX2612-107 fault injection 50\`: **49/50 bắt được**; case duy nhất còn bỏ sót là `case_08_consignee_missing_period` (`Ltd.` → `Ltd`, lỗi dấu câu được fuzzy chấp nhận). Baseline EX2612-107: 49 PASS, 1 FAIL có chủ đích (`8.1`).
