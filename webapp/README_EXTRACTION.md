# Cơ chế trích xuất dữ liệu chứng từ xuất khẩu

**Ngày:** 2026-12-28  
**Phạm vi:** `webapp/backend` (parser + audit engine) và `webapp/frontend` (hiển thị dữ liệu đã trích xuất)  
**Đối tượng áp dụng:** SAM'S CLUB, DOLLARAMA L.P., LONDON DRUG (DAN-D FOODS), LOBLAWS INC.

Tài liệu này mô tả chi tiết: một file được nhận diện như thế nào, được đọc bằng công cụ gì, parser tìm dữ liệu theo cấu trúc nào, các trường nào được sinh ra, cách xử lý nhiều dòng/nhiều container và cách các nguồn được đối chiếu trong audit.

---

## 1. Luồng xử lý tổng quan

```text
Người dùng upload file
        │
        ▼
guess_doc_type(filename, partner_id)        (parsers/__init__.py)
        │  → doc_type: contract_word / excel_inv_pl / bol / packing_list / co_lot_list / ...
        ▼
parse_document(doc_type, path)              (parsers/__init__.py)
        │  dispatch theo phần mở rộng file:
        │  .xls/.xlsx  → parse_excel_document   (parsers/excel_parser.py)
        │  .pdf        → parse_pdf_document     (parsers/pdf_parser.py)
        │  .docx       → parse_docx_document    (parsers/docx_parser.py)
        │  .png/.jpg  → parse_image_document    (parsers/pdf_parser.py)
        ▼
extracted (dict chuẩn) + parse_status + raw_preview
        │
        ▼
main.py: lưu DB, gộp nhiều file cùng doc_type
        │
        ▼
audit_engine.run_phase(phase, docs_by_type, source_of_truth)
        │  → checks[] (PASS / FAIL / THIẾU)
        ▼
UI Step2/Step3 + xuất Excel/Report
```

- `guess_doc_type` ưu tiên từ khóa trong tên file (ví dụ `BBD.xlsx`, `Shelf life.xlsx`, `Report...docx`, `VNO...SGN...pdf`, `PKL...`, `FCR...`, `TELEX HBL...`) và phụ thuộc `partner_id`.
- Nếu người dùng chọn loại chứng từ thủ công trên UI thì `doc_type` do người dùng chọn sẽ được dùng thay cho gợi ý.
- `parse_status` sau khi parse:
  - `OK`: đọc được và có đủ trường bắt buộc của loại chứng từ.
  - `PARSE_PARTIAL`: đọc được một phần nhưng thiếu trường bắt buộc hoặc có cảnh báo OCR.
  - `PARSE_FALLBACK`: không có text layer/không OCR được, cần kiểm tra thủ công.
  - `PARSE_ERROR`: lỗi mở/đọc file.
- `parse_warnings` là danh sách thông báo tiếng Việt hiển thị trên UI; người dùng nên xử lý cảnh báo trước khi chốt PASS.

---

## 2. Data model chuẩn (`parsers/models.py`)

Mọi parser đều trả về dict cùng cấu trúc `empty_extracted()`:

| Nhóm | Trường | Ý nghĩa |
|---|---|---|
| Chứng từ | `contract_no`, `po_no`, `po_numbers`, `invoice_no`, `invoice_date`, `contract_date`, `po_date` | Số/ngày hợp đồng, PO, invoice |
| Các bên | `seller_name`, `buyer_name`, `shipper`, `consignee`, `applicant` | Người bán/mua, shipper/consignee |
| Hàng hóa | `commodity_name`, `quantity_cases`, `unit_price`, `total_amount` | Tên hàng, số thùng, đơn giá, tổng tiền |
| Trọng lượng | `net_weight_kg`, `gross_weight_kg` | **Tổng N.W./G.W. của toàn bộ dòng/container** |
| Vận tải | `port_of_loading`, `port_of_discharge`, `destination`, `place_of_delivery`, `vessel_name`, `means_of_transport`, `departure_date`, `etd`, `on_board_date`, `received_on`, `carrier` | Cảng, tàu, ngày đi |
| Container/Seal | `container_no`, `seal_no`, `container_seal_pairs` | Chuỗi legacy + danh sách cặp có cấu trúc |
| Nhiều dòng | `container_rows`, `lot_rows`, `lot_numbers` | Bảng nhiều container và bảng nhiều lot BBD/Shelf Life |
| Phyto/COA | `phyto_item_name`, `phyto_net_weight`, `phyto_gross_weight`, `hs_code`, `booking_no`, `coa_result` | Trường đặc thù |
| Cảnh báo | `parse_warnings`, `bol_table_rows` | Cảnh báo parse và bảng BOL fallback |

