# Cơ chế trích xuất & đối chiếu dữ liệu chứng từ xuất khẩu (Chi tiết từng hàm `def`)

**Ngày:** 2026-12-28  
**Phạm vi:** `webapp/backend` (`parsers/*.py`, `audit_engine.py`, `partner_profiles.py`, `main.py`) và `webapp/frontend` (hiển thị dữ liệu đã trích xuất)  
**Đối tượng áp dụng:** SAM'S CLUB (`sam`), DOLLARAMA L.P. (`dollarama`), LONDON DRUG (`dan_d_food`), LOBLAWS INC. (`loblaw`).

Tài liệu này mô tả chi tiết luồng xử lý tổng quan, cấu trúc dữ liệu chuẩn và **giải thích chi tiết từng hàm `def`** (chữ ký hàm, tham số đầu vào/đầu ra, regex, logic tọa độ, ngưỡng dung sai và quy tắc fallback) trong mã nguồn thực tế.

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
        │  .xls/.xlsx          → parse_excel_document   (parsers/excel_parser.py)
        │  .pdf                → parse_pdf_document     (parsers/pdf_parser.py)
        │  .docx               → parse_docx_document    (parsers/docx_parser.py)
        │  .png/.jpg/.tif/...  → parse_image_document   (parsers/pdf_parser.py)
        ▼
(extracted: dict, parse_status: str, raw_preview: str)
        │
        ▼
_save_parsed_doc(...) & run_single_phase(...)          (main.py)
        │  lưu SQLite, gộp nhiều file cùng doc_type
        ▼
audit_engine.run_phase(phase_num, docs_by_type, sot)   (audit_engine.py)
        │  → checks[] (PASS / FAIL / THIẾU) + summary
        ▼