### 2.1. Quy ước trường nhiều giá trị

- `container_no`: chuỗi join `"; "` theo thứ tự xuất hiện, ví dụ `EITU8011957; EGSU8129264`.
- `seal_no`: chuỗi join `"; "`, ví dụ `EMCHDM6935; EMCHDM5425`.
- `container_seal_pairs`: danh sách `{"container_no": "...", "seal_no": "..."}`.
- `container_rows`: danh sách dòng theo container:
  ```json
  {
    "container_no": "EITU8011957",
    "seal_no": "EMCHDM6935",
    "quantity_cases": 1176.0,
    "net_weight_kg": 13288.8,
    "gross_weight_kg": 14700.0,
    "description": "Member's Mark Roasted and Salted Pistachios 1.13kg*10"
  }
  ```
- `lot_rows`: danh sách dòng BBD/Shelf Life:
  ```json
  {
    "lot": "63520601",
    "manufacture_date": "2026-12-18",
    "best_before_date": "2027-12-17",
    "quantity_cases": 1176.0,
    "description": "..."
  }
  ```
- `net_weight_kg` / `gross_weight_kg` / `quantity_cases` **luôn là tổng toàn bộ dòng/container** sau khi parser cộng dồn.
- `lot_numbers` là danh sách lot dedupe, không mất lot khi có nhiều dòng.

### 2.2. Quy ước số & dung sai

- Số kiểu Việt/Anh có dấu phẩy ngăn nghìn và dấu chấm thập phân ( ví dụ `26,577.60`) được chuẩn hóa bằng cách bỏ dấu phẩy trước khi `float()`.
- Dung sai so khớp tổng N.W./G.W. trong audit: **`0.01 kg`** (`WEIGHT_TOLERANCE_KG`). Chênh lệch `<= 0.01 kg` coi là khớp; lớn hơn là **FAIL**.
- Nếu file có dòng `TOTAL`/`Total`/`Tổng cộng`:
  - Parser luôn cộng các dòng dữ liệu và so với giá trị TOTAL.
  - Lệch quá `0.01` → ghi vào `parse_warnings`; giá trị tổng chuẩn vẫn lấy từ Σ dòng nếu có dòng dữ liệu.
- Nếu file đã có `container_rows`/`lot_rows`, các helper đồng bộ lại scalar totals để tránh lệch giữa bảng chi tiết và tổng.

---

## 3. Helper dùng chung (`parsers/common_fields.py`)

| Hàm | Chức năng |
|---|---|
| `is_container_number(token)` | Chỉ chấp nhận container đúng ISO: `[A-Z]{4}\d{7}` |
| `normalize_seal(token)` | Trim, bỏ dấu `/` đầu dòng, viết hoa |
| `is_valid_seal(token)` | Độ dài 5–20 ký tự `[A-Z0-9-]`, phải có cả chữ và số, không phải stopword (`SEAL`, `DESCRIPTION`, `N/M`, ...), **không được trùng định dạng container** |
| `add_container_seal_pair(data, container, seal)` | Dedupe cặp container/seal, cập nhật legacy `container_no`/`seal_no` |
| `add_container_row(data, ...)` | Thêm dòng container + đồng bộ cặp container/seal |
| `sum_container_row_field(data, field)` | Cộng Σ `quantity_cases` / `net_weight_kg` / `gross_weight_kg` từ `container_rows` |
| `add_lot_row(data, ...)` | Thêm dòng lot BBD/Shelf Life, cập nhật `lot_numbers` và ngày đầu tiên |
| `sum_lot_rows(rows)` | Cộng tổng số thùng từ nhiều lot |
| `warn_if_total_mismatch(...)` | Sinh cảnh báo TOTAL lệch Σ dòng (dung sai 0.01) |

Quy tắc chống nhầm: token container `EITU8011957` **không bao giờ** được dùng làm seal vì `is_valid_seal` loại tất cả token dạng container.

---

## 4. Trích xuất từng loại file

### 4.1. Excel `.xls` / `.xlsx` — `parsers/excel_parser.py`

**Công cụ đọc**
- `.xls`: `xlrd`. `.xlsx`: `openpyxl(..., data_only=True)`.
- Toàn bộ sheet được đọc thành `list[row]`; preview 40 dòng đầu lưu vào `raw_preview`.

**A. SAM Contract / Invoice-PL (`Pack-Inv 1`, `CHECK LIST`)**
- Chọn sheet ưu tiên `Pack-Inv 1`; nếu không có thì sheet đầu tiên. Không xét `Pack-Inv 1 (CO)` vì có thể là dữ liệu cũ.
- Metadata đọc theo dòng/nhãn:
  - `No.: ...` → `invoice_no`
  - `SELLER:` / `BUYER:` → `seller_name` / `buyer_name`
  - `Contract No.: ...` → `contract_no`, `po_no`
  - `Vessel:` → `vessel_name`
  - `From:` / `To:` → `port_of_loading` / `port_of_discharge`, `destination`
  - Dòng ngày đầu → `invoice_date`; sheet `TKX` dòng “Ngày phát hành” → `invoice_date` (format `DD/MM/YYYY`)
- Bảng hàng hóa:
  - Header chấp nhận: `Number of cartons`, `Number of bags`, `Number of ctns/cases`, `Quantity`, `Qty`; cần kèm `Unit Price` và `Total Amount`.
  - Subheader dò `Net.W`, `Gross.W`, `USD/carton`, `USD/case`.
  - Duyệt **tất cả** dòng sau header đến dòng `Total`/`Tổng cộng`:
    - Cộng dồn `quantity_cases`, `total_amount`, `net_weight_kg`, `gross_weight_kg`.
    - Lưu `unit_price` đầu tiên hợp lệ.
    - Quét mọi cell text chứa từ khóa hàng (`MEMBER`, `MIX`, `NUT`, `PISTACHIO`, `CASHEW`, ...) để lấy `commodity_name` — kể cả cell mô tả nằm khác cột với header do merged cell/xuống dòng.
  - Nếu có dòng TOTAL: đối chiếu TOTAL với tổng Σ dòng; lệch → `parse_warnings`.
  - Thiếu trường bắt buộc của `excel_inv_pl` (`contract_no`, `invoice_no`, `quantity_cases`, `unit_price`, `total_amount`, `commodity_name`) → `PARSE_PARTIAL`.

**B. BBD / Shelf Life / Lot Code List**
- Nhận diện sheet `Sheet4`, `Shelf Life List`, `LOT CODE LIST` hoặc `doc_type == co_lot_list`.
- Tìm header có đồng thời `Manufacture Date|Product Date` và `Best Before Date`.
- Cột dữ liệu: `Lot/Batch`, `Vendor Pack Sold|Quantity`, `Description of Goods|Description`.
- Duyệt từng dòng sau header:
  - Ngày ghép từ 3 cột `YYYY / MM / DD` hoặc parse từ chuỗi ngày (`DD/MMM/YYYY`, `YYYY-MM-DD`).
  - Mỗi dòng có dữ liệu → `add_lot_row(...)`.
  - Số thùng từng dòng được cộng dồn thành `quantity_cases` tổng (ví dụ 2 lot × 1,176 = 2,352).
  - `lot_numbers` dedupe đủ các lot.
  - Nếu sheet `Shelf...`: quét `EX...` → `invoice_no`, quét container `[A-Z]{4}\d{7}` → thêm cặp container (seal rỗng nếu chỉ có container), đọc `Vessel`/`ETD`.
- Thiếu ngày/lot/qty → `PARSE_PARTIAL`.