UI Step2/Step3 + xuất Excel/Report
```

- `parse_status` sau khi parse:
  - `OK`: đọc được và có đủ trường bắt buộc của loại chứng từ.
  - `PARSE_PARTIAL`: đọc được một phần nhưng thiếu trường bắt buộc hoặc có cảnh báo OCR.
  - `PARSE_FALLBACK`: không có text layer / không có OCR khả dụng, cần kiểm tra thủ công.
  - `PARSE_ERROR`: lỗi mở/đọc file (hỏng định dạng, thiếu file, v.v.).
- `parse_warnings`: danh sách cảnh báo tiếng Việt hiển thị trên UI; người dùng nên xử lý cảnh báo trước khi chốt `PASS`.

---

## 2. Data model & Điều phối (`parsers/models.py`, `parsers/__init__.py`)

### 2.1. `parsers/models.py`

#### `def empty_extracted() -> dict[str, Any]` (`parsers/models.py:L30`)
- **Mục đích:** Khởi tạo dictionary chuẩn cho kết quả trích xuất của mọi parser (Excel, PDF, DOCX, Ảnh) để đảm bảo các module downstream (`main.py`, `audit_engine.py`) luôn đọc được cùng bộ key.
- **Đầu vào:** Không có.
- **Đầu ra:** `dict[str, Any]` gồm 40+ trường:
  - Chứng từ: `contract_no`, `po_no`, `po_numbers` (`list[str]`), `invoice_no`, `invoice_date`, `contract_date`, `po_date`.
  - Các bên: `seller_name`, `seller_phone`, `seller_fax`, `buyer_name`, `applicant`, `shipper`, `consignee`.
  - Hàng hóa & tiền: `commodity_name`, `quantity_cases`, `unit_price`, `total_amount`.
  - Trọng lượng: `net_weight_kg`, `gross_weight_kg` (luôn là tổng toàn bộ dòng/container).
  - Vận tải & cảng: `port_of_loading`, `port_of_discharge`, `destination`, `place_of_delivery`, `vessel_name`, `means_of_transport`, `departure_date`, `etd`, `on_board_date`, `received_on`, `carrier`.
  - Container/Seal & Nhiều dòng: `container_no`, `seal_no`, `container_seal_pairs`, `container_rows`, `pallet_count`, `shuttle_no`, `lot_numbers`, `lot_rows`, `manufacture_date`, `best_before_date`, `bol_table_rows`.
  - Đặc thù & Cảnh báo: `phyto_item_name`, `phyto_net_weight`, `phyto_gross_weight`, `hs_code`, `booking_no`, `coa_result`, `parse_warnings`.

### 2.2. `parsers/__init__.py`

#### `def guess_doc_type(filename: str, partner_id: str = "sam") -> str | None` (`parsers/__init__.py:L15`)
- **Mục đích:** Gợi ý loại chứng từ (`doc_type`) dựa trên tên file và đối tác (`partner_id`); trả về `None` nếu không nhận diện được để UI yêu cầu người dùng chọn tay.
- **Đầu vào:** `filename` (tên/đường dẫn file), `partner_id` (`"sam"`, `"dollarama"`, `"dan_d_food"`, `"loblaw"`).
- **Đầu ra:** Chuỗi `doc_type` thuộc `DOC_TYPES` hoặc `None`.
- **Chi tiết xử lý:**
  1. Chuẩn hóa tên file về chữ thường (`casefold()`), tách phần mở rộng `suffix`, thay `_`/`-`/khoảng trắng thành 1 dấu cách (`normalized`).
  2. Nếu `partner_id != "sam"` (nhóm Dollarama / London Drug / Loblaw):
     - `coa` → `"coa"`; `lot code`/`lot list`/`shelf life`/`bbd*` hoặc `^ex\d+.*\bso\b` (`.xls`/`.xlsx`) → `"co_lot_list"`.
     - `certificate of origin`/`c/o`/`rcep` hoặc `^co\b` → `"co"`.
     - `bill of lading`/`b/l`/`bol`/`hbl`/`telex`/`fcr`/`oney` hoặc bắt đầu bằng `oney`/`fcr`/`telex` → `"bol"`.
     - `pkl`/`packing list`/`pack list` → `"packing_list"` nếu `.pdf`, ngược lại `"excel_inv_pl"`; `p inv` (`.xls`/`.xlsx`) → `"excel_inv_pl"`.
     - `contract`/`agreement` → `"contract_word"`; `po`/`purchase order`/`^po\d+`/`^so\b`/`^4510\d{6}` → `"po_customer"`; `invoice`/`inv` → `"commercial_invoice"`.
  3. Nhánh mặc định / `sam`:
     - `phyto*` → `"phyto"`; `rcep`/`c/o`/`^co\d+` → `"co"`; `bol`/`sgn\d*`/`hbl`/`telex`/`fcr`/`oney` → `"bol"`.
     - `nsx`/`manufacture date report` → `"doc_report"`; `report*` với `.docx`/`.doc`/`.pdf` → `"contract_word"`, định dạng khác → `"doc_report"`.
     - `shelf life`/`bbd*`/`lot*` → `"co_lot_list"`; `contract`/`agreement` (`.xls`/`.xlsx` → `"excel_inv_pl"`, khác → `"contract_word"`).
     - `ipo*`/`po*`/`^so\b` → `"po_customer"`; `pack inv`/`pkl`/v.v. → `"packing_list"` (nếu `.pdf` có `pkl`) hoặc `"excel_inv_pl"`; `invoice`/`^docs?\b` → `"commercial_invoice"`.

#### `def parse_document(doc_type: str, file_path: Path) -> tuple[dict[str, Any], str, str]` (`parsers/__init__.py:L100`)
- **Mục đích:** Điều phối file đầu vào tới parser tương ứng theo phần mở rộng.
- **Đầu vào:** `doc_type`, `file_path`.
- **Đầu ra:** Bộ 3 `(extracted, parse_status, raw_preview)`.
- **Chi tiết xử lý:**
  - `.xls`, `.xlsx` → `parse_excel_document(doc_type, file_path)`
  - `.docx` → `parse_docx_document(doc_type, file_path)`
  - `.pdf` → `parse_pdf_document(doc_type, file_path)`
  - `.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff` → `parse_image_document(doc_type, file_path)`
  - Phần mở rộng khác → ghi cảnh báo định dạng chưa hỗ trợ và trả `(empty_extracted(), "PARSE_FALLBACK", "")`.

---

## 3. Helper dùng chung (`parsers/common_fields.py`)

### 3.1. Chuẩn hóa & kiểm tra Container / Seal

#### `def is_container_number(token: Any) -> bool` (`common_fields.py:L54`)
- Kiểm tra `token` (sau `strip().upper()`) có khớp chuẩn ISO `^[A-Z]{4}\d{7}$` (`CONTAINER_RE`) hay không.

#### `def normalize_seal(token: Any) -> str` (`common_fields.py:L58`)
- Cắt khoảng trắng, bỏ dấu `/` ở đầu (`lstrip("/")`), viết hoa toàn bộ (ví dụ `"/EMCHDM6935"` → `"EMCHDM6935"`).

#### `def is_valid_seal(token: Any) -> bool` (`common_fields.py:L62`)
- Chuẩn hóa bằng `normalize_seal(token)`, rồi kiểm tra:
  1. Khớp `^[A-Z0-9][A-Z0-9-]{4,19}$` (5–20 ký tự).
  2. Không nằm trong `SEAL_STOPWORDS` (`MARKS`, `NUMBERS`, `DESCRIPTION`, `SEAL`, `CNTR`, `N/M`, `TBD`, v.v.) và không phải toàn chữ số (`\d+`).
  3. **Không trùng định dạng container** (`CONTAINER_RE`) để tránh lấy nhầm mã container làm seal.
  4. Phải chứa ít nhất 1 chữ cái và 1 chữ số.

#### `def sync_container_seal_legacy(data: dict[str, Any]) -> None` (`common_fields.py:L73`)
- Đồng bộ ngược từ `data["container_seal_pairs"]` ra hai chuỗi phẳng `data["container_no"]` và `data["seal_no"]` (join `"; "`, khử trùng lặp giữ thứ tự bằng `dict.fromkeys`).

#### `def add_container_seal_pair(data: dict[str, Any], container: Any, seal: Any = "") -> None` (`common_fields.py:L93`)
- Kiểm tra `is_container_number(container)`; nếu không hợp lệ thì bỏ qua.
- Nếu `seal` không đạt `is_valid_seal`, đặt `seal_value = ""`.
- Cập nhật `data["container_seal_pairs"]`: nếu container chưa có → thêm mới; nếu đã có nhưng seal rỗng → điền bù seal; nếu khác seal cũ → thêm cặp mới nếu chưa tồn tại. Sau cùng gọi `sync_container_seal_legacy(data)`.

### 3.2. Quản lý bảng Container nhiều dòng & Lot BBD/Shelf Life

#### `def _numeric_or_none(value: Any) -> float | None` (`common_fields.py:L173`)
- Chuyển số hoặc chuỗi có dấu phẩy nghìn (`"26,577.60"`) sang `float`; bỏ qua `bool`/`None`/chuỗi rỗng; trả `None` nếu không có số.

#### `def add_container_row(data, *, container_no="", seal_no="", quantity_cases=None, net_weight_kg=None, gross_weight_kg=None, description="") -> None` (`common_fields.py:L183`)
- Validate `container_no`, `seal_no`, ép kiểu số 3 cột `quantity_cases`, `net_weight_kg`, `gross_weight_kg` (làm tròn 2 chữ số thập phân).
- Nếu cả 5 trường đều rỗng thì bỏ qua; ngược lại thêm dict dòng vào `data["container_rows"]` (tránh trùng dòng) và nếu có `container_no` hợp lệ thì gọi `add_container_seal_pair`.

#### `def sum_container_row_field(data: dict[str, Any], field: str) -> float | None` (`common_fields.py:L225`)
- Cộng tất cả giá trị dương của `field` trong `data["container_rows"]`, làm tròn 2 chữ số thập phân; trả `None` nếu không có giá trị hợp lệ.

#### `def sync_totals_from_container_rows(data: dict[str, Any]) -> None` (`common_fields.py:L237`)
- Ghi đè `quantity_cases`, `net_weight_kg`, `gross_weight_kg` bằng tổng tính từ `sum_container_row_field` nếu khác `None`.

#### `def add_lot_row(data, *, lot="", manufacture_date="", best_before_date="", quantity_cases=None, description="") -> None` (`common_fields.py:L122`)
- Tạo bản ghi lot vào `data["lot_rows"]` (chống trùng), đồng thời thêm `lot` vào `data["lot_numbers"]` và điền `manufacture_date` / `best_before_date` cấp root nếu đang trống.

#### `def sum_lot_rows(rows: list[dict[str, Any]]) -> float | None` (`common_fields.py:L161`)
- Cộng tổng `quantity_cases > 0` của các dòng trong `lot_rows`, làm tròn 2 chữ số.

#### `def warn_if_total_mismatch(data, label, declared, computed, tolerance=0.01) -> None` (`common_fields.py:L244`)
- Nếu cả `declared` (dòng TOTAL trong file) và `computed` (tổng Σ các dòng) đều có giá trị và `abs(declared - computed) > 0.01`, thêm cảnh báo vào `data["parse_warnings"]`.

---

## 4. OCR cục bộ (`parsers/ocr.py`)

#### `def _configure_tesseract() -> str` (`ocr.py:L20`)
- **Mục đích:** Tìm file chạy `tesseract.exe` và xác thực dữ liệu ngôn ngữ (`eng` hoặc `DOF_OCR_LANG`), cache 1 lần bằng `@lru_cache(maxsize=1)`.
- **Chi tiết xử lý:** Ưu tiên `DOF_TESSERACT_CMD` → `shutil.which("tesseract")` → các đường dẫn cài đặt chuẩn trên Windows. Kiểm tra danh sách ngôn ngữ qua `pytesseract.get_languages()`; nếu thiếu binary hoặc thiếu `.traineddata` thì ném `OCRUnavailableError`.

#### `def _ocr_pass(image: Image.Image, dpi: int, language: str) -> tuple[str, float]` (`ocr.py:L64`)
- Chạy `pytesseract.image_to_data` với `--dpi {dpi} --psm 6` (`Output.DICT`), gom các word cùng `(page_num, block_num, par_num, line_num)` thành từng dòng text, và tính trung bình cộng độ tin cậy (`conf >= 0`).

#### `def _at_dpi(image: Image.Image, dpi: int) -> Image.Image` (`ocr.py:L101`)
- Xoay ảnh theo EXIF (`ImageOps.exif_transpose`), chuyển sang `RGB`. Nếu tỉ lệ `scale = dpi / source_dpi` nằm trong `(1.0, 2.0]` thì resize bằng `Image.Resampling.LANCZOS` để tăng độ sắc nét cho lần OCR thứ 2.

#### `def ocr_image(image: Image.Image, retry_dpi: bool = True) -> tuple[str, int, float]` (`ocr.py:L119`)
- Chạy pass 1 ở **300 DPI**. Nếu `retry_dpi=True` và (`confidence < 60.0` hoặc text sau khi bỏ khoảng trắng `< 40` ký tự), tự động chạy pass 2 ở **350 DPI** (qua `_at_dpi`) và chọn kết quả có `confidence` cao hơn. Trả về `(text, chosen_dpi, confidence)`.

---

## 5. Trích xuất Excel `.xls` / `.xlsx` (`parsers/excel_parser.py`)

### 5.1. Nhóm helper đọc số, ngày, PO và preview

| Hàm | Chữ ký & Vị trí | Chi tiết xử lý |
|---|---|---|
| `_to_float` | `_to_float(val) -> float \| None` (`L33`) | Bỏ dấu phẩy `,`, tìm số đầu tiên theo regex `-?\d+(?:\.\d+)?`. |
| `_strict_number` | `_strict_number(val) -> float \| None` (`L43`) | Chỉ parse ô thuần số (`\d{1,3}(?:,\d{3})*(?:\.\d+)?` hoặc `\d+(?:\.\d+)?`), tránh bắt nhầm câu văn như `"2946 CTNS..."`. |
| `_clean_po_number` | `_clean_po_number(token) -> str` (`L55`) | Cắt ký tự thừa `.,;:|& ` và bỏ đuôi `.0` do Excel lưu số nguyên thành float. |
| `_extract_po_numbers` | `_extract_po_numbers(value) -> list[str]` (`L61`) | Tìm nhãn `PO#`/`P.O.#`/`PO NO`, sau đó trích tất cả token số `\d{5,}` và dedupe. |
| `_next_cell_value` | `_next_cell_value(cell, cells, idx) -> str` (`L77`) | Nếu `cell` chứa `:` và có giá trị sau `:` thì lấy luôn; ngược lại lấy ô khác rỗng kế tiếp bên phải. |
| `_to_iso_date` | `_to_iso_date(value) -> str` (`L88`) | Chuẩn hóa `datetime`/`date`, Excel serial date (`20000..80000` từ mốc `1899-12-30`), `YYYY-MM-DD`, `DD MMM YYYY`, `MMM DD, YYYY` về `YYYY-MM-DD`. |
| `_find_column` | `_find_column(row, pattern) -> int \| None` (`L131`) | Trả về chỉ số cột đầu tiên trong `row` khớp regex `pattern` (không phân biệt hoa/thường). |
| `_date_from_columns` | `_date_from_columns(row, start) -> str` (`L138`) | Ghép 3 cột liên tiếp `[YYYY, MM, DD]` thành `YYYY-MM-DD` (dùng cho `BBD.xlsx`). |
| `_date_from_value` | `_date_from_value(value) -> str` (`L150`) | Trích `YYYY[/-]MM[/-]DD`. |
| `_date_from_day_month_year` | `_date_from_day_month_year(value) -> str` (`L160`) | Trích `DD[/-]MM[/-]YYYY` và đổi sang `YYYY-MM-DD` (dùng cho ngày phát hành sheet `TKX`). |
| `_read_xls_sheets` | `_read_xls_sheets(path) -> dict[str, list[list]]` (`L170`) | Đọc toàn bộ sheet `.xls` bằng `xlrd.open_workbook`. |
| `_read_xlsx_sheets` | `_read_xlsx_sheets(path) -> dict[str, list[list]]` (`L180`) | Đọc toàn bộ sheet `.xlsx` bằng `openpyxl.load_workbook(..., data_only=True)`. |
| `_trim_empty_preview_edges` | `_trim_empty_preview_edges(rows) -> list[list]` (`L193`) | Cắt bỏ các hàng rỗng cuối và cột rỗng bên phải để preview bảng tính gọn nhẹ. |
| `read_excel_preview` | `read_excel_preview(path) -> dict[str, Any]` (`L205`) | Đọc toàn bộ workbook (`.xls` qua `xlrd(on_demand=True)`, `.xlsx` qua `openpyxl(read_only=True)`) trả về cấu trúc `{"sheets": [...], "truncated": False}` cho API `/sheets`. |