**C. Generic trade workbooks (Dollarama / London Drug / Loblaw)**
- Duyệt sheet theo thứ tự ưu tiên: `Invoice TP`, `Invoice  `, `Inv`, `Pack-Inv`, `plist`, `Plist`, `CONTRACT`, `Contract`, `BK-HD`.
- Metadata:
  - PO numbers bằng regex nhãn `PO#`, `P.O.#`, `P.O. #`, ... và token số ≥5 chữ số.
  - Invoice `EX...`, số `SODO/ SO...`, applicant/shipper/buyer/consignee.
  - `MEANS OF TRANSPORT`, `VESSEL`, `ETD`, `FROM`, `TO`.
  - `CONTAINER/SEAL`/`CNTR` + toàn bộ text trong dòng: gom **tất cả** cặp container/seal (regex container + `/` + seal).
- Bảng hàng hóa:
  - Header có `Quantity|Qty (cs)|Number of cases` và (`Description` hoặc `Amount|N.W.|Net weight`).
  - Tìm cột `Quantity`, `Description`, `Unit Price`, `Total Amount`, `Net Weight`, `Gross Weight`, `PO#` (kể cả subheader 1–3 dòng).
  - Duyệt tất cả dòng:
    - Gặp dòng `TOTAL`: đọc giá trị tổng vào biến declared và dừng.
    - Dòng hàng: cộng dồn Qty, Amount, N.W., G.W.; lưu `unit_price` đầu tiên; gom tên hàng.
  - Ghi `quantity_cases`, `total_amount`, `net_weight_kg`, `gross_weight_kg`; `po_numbers` dedupe.

---

### 4.2. PDF — `parsers/pdf_parser.py`

**Bước 1 — Đọc text/OCR**
- Mở bằng PyMuPDF (`pymupdf`).
- Mỗi trang lấy `page.get_text("text")`.
- Nếu số ký tự sau khi bỏ khoảng trắng `< 20`:
  - Render ảnh 300 DPI (`pymupdf.Matrix(300/72, 300/72)`).
  - Gọi OCR local Tesseract (`ocr_image`), thử lại 350 DPI nếu độ tin cậy thấp.
  - Ghi cảnh báo `OCR trang N: ... DPI, độ tin cậy ...%`; cảnh báo đặc biệt nếu confidence thấp.
- Nếu không có text và OCR lỗi/không cài → `PARSE_FALLBACK`.

**Bước 2 — Tiền xử lý tọa độ cho BOL và Packing List**

Với `doc_type == "bol"`, parser chạy trước 3 bộ trích xuất theo tọa độ word (`x0, y0, x1, y1, text`):

1. `_extract_grid_label_fields(words, data)`
   - Gom word thành dòng theo `y` (dung sai 3 px).
   - Tìm các nhãn: `PORT OF LOADING`, `PORT OF DISCHARGE`, `PLACE OF DELIVERY`.
   - Giá trị nằm ở dòng ngay dưới (cách ≤ 30 px), trong dải x từ nhãn đến nhãn kế tiếp (hoặc +250 px).
   - Gán `port_of_loading`, `port_of_discharge`, `place_of_delivery`, `destination`.
   - Ví dụ mẫu mới: `PORT OF DISCHARGE` → `SHANGHAI`.

2. `_extract_word_container_seal_pairs(words, data)`
   - Tìm token container `[A-Z]{4}\d{7}` (kể cả dạng `CONTAINER/SEAL` dính liền).
   - Tìm seal:
     - Cùng dòng bên phải container (cách ≤ 120 px), hoặc
     - Dòng kế tiếp trong 30 px, cùng cột (lệch x ≤ 30 px).
   - Chuẩn hóa seal: bỏ dấu `/` đầu dòng (`/EMCHDM6935` → `EMCHDM6935`), loại token container/stopword.
   - Gọi `add_container_seal_pair` → gom đủ nhiều cặp, đồng bộ `container_no` / `seal_no`.

3. `_extract_weight_totals_from_pdf_words(pages_words, data)`
   - Tìm dòng header có `NET`/`N.W.` hoặc `GROSS`/`G.W.` (chuẩn hóa token bằng cách bỏ ký tự không phải chữ/số).
   - Xác định các cột trong dải header ±15 px: `QUANTITY`, `PIECE`, `PO`, `DESCRIPTION`, `PACK`, `NET/NW`, `GROSS/GW`, `MEASUREMENT/CBM`, `EXPIRY`.
   - Mỗi cột có tâm x = trung điểm vùng header của cột đó.
   - Quét các token số dưới header:
     - Chỉ nhận số thuần (có thể có hậu tố `KGS`, `KG`, `CBM`, `M3`).
     - Gán vào cột có tâm gần nhất nếu khoảng cách ≤ 85 px; chỉ lấy cột `quantity`, `net`, `gross`; bỏ `measurement`/CBM, `PO`, `piece`, ...
     - Dừng quét khi gặp khoảng trống dòng > 120 px để tránh bắt ngày ký/footer.
   - Phân biệt dòng dữ liệu vs dòng tổng:
     - Dòng có chữ `TOTAL`/`TỔNG` → coi là declared totals, không cộng vào Σ dòng.
     - Dòng chỉ có số (không có chữ) sau khi đã có dòng dữ liệu → coi là dòng tổng (ví dụ bảng Loblaw chỉ lặp lại số tổng).
     - Còn lại là dòng dữ liệu → cộng dồn.
   - Nếu có cả Σ dòng và dòng TOTAL: đối chiếu, lệch > 0.01 → `parse_warnings`.
   - Kết quả:
     - BOL/FCR nhiều container nhưng chỉ **một ô G.W.** dùng chung → đó là tổng G.W. (không nhân đôi).
     - BOL/FCR có G.W. từng dòng container → cộng tất cả dòng.
     - Cột MEASUREMENT (`89.750`, `67.030CBM`, ...) không bị nhặt nhầm thành G.W.
     - Ghi `quantity_cases`, `net_weight_kg`, `gross_weight_kg`.
   - Với `doc_type == "packing_list"`, bước đọc từ PDF cũng chạy `_extract_weight_totals_from_pdf_words` để lấy tổng Qty / N.W. / G.W. cho mọi layout (Dollarama, London Drug, Loblaw).

4. Phần text fallback của BOL (`_parse_bol`)
   - Các trường còn thiếu mới được điền bằng regex text: vessel, sailing date, ports, quantity, gross weight.
   - Nếu PDF có words extraction thành công thì regex không ghi đè tổng đã tính.
   - Container/seal từ text: pattern `container / ... newline seal`, pattern `container\n/seal`, gom theo thứ tự container xuất hiện; không dùng container làm seal.
   - FCR: nhận diện `FCR No.`/`FORWARDER'S CARGO RECEIPT`; đọc shipper/consignee, PO, pairs, vessel/voyage, received/onboard date, total pkgs, total gross weight, ports.
   - Telex HBL: nhận diện `ATTACHED SHEET`/`HBL NO`/`SCAC CODE`; đọc pairs, PO, cartons, gross weight, vessel, onboard date.
   - COA: invoice, container(s), applicant/buyer, kết quả `Pass`, lot.