### 5.2. Nhóm parser nghiệp vụ Excel

#### `def _parse_generic_trade_workbook(sheets: dict[str, list[list[Any]]], data: dict[str, Any]) -> None` (`excel_parser.py:L249`)
- **Mục đích:** Trích xuất dữ liệu cho các workbook của **Dollarama, London Drug, Loblaw** (Contract, Packing List, P Inv).
- **Chi tiết xử lý:**
  1. Sắp xếp sheet ưu tiên theo danh sách: `Invoice TP`, `Invoice  `, `Inv`, `Pack-Inv`, `plist`, `Plist`, `CONTRACT`, `Contract`, `BK-HD`; bỏ qua sheet nháp `plist (3)`.
  2. Quét metadata từng dòng:
     - `_extract_po_numbers` và nhãn `P.O.#`/`PO#` → `po_numbers`.
     - `EX\d{4}-\d+(?:/MP\d+)?` → `invoice_no`; `(?:SODO|SO)\s*\d{4}\.\d+` → `contract_no`.
     - `APPLICANT`, `SHIPPER`/`BENEFICIARY`/`SELLER`, `CONSIGNEE`/`BUYER` (lọc từ khóa `DAN ON`, `DOLLARAMA`, `DAN-D`, `LONDON DRUG`, `LOBLAW`, `SAM`).
     - `MEANS OF TRANSPORT`, `VESSEL`, `ETD` (chuẩn hóa `_to_iso_date`), `FROM` (`port_of_loading`), `TO` (`port_of_discharge` & `destination`).
     - Nhãn `CONTAINER/SEAL` / `CNTR` hoặc regex toàn dòng `[A-Z]{4}\d{7}\s*/\s*[A-Z0-9-]{5,20}` → `add_container_seal_pair`.
  3. Tìm bảng hàng hóa: tìm dòng header chứa `Quantity|Qty (cs)|Number of case` kèm `Description` hoặc `Amount|N.W.|Net weight`. Dò cột `price_col`, `amt_col`, `nw_col`, `gw_col` trong tối đa 4 dòng header/subheader (`_find_header_col`).
  4. Duyệt từng dòng sau header:
     - Gặp `TOTAL` → lấy giá trị tổng từ dòng TOTAL nếu có và dừng vòng lặp (`break`).
     - Dòng hàng hợp lệ (`q_val > 0`) → cộng dồn `qty_sum`, `amt_sum`, `nw_sum`, `gw_sum`, lưu `unit_price` đầu tiên, gom `names`, gom `po_numbers` từ cột PO.
  5. Ghi kết quả làm tròn 2 chữ số vào `data`, đồng bộ `po_no`, `contract_no`, `shipper`, `consignee`.