**Bước 3 — Parser text theo loại chứng từ**
- `_parse_po`: số PO/IPO, vendor/consignee, qty, total, commodity, port.
- `_parse_co`: invoice, exporter/importer, ports, vessel, gross weight, lots.
- `_parse_phyto`: contract/PO, port of discharge, tên hàng mục 8, N.W./G.W. dạng `KGS` (ghi thêm `phyto_net_weight`, `phyto_gross_weight`).
- `_parse_commercial_invoice`: invoice no/date, seller/buyer, PO numbers, vessel, from/to, commodity, total amount, container/seal pairs, N.W./G.W., quantity, MFG/BBD, lots.
- `_parse_packing_list` + `_parse_packing_table`:
  - Gọi parser commercial invoice để lấy metadata/container.
  - Bảng packing list dạng text hỗ trợ layout London (qty, PO#, description, pack size, N.W., G.W.) và Loblaw (qty, description, pack size, N.W., G.W.), cộng dòng.
  - Nếu bước tọa độ đã điền tổng thì text parser không ghi đè.
- `_parse_coa`: invoice, container list, buyer, kết quả Pass, lot.

---

### 4.3. Word `.docx` — `parsers/docx_parser.py`

**Đọc nội dung**
- Đọc text phẳng từ XML `w:t` (`document.element.xpath(".//w:t/text()")`) để không bị mất chữ trong textbox/shape.
- Đọc bảng:
  - `_docx_table_rows(document)` duyệt đệ quy **mọi** `w:tbl` trong tài liệu (kể cả bảng lồng trong ô của bảng ngoài).
  - Mỗi dòng `w:tr`, mỗi ô `w:tc`; text của ô lấy từ các paragraph trực tiếp của ô (`./w:p//w:t`) để không bị trộn nội dung bảng con vào ô cha.
- OCR ảnh nhúng: nếu thiếu `manufacture_date`/`best_before_date` và file có ảnh, trích ảnh từ `document.part.rels` đưa qua Tesseract; ghi cảnh báo.

**Các nhóm dữ liệu**
1. `_parse_contract_fields(full_text, data)`
   - `CONTRACT No.`, PO/IPO, `Date`, `SHIPPER`, `Coonsignee`, `Loading Port & Destination`, `Gross Weight`, container/seal, `Seal No.`.
   - Bảng hàng dạng text: nhận dòng chứa `MIX NUT`/`MEMBER`, tìm 4 số tiếp theo (N.W., Qty, unit price, total).
2. `_parse_commercial_invoice_section`
   - Invoice no/date, container/seal pairs, buyer/consignee.
3. `_parse_packing_and_container_fields`
   - Gom tất cả cặp `container/seal` từ text, `Container No./Seal No.`.
4. `_parse_packing_list_tables(document, data)` — **xử lý bảng Packing List lồng**
   - Tìm bảng có header chứa đồng thời `N.W./NET WEIGHT`, `G.W./GROSS WEIGHT`, `QUANTITY/QTY/CASE`.
   - Xác định cột: container/seal, description, quantity, net, gross.
   - Với từng dòng dữ liệu:
     - Tách container `[A-Z]{4}\d{7}` và seal sau dấu `/` (hoặc từ cột seal riêng).
     - Parse số Qty / N.W. / G.W. (bỏ dấu phẩy nghìn).
     - Gọi `add_container_row(...)` → `container_rows` + `container_seal_pairs`.
   - Gặp dòng `TOTAL`:
     - Đọc declared totals (Qty, N.W., G.W.), không cộng dòng tổng vào Σ.
   - Sau bảng:
     - Cộng Σ `container_rows` cho Qty / N.W. / G.W.
     - So sánh với dòng TOTAL; lệch > 0.01 → `parse_warnings`.
     - Ghi scalar totals vào `quantity_cases`, `net_weight_kg`, `gross_weight_kg`.
   - Ví dụ `Report50001.docx` mẫu mới:
     - 2 dòng container: `1,176 / 13,288.80 / 14,700.00` mỗi dòng.
     - Dòng TOTAL: `2,352 / 26,577.60 / 29,400.00`.
     - Kết quả: `quantity_cases=2352`, `net_weight_kg=26577.6`, `gross_weight_kg=29400`, `container_rows` có 2 phần tử.
5. `_parse_labeled_dates`, `_parse_date_columns`
   - `Manufacture Date`, `Best Before/Expiry/BBD Date`, bảng cột ngày `YYYY MM DD`.

---

### 4.4. Ảnh `.png/.jpg/.jpeg/.tif/.tiff` — `parse_image_document`

- OCR local bằng Tesseract; nếu không có Tesseract → cảnh báo `Tesseract OCR chưa được cài`, status `PARSE_FALLBACK`.
- Nếu confidence < 40% hoặc text < 20 ký tự → cảnh báo cần đối chiếu bản gốc.
- Sau OCR dùng cùng `_parse_document_text` theo `doc_type`.

---

## 5. Gộp dữ liệu nhiều file cùng loại (`main.py`)

Trong `run_single_phase`, nhiều document cùng `doc_type` (ví dụ `BBD.xlsx` và `Shelf life.xlsx` đều là `co_lot_list`) được gộp:

- Gộp danh sách (dedupe): `lot_numbers`, `po_numbers`, `container_seal_pairs`, `container_rows`, `lot_rows`.
- Gộp `container_no`/`seal_no` theo `"; "` không trùng.
- Gộp `po_no` theo `"; "`.
- Các trường scalar khác lấy giá trị khác rỗng cuối cùng.
- Danh sách `documents` vẫn giữ từng file để `_resolve_role` có thể ưu tiên đúng nguồn (ví dụ ưu tiên file `Shelf life` trước `BBD`).

---

## 6. Audit engine — đối chiếu (`audit_engine.py`)

### 6.1. Cơ chế chọn nguồn theo vai trò

- `ROLE_CANDIDATES` định nghĩa thứ tự ưu tiên file cho từng vai trò: `contract`, `invoice`, `packing`, `excel_packing`, `report`, `shelf_life`, `lot`, `po`, `bol`, `co`, `phyto`, `coa`.
- `_resolve_role(docs_by_type, role)`:
  - Lấy các file theo thứ tự ưu tiên.
  - File đầu tiên là primary; các file sau chỉ bù các trường còn thiếu.
  - Trả về `(merged_data, display_filenames, used_filenames)`.
- `_resolve_pair(role_a, role_b)` loại các file đã dùng ở vế A khỏi vế B để tránh so file với chính nó.
- Với `co_lot_list`, file có tên `Shelf life` được ưu tiên trước `BBD`.

### 6.2. Các kiểu check

| Helper | Mục đích |
|---|---|
| `_check_exact` | So chuỗi chính xác (dùng cho ngày/số/ô đơn) |
| `_check_fuzzy` | So chuỗi theo `rapidfuzz` với ngưỡng từng phase |
| `_check_group` | Ghép nhiều trường trong 1 check; mode `exact`, `fuzzy`, `number`, `date`, `set`, `token_set` |
| `_check_container_seal` | So container/seal theo **tập hợp**, không phụ thuộc thứ tự; nếu cả 2 phía có đủ cặp thì kiểm tra thêm đúng cặp container ↔ seal; liệt kê thiếu/thừa |
| `_check_weight_totals` | So tổng N.W./G.W. giữa nhiều nguồn; dung sai **0.01 kg**; FAIL nếu lệch, THIẾU nếu thiếu nguồn/giá trị |

### 6.3. Check tổng N.W./G.W. theo khách hàng

- **SAM**:
  - P2 `2.4`: Contract ↔ Excel Invoice-PL gồm `Qty`, `N.W.`, `G.W.`, `Price`, `Total`.
  - P4 `4.3`: **Report ↔ Contract/Excel ↔ BOL** cho tổng `N.W.` và `G.W.`:
    - N.W.: Report ↔ Contract/Excel (BOL thường không có N.W. nên không bắt buộc).
    - G.W.: Report ↔ Contract/Excel ↔ BOL.
    - Chênh lệch > 0.01 kg → FAIL, ví dụ mẫu mới: `Report G.W.=29400` vs `Contract/Excel=28812`, `BOL=28812`.
- **DOLLARAMA**: P4 `4.3`: Contract ↔ Excel/PKL ↔ Packing List ↔ BOL (G.W.); N.W. bỏ BOL nếu không có.
- **LONDON DRUG**: P4 `4.3`: Contract/P Inv ↔ Packing List ↔ Telex HBL (G.W.).
- **LOBLAW**: P4 `4.3`: Contract/P Inv ↔ Packing List ↔ FCR (G.W.).

Quy ước trạng thái:
- `PASS`: tất cả nguồn có mặt đều có giá trị và mọi cặp lệch ≤ 0.01 kg.
- `FAIL`: có ít nhất một cặp lệch > 0.01 kg.
- `THIẾU`: thiếu giá trị/nguồn đối chiếu (ưu tiên hiển thị THIẾU khi vừa thiếu vừa có lệch theo quy ước chung của `_check_group`).

---

## 7. Bảng loại chứng từ theo khách hàng (`partner_profiles.py`)

| Khách hàng | File/chứng từ | `doc_type` | Phase sử dụng chính |
|---|---|---|---|
| SAM | Contract `.xls` (`Pack-Inv 1`, `CHECK LIST`, `BK-HD`, `TKX`) | `excel_inv_pl` | P2, P3, P4 |
| SAM | IPO/PO PDF | `po_customer` | P3, P5 |
| SAM | Commercial Invoice PDF | `commercial_invoice` | P1, P2 |
| SAM | Phyto PDF | `phyto` | P3, P5 |
| SAM | CO PDF | `co` | P6, P7 |
| SAM | BOL/FCR PDF (`VNO...SGN...pdf`) | `bol` | P1, P3 |
| SAM | Report `.docx` (Contract + Invoice + Packing List + BBD) | `doc_report` / `contract_word` | P4 |
| SAM | BBD / Shelf Life `.xlsx` | `co_lot_list` | P4 |
| DOLLARAMA | Contract / PKL Excel / PKL PDF / BOL | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P4 |
| DOLLARAMA | COA PDF, Lot Code List | `coa`, `co_lot_list` | P5 |
| LONDON DRUG | Contract, P Inv Excel, PKL PDF, Telex HBL | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P4 |
| LOBLAW | Contract, P Inv Excel, PKL PDF, FCR | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P4 |

---

## 8. Ví dụ thực tế với bộ mẫu SAM `EX2612-119`

- `Contract EX2612-119 SAM IPO26110500057.xls` → `Pack-Inv 1`:
  - 2,352 thùng; N.W. 26,577.60; G.W. 28,812.00; đơn giá 186; tổng 437,472.
- `Report50001.docx` → bảng Packing List lồng:
  - 2 dòng container: mỗi dòng 1,176 thùng / N.W. 13,288.80 / G.W. 14,700.00.
  - TOTAL: 2,352 / 26,577.60 / 29,400.00.
- `VNDANONFO0_CNSAMSCLUB_SGN5658821_C.pdf` (BOL/FCR):
  - 2 cặp container/seal: `EITU8011957/EMCHDM6935`, `EGSU8129264/EMCHDM5425`.
  - Cột GROSS WEIGHT: 28,812.000 KGS (một giá trị tổng cho cả lô).
  - Cột MEASUREMENT: 89.750 CBM — bị bỏ qua khi tính G.W.
- Kết quả audit:
  - N.W.: Report 26,577.6 = Contract 26,577.6 → khớp.
  - G.W.: Report 29,400 ≠ Contract 28,812 ≠ BOL 28,812 → **FAIL** (lệch 588 kg), hiển thị chi tiết từng nguồn.

---

## 9. Giới hạn & xử lý khi có cảnh báo

- **PDF scan/ảnh**: không có text layer → OCR có thể sai ký tự số (`0/O`, `1/l`, dấu phẩy). Luôn mở preview gốc kiểm tra khi có cảnh báo confidence thấp.
- **Bảng PDF lệch cột**: bước đọc tọa độ dựa trên tâm cột header; nếu file có layout khác nhiều, parser fallback sang regex text. Có thể bổ sung pattern mới trong `_extract_weight_totals_from_pdf_words` / `_parse_packing_table` và thêm test.
- **DOCX nhiều bảng lồng**: parser đọc mọi `w:tbl`; nếu có nhiều bảng cùng header N.W./G.W. (ví dụ bảng nháp + bảng chính), hiện parser cộng tất cả dòng khớp header — cần kiểm tra `container_rows`/`parse_warnings` nếu file có bảng trùng.
- **BOL/FCR không có cột N.W.**: hệ thống chỉ so G.W.; không báo thiếu N.W.
- **BOL/FCR có một ô G.W. tổng**: coi là tổng lô; nếu cần kiểm tra theo từng container, kiểm tra thêm `container_rows` từ chứng từ có bảng chi tiết (Report/Packing List).
- **Cảnh báo TOTAL lệch Σ dòng**: kiểm tra dòng TOTAL hoặc dòng chi tiết có bị thiếu/dư; parser vẫn lấy Σ dòng làm chuẩn nếu có dòng chi tiết.
- **Sheet Excel cũ**: với SAM ưu tiên `Pack-Inv 1`; không đọc nhầm `Pack-Inv 1 (CO)`.
- **File trùng loại**: `container_rows`/`lot_rows`/pairs được gộp dedupe; kiểm tra UI “Xem dữ liệu đã trích xuất” để đối chiếu.

## 10. Tài liệu liên quan

- `webapp/DOI_CHUNG_HIGHLIGHT.md`: cơ chế tô sáng đối chiếu giữa hai khung preview.
- `README.md` (root): kiến trúc tổng thể, cài đặt, chạy dev/test/build EXE.
- `webapp/backend/test_audit.py`: test tích hợp cho parser, audit và 4 đối tác.