#### `def _parse_lot_code_list(rows: list[list[Any]], data: dict[str, Any]) -> None` (`excel_parser.py:L532`)
- **Mục đích:** Đọc sheet `LOT CODE LIST` (Dollarama) để lấy `invoice_no`, mã container, các mã lot 7–10 chữ số, `manufacture_date` (năm `2026`), `best_before_date` (năm `2027`/`2028`).

#### `def parse_excel_document(doc_type: str, path: Path) -> tuple[dict[str, Any], str, str]` (`excel_parser.py:L565`)
- **Mục đích:** Hàm chính parse mọi file `.xls`/`.xlsx`.
- **Chi tiết xử lý:**
  1. Đọc toàn bộ sheet; nếu lỗi trả `(data, "PARSE_ERROR", "")`. Tạo `raw_preview` từ 40 dòng đầu mỗi sheet.
  2. **Nhánh SAM (`Pack-Inv 1` hoặc `CHECK LIST`):**
     - Chọn sheet `Pack-Inv 1` (tránh `Pack-Inv 1 (CO)`). Đọc dòng 5 lấy `invoice_date`, đọc `No.:`, `SELLER:`, `BUYER:`, `Contract No`, `DATE:`, `Vessel:`, `From:`, `To:`.
     - Tìm bảng hàng hóa có `Number of bags/cartons/ctns/cases|Quantity|Qty` + `Unit Price` + `Total Amount`; dò `Net.W` và `Gross.W` trong 3 dòng subheader.
     - Duyệt từng dòng hàng đến dòng `Total`/`Tổng cộng`: cộng dồn `quantity_sum`, `total_sum`, `net_sum`, `gross_sum`; quét mô tả hàng (`MIX`, `NUT`, `MEMBER`, `CASHEW`, `PISTACHIO`) bất kể lệch cột do merged cell.
     - Nếu dòng `TOTAL` lệch `> 0.01` so với tổng cộng các dòng → ghi cảnh báo vào `parse_warnings`, nhưng vẫn ưu tiên tổng từ các dòng dữ liệu.
  3. **Nhánh `TKX`:** tìm dòng chứa `"ngày phát hành"` để lấy `invoice_date` chuẩn `YYYY-MM-DD`.
  4. **Nhánh Generic fallback:** nếu chưa có `invoice_no` và có các sheet như `Pack-Inv`, `Plist`, `Invoice TP`, `CONTRACT`, gọi `_parse_generic_trade_workbook`.
  5. **Nhánh BBD / Shelf Life (`Sheet4`, `Shelf Life List`, `LOT CODE LIST`, hoặc `doc_type == "co_lot_list"`):**
     - Tìm header có đồng thời `Manufacture Date|Product Date` và `Best Before Date`.
     - Đọc từng dòng sau header: ghép ngày từ 3 cột (`_date_from_columns`) hoặc parse chuỗi (`_date_from_value`), đọc `lot`, `quantity` (hoặc regex `CTNS`), `description`, gọi `add_lot_row` và cộng dồn `lot_row_quantity_sum` làm `quantity_cases` tổng.
     - Với sheet `Shelf...`: trích thêm `invoice_no` (`EX...`), container `[A-Z]{4}\d{7}`, `Vessel`, `ETD`.
     - Nếu là `LOT CODE LIST` & `doc_type == "co_lot_list"`: gọi thêm `_parse_lot_code_list`.
  6. **Kiểm tra đủ trường bắt buộc:** đối chiếu `expected_fields` theo `doc_type` (`excel_inv_pl`, `co_lot_list`, `contract_word`). Thiếu → `PARSE_PARTIAL`, đủ → `OK`.

---

## 6. Trích xuất PDF & Ảnh (`parsers/pdf_parser.py`)

### 6.1. Nhóm đọc trang, OCR và helper chuẩn hóa

| Hàm | Chữ ký & Vị trí | Chi tiết xử lý |
|---|---|---|
| `_to_float` | `_to_float(val: str) -> float \| None` (`L44`) | Bỏ dấu phẩy nghìn và lấy số đầu tiên. |
| `_is_valid_seal` | `_is_valid_seal(token: str) -> bool` (`L50`) | Wrapper gọi `common_fields.is_valid_seal`. |
| `_clean_po_number` | `_clean_po_number(token: str) -> str` (`L54`) | Cắt ký tự thừa và bỏ đuôi `.0`. |
| `_collect_po_tokens` | `_collect_po_tokens(text: str) -> list[str]` (`L58`) | Gom PO theo nhãn (`PO#`, `P.O. NO`) và theo pattern đặc thù (`4510\d{6}`, `48866\d{10,}`, `IPO\d{8,}`, `310845`, `303549`). |
| `_normalize_date_iso` | `_normalize_date_iso(raw: str) -> str` (`L80`) | Chuẩn hóa `YYYY/MM/DD`, `DD MMM YYYY`, `MMM DD, YYYY` về `YYYY-MM-DD`. |
| `_extract_label_value` | `_extract_label_value(text, label_pattern) -> str` (`L112`) | Tìm dòng khớp `label_pattern`; lấy giá trị cùng dòng sau `:` hoặc dòng khác rỗng ngay bên dưới. |
| `_extract_container_seal_pairs` | `_extract_container_seal_pairs(text) -> list[tuple[str, str]]` (`L128`) | Bắt cặp `CONTAINER/SEAL` cùng dòng hoặc xuống dòng (`CONTAINER\n/SEAL`), lọc qua `is_container_number` và `is_valid_seal`. |
| `_apply_common_document_fields` | `_apply_common_document_fields(text, data)` (`L147`) | Điền `applicant`, `means_of_transport`, `vessel_name`, `etd`, và gom các cặp container/seal chung. |
| `_normalize_invoice_date` | `_normalize_invoice_date(text) -> str` (`L168`) | Tìm nhãn `Invoice Date` (hoặc toàn văn bản), parse `MMM DD, YYYY` / `DD MMM YYYY` thành `YYYY-MM-DD`. |
| `_normalize_bol_date` | `_normalize_bol_date(raw: str) -> str` (`L613`) | Đổi `DD MMM YYYY` sang `DD/MM/YYYY`. |
| `_extract_pdf_pages` | `_extract_pdf_pages(path) -> tuple[list[str], list[str]]` (`L360`) | Mở PDF bằng `pymupdf`. Nếu trang có `< 20` ký tự (bỏ khoảng trắng) → render 300 DPI qua `Matrix(300/72, 300/72)` và chạy `ocr_image`. Cảnh báo nếu thiếu Tesseract hoặc confidence `< 40%` / text `< 20` ký tự. |
| `_extract_pdf_text` | `_extract_pdf_text(path) -> tuple[str, list[str]]` (`L398`) | Nối các trang từ `_extract_pdf_pages` bằng `\n`. |

### 6.2. Nhóm trích xuất theo tọa độ Word trong PDF (Layout-aware)

#### `def _group_pdf_lines(words: list[tuple[Any, ...]]) -> list[tuple[float, list[tuple[float, str]]]]` (`pdf_parser.py:L643`)
- Gom danh sách word `(x0, y0, x1, y1, text, ...)` từ `page.get_text("words")` thành từng dòng dựa theo độ lệch tung độ `|y0 - line_y| <= 3 px`, sau đó sắp xếp các word trong mỗi dòng từ trái sang phải theo `x0`.

#### `def _extract_grid_label_fields(words: list[tuple[Any, ...]], data: dict[str, Any]) -> None` (`pdf_parser.py:L658`)
- Tìm các tiêu đề cột `PORT OF LOADING`, `PORT OF DISCHARGE`, `PLACE OF DELIVERY` (`_GRID_LABELS`).
- Khi thấy tiêu đề trên 1 dòng, lấy dòng ngay bên dưới (`0 < value_y - line_y <= 30 px`) và lọc các word nằm trong dải hoành độ `[start_x - 8, next_label_x - 2)` (hoặc `start_x + 250`). Điền vào `port_of_loading`, `port_of_discharge`, `place_of_delivery`, `destination`.

#### `def _extract_word_container_seal_pairs(words: list[tuple[Any, ...]], data: dict[str, Any]) -> None` (`pdf_parser.py:L704`)
- Quét các word theo thứ tự trên-xuống, trái-phải:
  1. Nếu word có dạng dính liền `CONTAINER/SEAL` → tách thẳng và gọi `add_container_seal_pair`.
  2. Nếu word là `CONTAINER`: tìm seal ở **cùng dòng bên phải** (`|wy0 - y0| <= 3 px`, `0 < wx0 - x0 <= 120 px`); nếu không thấy, tìm ở **dòng dưới cùng cột** (`0 < wy0 - y0 <= 30 px`, `|wx0 - x0| <= 30 px`).
  3. Mọi token ứng viên đều phải vượt qua `is_valid_seal(normalize_seal(wtext))`.

#### `def _weight_header_kind(token: str) -> str` & `def _parse_pdf_number(token: str) -> float | None` (`pdf_parser.py:L782, L787`)
- `_weight_header_kind`: chuẩn hóa token header (bỏ ký tự đặc biệt) và ánh xạ qua `_WEIGHT_HEADER_KINDS` (`quantity`, `piece`, `po`, `description`, `pack`, `net`, `gross`, `measurement`, `expiry`).
- `_parse_pdf_number`: bỏ hậu tố `KGS`/`KG`/`CBM`/`M3` và chỉ nhận số hợp lệ.

#### `def _extract_weight_totals_from_pdf_words(pages_words: list[list[tuple[Any, ...]]], data: dict[str, Any]) -> None` (`pdf_parser.py:L798`)
- **Mục đích:** Tính chính xác tổng `quantity_cases`, `net_weight_kg`, `gross_weight_kg` trên PDF nhiều cột (BOL, FCR, Telex HBL, Packing List) mà không bị nhầm cột `MEASUREMENT/CBM` hoặc nhân đôi dòng `TOTAL`.
- **Chi tiết xử lý:**
  1. Tìm dòng header neo có `net` hoặc `gross` (`anchor_y`), gom tất cả nhãn cột trong dải `±15 px`, khử trùng nhãn cùng loại (`< 5 px`), loại bỏ cột `GROSS MEASUREMENT` (khi `gross` đứng sát bên trái `measurement` `<= 30 px`).
  2. Tính tâm hoành độ `center` cho từng cột; yêu cầu phải có ít nhất cột `gross`.
  3. Gom các dòng dưới header (dừng khi khoảng trống dọc `> 120 px` để tránh bắt nhầm ngày ký/footer).
  4. Với mỗi token số trên dòng, gán vào cột có `center` gần nhất (ngưỡng `<= 85 px`), chỉ giữ `quantity`, `net`, `gross`.
  5. Nếu dòng có chữ `TOTAL`/`TỔNG` hoặc là dòng chỉ toàn số (không có chữ) sau khi đã có dòng dữ liệu → lưu vào `declared` và `break`. Ngược lại đưa vào `row_values`.
  6. Cộng tổng `row_values`; đối chiếu với `declared` (lệch `> 0.01` → ghi `parse_warnings`). Ưu tiên tổng cộng dòng (`computed`), fallback sang `declared` nếu không có dòng lẻ.

#### `def _extract_bol_from_pdf_words(path: Path, data: dict[str, Any]) -> None` (`pdf_parser.py:L953`)
- Gọi lần lượt `_extract_grid_label_fields`, `_extract_word_container_seal_pairs`, `_extract_weight_totals_from_pdf_words`, `sync_container_seal_legacy`, và định vị nhãn `SAILING DATE` ở trang 1 để lấy `departure_date` nằm ngay dưới (`0 < dy <= 35 px`).

### 6.3. Nhóm parser theo loại chứng từ PDF & Ảnh

| Hàm | Vị trí | Chi tiết trích xuất |
|---|---|---|
| `_parse_commercial_invoice` | `L207` | Invoice No (`Commercial Invoice No.`, `No.`, `EX...`), `invoice_date`, seller/buyer, `po_numbers`, vessel, `From`/`To`, `commodity_name`, `TOTAL $...`, cặp container/seal, N.W./G.W. dạng `x \| y`, quantity, MFG/BBD, lot 8 chữ số. |
| `_parse_po` | `L403` | PO/IPO (`PO Number`, `Order #`, `_collect_po_tokens`, ưu tiên `IPO*`), `po_date`, vendor/consignee, `quantity_cases`, `total_amount`, dòng bảng sau `Description` (lấy `commodity_name`, offset `+3` qty, `+7` unit price, `+8` total), `Port of Loading` / `Port of Discharge`. |
| `_parse_co` | `L503` | Exporter/Importer, `invoice_no` (`EX...`), `contract_no`/`po_no`, `hs_code` (`200819`), `invoice_date`, mục `4.0` (`Departure date`, `Port of discharge`, `Vessel name`, fallback `EVER WORLD`/`SHEKOU`), `gross_weight_kg`, `lot_numbers` (`LOT/BATCH NO`). |
| `_parse_phyto` | `L569` | Exporter/Importer, `contract_no`, `port_of_discharge` (`Port of discharge`/`Point of entry`, fallback `SHEKOU, CHINA`), mục 8: tên hàng trước `N.W.:` (`phyto_item_name`), khối lượng `N.W.: ... KGS` và `G.W.: ... KGS`. |
| `_parse_fcr` | `L994` | Forwarder's Cargo Receipt (Loblaw): `SHIPPER`, `CONSIGNEE`, `po_numbers`, cặp container/seal, `VESSEL/VEHICLE` + `VOYAGE/TRIP`, `CARRIER`, `RECEIVED ON`, `ONBOARD DATE`, `TOTAL NO. OF PKGS`, `TOTAL GROSS WEIGHT`, `ORIGIN`/`LOAD`/`DISCHARGE`/`DESTINATION`. |
| `_parse_telex_hbl` | `L1051` | Telex HBL (London Drug): ưu tiên trang chứa `ATTACHED SHEET` (hoặc trang 2), cặp container/seal, `po_numbers`, `CARTONS`, trọng lượng sau `CARTONS`, `Ocean Vessel` (hoặc `MSC ROMA V....`), `SHIPPED ON BOARD`. |
| `_parse_bol` | `L1105` | Nếu thấy `FCR No.` + `TOTAL GROSS WEIGHT` → chuyển sang `_parse_fcr`. Ngược lại trích shipper, consignee, vessel, sailing date, ports, container/seal (kể cả dạng xuống dòng), pallet, cartons, G.W.; nếu là Telex HBL gọi `_parse_telex_hbl`; cuối cùng tìm mảng JSON `[ {...} ]` cho `bol_table_rows` (lỗi JSON → ghi cảnh báo fallback). |
| `_parse_packing_table` | `L1267` | Quét bảng text sau dòng `Qty`/`Quantity`: hỗ trợ layout London (6 dòng: qty, PO#, desc, pack, NW, GW) và Loblaw (5 dòng: qty, desc, pack, NW, GW), hoặc dòng `Total`; chỉ điền nếu tọa độ chưa điền. |
| `_parse_packing_list` | `L1331` | Gọi `_parse_commercial_invoice` + `_parse_packing_table` + `_extract_container_seal_pairs`. |
| `_parse_coa` | `L1338` | COA (Dollarama): `invoice_no` (`EX...`), container, `APPLICANT/BUYER`, kết quả `Pass` → `coa_result`, 10 mã lot đầu (`\b\d{7,10}\b`). |
| `_parse_document_text` | `L1354` | Điều phối theo `doc_type`, kiểm tra `required_fields` tương ứng từng loại chứng từ và kiểm tra cảnh báo OCR thấp để trả `OK` / `PARSE_PARTIAL` / `PARSE_FALLBACK`. |
| `parse_pdf_document` | `L1412` | Gọi `_extract_pdf_pages`; nếu `doc_type == "bol"` chạy `_extract_bol_from_pdf_words`; nếu `doc_type == "packing_list"` chạy `_extract_weight_totals_from_pdf_words`; cuối cùng gọi `_parse_document_text`. |
| `parse_image_document` | `L1432` | Mở ảnh bằng PIL, gọi `ocr_image`, gắn cảnh báo confidence/độ dài text và gọi `_parse_document_text`. |

---

## 7. Trích xuất Word `.docx` (`parsers/docx_parser.py`)

| Hàm | Chữ ký & Vị trí | Chi tiết xử lý |
|---|---|---|
| `_parse_labeled_dates` | `_parse_labeled_dates(text, data)` (`L32`) | Tìm `Manufacture/Production/Mfg Date` và `Best Before/Expiry/BBD Date` theo `_LABELED_DATE`. |
| `_parse_date_columns` | `_parse_date_columns(text_nodes, data)` (`L51`) | Khi ngày bị tách thành 6 node text liên tiếp `[YYYY, MM, DD, YYYY, MM, DD]` sau nhãn `Manufacture Date`, ghép và validate qua `datetime.date`. |
| `_to_float`, `_parse_number_text`, `_parse_number_from_row` | `L85, L91, L125` | Parse số thực có dấu phẩy nghìn từ chuỗi hoặc ô bảng theo chỉ số cột. |
| `_cell_own_text` | `_cell_own_text(cell) -> str` (`L103`) | Chỉ lấy `./w:p//w:t/text()` trực tiếp của ô `w:tc`, tránh trộn text của bảng con lồng bên trong vào ô cha. |
| `_docx_table_rows` | `_docx_table_rows(document) -> list[list[list[str]]]` (`L112`) | Duyệt mọi phần tử `.//w:tbl` trong XML (bao gồm bảng lồng), trích từng hàng `./w:tr` và từng ô `./w:tc`. |
| `_parse_packing_list_tables` | `_parse_packing_list_tables(document, data)` (`L131`) | Tìm bảng có đồng thời cột `N.W./NET WEIGHT`, `G.W./GROSS WEIGHT` và `QUANTITY/QTY/CARTON/CASE`. Duyệt từng dòng: tách container/seal, gọi `add_container_row`; gặp `TOTAL`/`TỔNG CỘNG` lưu `declared_*`. Sau bảng, cộng Σ `container_rows`, gọi `warn_if_total_mismatch` (dung sai `0.01`) và đồng bộ `quantity_cases`, `net_weight_kg`, `gross_weight_kg`. |
| `_parse_contract_fields` | `_parse_contract_fields(text, data)` (`L292`) | Trích `CONTRACT No.`, `IPO...`, `Date`, `SHIPPER`, `Tel`, `FAX`, `Coonsignee`, `Terms of delivery`, `Loading Port & Destination`, `G.W.`, `Cont No`, `Seal No.`, và đọc 4 số liên tiếp sau dòng `MIX NUT`/`MEMBER` (`N.W.`, `Qty`, `Unit price`, `Total`). |
| `_parse_commercial_invoice_section` | `_parse_commercial_invoice_section(text, data)` (`L388`) | Cắt đoạn từ `COMMERCIAL INVOICE` trở đi; trích `invoice_no` (`EX...`), `invoice_date` (chuẩn hóa `YYYY-MM-DD`), container và seal. |
| `_parse_packing_and_container_fields` | `_parse_packing_and_container_fields(text, data)` (`L462`) | Quét toàn văn bản tìm cặp `CONTAINER / SEAL` và container theo nhãn `Cont No./Seal No.`. |
| `parse_docx_document` | `parse_docx_document(doc_type, path)` (`L480`) | Đọc mọi text node `.//w:t/text()` (không mất chữ trong textbox), chạy tuần tự 6 bộ parser trên. Nếu thiếu `manufacture_date`/`best_before_date` và có ảnh nhúng (`RT.IMAGE`) thì chạy `ocr_image` rồi parse lại. Nếu `doc_type == "contract_word"` và đã có `contract_no` hoặc `total_amount` thì trả `OK` ngay. |

---

## 8. Hồ sơ đối tác & Gộp file (`partner_profiles.py`, `main.py`)

### 8.1. `partner_profiles.py`

| Hàm | Chữ ký & Vị trí | Chi tiết xử lý |
|---|---|---|
| `_doc_meta` | `_doc_meta(key, label=None, required=None)` (`L10`) | Lấy metadata gốc từ `DOC_TYPES` và ghi đè `label`/`required` theo đối tác. |
| `get_partner_profile` | `get_partner_profile(partner_id) -> dict` (`L224`) | Trả về cấu hình trong `PARTNER_PROFILES` (`sam`, `dollarama`, `dan_d_food`, `loblaw`), mặc định `sam`. |
| `get_partner_phase_definitions` | `get_partner_phase_definitions(partner_id) -> list[dict]` (`L229`) | Trả về danh sách các phase đang kích hoạt của đối tác (SAM: P1–P7, Dollarama: P1–P6, London Drug: P1–P5, Loblaw: P1–P4). |
| `get_partner_active_phase_nums` | `get_partner_active_phase_nums(partner_id) -> list[int]` (`L233`) | Trả về danh sách số thứ tự phase hợp lệ `[1, 2, ...]`. |
| `get_partner_doc_types` | `get_partner_doc_types(partner_id) -> list[dict]` (`L237`) | Trả về danh sách 5–9 slot chứng từ hiển thị ở Bước 1 theo đối tác. |

### 8.2. Gộp nhiều file cùng `doc_type` & Điều phối (`main.py`)

- **`_save_parsed_doc(session_id, doc_type, filename, dest_path)` (`main.py:L191`):** Gọi `parse_document`, lưu bản ghi vào bảng `audit_documents` (nếu trùng `session_id + doc_type + filename` thì ghi đè), và cập nhật `po_number`/`contract_no` ở `audit_sessions`.
- **`_recompute_session_document_ids(conn, session_id)` (`main.py:L242`):** Tính lại `po_number` và `contract_no` của phiên sau khi xóa file.
- **`run_single_phase(session_id, phase_num, req)` (`main.py:L620`):**
  1. Kiểm tra `phase_num` thuộc `active_nums` của đối tác và phase liền trước (`previous_active_phase`) đã được `confirmed` chưa.
  2. **Gộp nhiều file cùng `doc_type` vào `docs_by_type`:**
     - Các trường danh sách (`lot_numbers`, `po_numbers`, `container_seal_pairs`, `container_rows`, `lot_rows`): gộp nối và **dedupe** giữ nguyên thứ tự.
     - `container_no`, `seal_no`, `po_no`: tách theo `";"`, khử trùng lặp và nối lại bằng `"; "`.
     - Các trường scalar khác: ghi đè bằng giá trị khác rỗng tiếp theo.
     - Vẫn giữ nguyên danh sách `documents` gốc để `audit_engine` có thể ưu tiên từng file riêng lẻ (ví dụ ưu tiên `Shelf life` trước `BBD`).
  3. Gọi `audit_engine.run_phase(...)` và lưu kết quả vào `phase_results`.

---

## 9. Audit engine — Đối chiếu (`audit_engine.py`)

### 9.1. Nhóm cấu hình, chọn nguồn và định dạng

| Hàm | Chữ ký & Vị trí | Chi tiết xử lý |
|---|---|---|
| `resolve_phase_fuzzy_threshold` | `resolve_phase_fuzzy_threshold(phase_num, source_of_truth=None, override=None) -> float` (`L62`) | Ưu tiên ngưỡng `override` (kẹp `[0, 100]`) → ngưỡng đã lưu trong `source_of_truth["phase_fuzzy_thresholds"]` → `default_thresholds` theo `partner_id`. |
| `previous_active_phase` / `next_active_phase` | `L87, L94` | Trả về phase liền trước / liền sau trong danh sách active phase của đối tác. |
| `_fmt_num`, `_norm`, `_compose_join`, `_compose_labeled`, `_compose_pair` | `L101–L140` | Chuẩn hóa số (tối đa 2 số lẻ, bỏ `.00`), gộp khoảng trắng, ghép chuỗi có nhãn (`Qty=..., N.W.=...`) hoặc mũi tên (`A -> B`). |
| `_fuzzy_score` | `_fuzzy_score(a, b) -> float` (`L156`) | Tính `max(fuzz.token_sort_ratio, fuzz.token_set_ratio)` trên chuỗi viết hoa đã chuẩn hóa khoảng trắng. |
| `_sources_for_doc_type` | `_sources_for_doc_type(docs_by_type, doc_type) -> list[dict]` (`L244`) | Với `co_lot_list`, sắp xếp các file có chữ `"shelf life"` lên đầu danh sách trước `BBD`. |
| `_resolve_role` | `_resolve_role(docs_by_type, role, exclude_filenames=None)` (`L282`) | Duyệt thứ tự ưu tiên trong `ROLE_CANDIDATES[role]` (bỏ qua file nằm trong `exclude_filenames`). File đầu tiên làm nguồn chính (`display_filenames`), các file sau chỉ bù các trường còn thiếu. Trả `(merged, display_filenames, all_used_filenames)`. |
| `_resolve_pair` | `_resolve_pair(docs_by_type, role_a, role_b)` (`L325`) | Gọi `_resolve_role` cho `role_a`, rồi gọi `_resolve_role` cho `role_b` với `exclude_filenames=set(files_a)` để **không bao giờ đối chiếu một file với chính nó**. |
| `_attach_sources` | `_attach_sources(checks, source_map)` (`L347`) | Gán `source_file_1` và `source_file_2` (tên file thực tế hoặc thông báo `"Thiếu file: ..."`) cho từng check. |

### 9.2. Nhóm các hàm tạo & đối chiếu Check

#### `def _make_check(cid, status, val_a, val_b, sim, evidence, action, cause="", fix="", source_truth="PO khách / Contract", risk="Trung bình") -> dict` (`audit_engine.py:L401`)
- Đóng gói object kết quả check chuẩn gồm các key: `id`, `status`, `giá_trị_A`, `giá_trị_B`, `độ_giống`, `bằng_chứng`, `hành_động`, `nguyên_nhân`, `cách_sửa`, `nguồn_gốc`, `rủi_ro`.

#### `def _check_exact(cid, val_a, val_b, evidence, source_truth="PO khách / Contract", risk="Cao") -> dict` (`audit_engine.py:L429`)
- So sánh bằng nhau tuyệt đối không phân biệt hoa/thường (`a_s.upper() == b_s.upper()`). Nếu một trong hai vế rỗng → `THIẾU`.

#### `def _check_fuzzy(cid, val_a, val_b, evidence, threshold=80.0, source_truth="Contract / PO khách", risk="Trung bình") -> dict` (`audit_engine.py:L721`)
- Tính `_fuzzy_score(a_s, b_s)` và so với `threshold` (ví dụ `50%` hoặc `80%`). Thiếu 1 trong 2 vế → `THIẾU`.

#### `def _check_container_seal(cid, data_a, data_b, evidence, source_truth="PO khách / Contract", risk="Cao") -> dict` (`audit_engine.py:L522`)
- Gọi `_container_seal_parts` cho cả A và B để trích tập `containers`, `seals` và `pair_map`.
- So sánh theo **tập hợp** (`set(containers_a) == set(containers_b)` và `set(seals_a) == set(seals_b)`), không phụ thuộc thứ tự xuất hiện.
- Nếu cả A và B đều có đủ cặp container ↔ seal (`has_complete_pairs`), kiểm tra thêm từng container chung có khớp đúng mã seal tương ứng hay không. Liệt kê rõ mã thiếu/thừa ở vế A hoặc vế B.

#### `def _check_weight_totals(cid, metric_sources, evidence, source_truth="Chứng từ gốc", risk="Cao") -> dict` (`audit_engine.py:L611`)
- So sánh tổng `N.W.` và `G.W.` giữa nhiều nguồn độc lập (ví dụ `Report` vs `Contract/Excel` vs `BOL`) với dung sai **`WEIGHT_TOLERANCE_KG = 0.01` kg**.
- Một chỉ số cần ít nhất 2 nguồn có số liệu; nếu thiếu nguồn hoặc thiếu giá trị → `missing_fields`. Nếu chênh lệch bất kỳ cặp nào `> 0.01 kg` → `failed_fields`.
- Trạng thái tổng: ưu tiên `THIẾU` nếu có `missing_fields`, kế đến `FAIL` nếu có `failed_fields`, ngược lại `PASS`.

#### `def _check_group(cid, fields, evidence_title, source_truth="Chứng từ gốc", risk="Cao") -> dict` (`audit_engine.py:L1611`)
- Đối chiếu nhiều trường trong một check duy nhất. Mỗi phần tử `field` hỗ trợ 6 mode:
  - `set`: so sánh 2 tập list đã sort (`PO# 2 chiều`).
  - `token_set`: tách chuỗi theo `[;,|\n]+` thành tập token viết hoa rồi so khớp.
  - `number`: so khớp số qua `_num_similarity` đạt `threshold` (mặc định `100.0`).
  - `date`: chuẩn hóa 2 vế qua `_normalize_date_iso` rồi so khớp chính xác.
  - `fuzzy`: so `_fuzzy_score >= threshold` (mặc định `80.0`).
  - `exact`: so khớp chuỗi không phân biệt hoa/thường.
- Trạng thái tổng: `THIẾU` (nếu có trường thiếu) → `FAIL` (nếu có trường lệch) → `PASS`; `độ_giống` là trung bình cộng điểm các trường.

#### `def run_phase(phase_num, docs_by_type, source_of_truth, prior_checks=None, fuzzy_threshold=None)` & `def _run_partner_phase(...)` (`audit_engine.py:L812, L1758`)
- `run_phase`: Lấy `partner_id` từ `source_of_truth`; nếu `partner_id != "sam"` thì ủy quyền cho `_run_partner_phase`. Với `sam`, ánh xạ phase hiển thị `1..7` sang nhánh kiểm tra tương ứng (P1: bộ chứng từ + Container/Seal; P2: Contract ↔ Excel Invoice-PL; P3: Cảng & IPO; P4: Report ↔ Shelf Life/BOL/Contract N.W./G.W.; P5: IPO/Contract ↔ Phyto; P6: CO ↔ BOL; P7: CO ↔ Contract).
- `_run_partner_phase`: Thực thi bộ check riêng cho **Dollarama** (P1–P6, gồm COA ↔ Lot Code List), **London Drug** (P1–P5, gồm PKL ↔ Telex HBL), và **Loblaw** (P1–P4, gồm PO# 2 chiều, Means of Transport, ETD ↔ Onboard, FCR).

---

## 10. Bảng loại chứng từ theo khách hàng (`partner_profiles.py`)

| Khách hàng | File/chứng từ | `doc_type` | Phase sử dụng chính |
|---|---|---|---|
| SAM | Contract `.xls` (`Pack-Inv 1`, `CHECK LIST`, `BK-HD`, `TKX`) | `excel_inv_pl` | P2, P3, P4, P5, P7 |
| SAM | IPO/PO PDF | `po_customer` | P1, P3, P5 |
| SAM | Commercial Invoice PDF | `commercial_invoice` | P1, P2 |
| SAM | Phyto PDF | `phyto` | P3, P5 |
| SAM | CO PDF | `co` | P6, P7 |
| SAM | BOL/FCR PDF (`VNO...SGN...pdf`) | `bol` | P1, P3, P4, P6 |
| SAM | Report `.docx` (Contract + Invoice + Packing List + BBD) | `doc_report` / `contract_word` | P1, P2, P4 |
| SAM | BBD / Shelf Life `.xlsx` | `co_lot_list` | P4 |
| DOLLARAMA | Contract / PKL Excel / PKL PDF / BOL | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P4 |
| DOLLARAMA | COA PDF, Lot Code List | `coa`, `co_lot_list` | P5 |
| LONDON DRUG | Contract, P Inv Excel, PKL PDF, Telex HBL | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P5 |
| LOBLAW | Contract, P Inv Excel, PKL PDF, FCR | `contract_word`, `excel_inv_pl`, `packing_list`, `bol` | P1–P4 |

---

## 11. Tài liệu liên quan

- `webapp/DOI_CHUNG_HIGHLIGHT.md`: cơ chế tô sáng đối chứng giữa hai khung preview.
- `README.md` (root): kiến trúc tổng thể, cài đặt, chạy dev/test/build EXE.
- `webapp/backend/test_audit.py`: test tích hợp cho parser, audit và 4 đối tác.
