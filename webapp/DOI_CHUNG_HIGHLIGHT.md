# Hiệu ứng tô sáng đối chứng

## Mục đích

Giao diện audit dùng hai khung preview nguồn để người dùng đối chiếu dữ liệu trái/phải. Khi bấm vào một dòng/cột trong bảng đối chứng hoặc một trường dữ liệu đã parse, hệ thống tô sáng vùng tương ứng ở preview file gốc và tự cuộn tới đúng vị trí cần xem.

## Luồng tương tác

1. Người dùng chạy một phase và mở khung **Preview đối chứng hai nguồn**.
2. Khi bấm vào một dòng trong bảng đối chứng:
   - Hàng được chọn nhận nền xanh nhạt.
   - Hai khung preview nguồn được đánh dấu nhẹ.
   - Các giá trị trong `giá_trị_A` / `giá_trị_B` được tách theo nhãn (`Qty=`, `N.W.=`, `G.W.=`, `CNTR=`, `SEAL=`, ...) và tô sáng trong preview.
3. Khi bấm vào một dòng trong bảng **Dữ liệu đã parse**:
   - Dòng được chọn nhận nền xanh dương.
   - Hệ thống tự xác định check phù hợp theo field + file nguồn; nếu check có nhiều file ở một vế (ví dụ `Contract.xls; BOL.pdf`), tự chọn file chứa giá trị/ngữ cảnh cần đối chiếu và vẫn giữ đủ danh sách file trong dropdown.
   - **Cả hai khung preview Nguồn A ↔ Nguồn B luôn được đồng bộ mở đúng cặp file của check đó**; dòng trạng thái hiển thị `Check X • Nguồn A: ... ↔ Nguồn B: ...`.
   - Preview file nguồn được bấm tô sáng giá trị tương ứng (kể cả khác định dạng số/ngày) và tự cuộn tới vùng tô.
   - Phía đối chứng: dòng cùng trường (ví dụ cùng `gross_weight_kg`) được tô màu vàng cam; preview phía đối chứng tô giá trị counterpart tương ứng trong chuỗi check đang chọn và tự chuyển trang/sheet/cuộn tới vùng tô.
   - Với field dạng danh sách object (`container_rows`, `lot_rows`, `container_seal_pairs`, `bol_table_rows`): bảng parse hiển thị thêm các dòng con; bấm vào dòng con nào sẽ highlight đúng giá trị con đó.
   - Áp dụng cho mọi khách hàng (SAM, Dollarama, London Drug, Loblaw): alias nhận diện field bao gồm cả nhãn composite như `Seal No`, `PO Number`, `Ocean Vessel`, `Quantity`, `Gross Weight`, `Means of Transport`, `ETD ↔ Onboard`, `Cảng xếp`, `Cảng dỡ`, `PO# (2 chiều)`, `N.W./G.W. Contract/Excel`...
4. Khi bấm vào ô **Nguồn A** hoặc **Nguồn B** trong bảng check:
   - Màu xanh dương và vàng cam được đảo ngược.
   - Selection cũ từ bảng parse được xóa để tránh tô sáng stale.
   - Preview hai phía nhận giá trị từ đúng vế check.

## Quy tắc tô sáng

- Chuẩn hóa khi so khớp (không phân biệt hoa/thường, gộp khoảng trắng):
  - **Số**: `29400` khớp `29,400`, `29,400.00`, `29400.00`, `29400.000`; `26577.6` khớp `26,577.60`.
  - **Ngày**: `2026-12-18`, `18/12/2026`, `18 DEC., 2026`, `18 DEC 2026`, `18/DEC/2026`, `DEC 18, 2026` đều được sinh biến thể để match lẫn nhau (ví dụ CO `Departure date: 25/12/2026` ↔ BOL/FCR `SAILING DATE 25 DEC., 2026`).
- **Cụm địa danh/tên phải match nguyên cụm**: `SHEKOU, CHINA` không bị tách thành `SHEKOU` + `CHINA` để tránh tô loang các ô địa chỉ có chữ `CHINA`; chỉ tách list khi giá trị là danh sách số/mã (ví dụ `4510559492, 4510559493`).
- **Tên/địa chỉ**: chuẩn hóa apostrophe cong/thẳng (`’` ↔ `'`), gạch nối (`–` ↔ `-`), dấu chấm/gạch dưới trong `MIXED.NUTS` ↔ `MIXED NUTS`; match xuyên dòng/nhiều text item PDF.
- **Counterpart theo dữ liệu tài liệu**: khi bấm một field đã parse, giá trị counterpart được lấy ưu tiên từ chính tài liệu đối chứng (`document.extracted`) theo alias ngữ nghĩa (`shipper` ↔ `seller_name`, `consignee` ↔ `buyer_name`, `departure_date` ↔ `etd`, `port_of_discharge` ↔ `destination`, `gross_weight_kg`, …) thay vì chỉ đọc chuỗi check. Vì vậy các field không nằm trong check hiện tại như shipper/consignee/gross weight ở P6 hay seller/shipper ở P7 vẫn tô đúng vùng trên tài liệu đối chứng; không fallback sang terms không liên quan của check.
- Giá trị rất ngắn (dưới 2 ký tự) và chuỗi `THIẾU` không dùng để tô.
- Với giá trị số, tránh tô nhầm vào số dài hơn (ví dụ `29` không tô vào `299`).
- Tô **tất cả** lần xuất hiện trong tài liệu, không chỉ lần đầu; xử lý giá trị bị Word tách nhiều run text.
- Màu:
  - **Xanh dương**: bên đang chọn / giá trị local.
  - **Vàng cam**: bên đối chứng / counterpart.
  - Khung preview cũng có ring xanh dương (selected) hoặc vàng cam (counterpart).

## Hành vi tự động theo loại preview

- **DOCX**: highlight trong toàn bộ tài liệu, bỏ mark cũ khi đổi lựa chọn (không tải lại file), ưu tiên vị trí khớp ngữ cảnh field (tiêu đề cột/TOTAL) và cuộn viewport tới mark đầu tiên.
- **Excel (`SpreadsheetPreview`)**: so khớp từng ô; ưu tiên ô khớp ngữ cảnh cột/hàng (ví dụ cột `Gross.W`) và sheet hiện tại; tự chuyển đúng sheet và trang (200 dòng/trang) chứa giá trị; cuộn ô được tô vào giữa khung.
- **PDF có text layer**: cache text các trang theo file; quét text để tự chuyển tới trang chứa giá trị, ưu tiên trang có ngữ cảnh field; `customTextRenderer` tô cả trường hợp giá trị bị tách nhiều text item bằng cách map range theo item; cuộn tới mark đầu tiên.
- **PDF không có text layer (scan)**: hiển thị banner thông báo không thể tô chính xác trên PDF scan; dữ liệu parse ở bảng trên vẫn được đối chiếu.
- **Bấm lại cùng một field**: mỗi lần click đều phát sinh selection mới nên preview tự nhảy lại đúng vùng/trang/sheet dù trước đó người dùng đã cuộn hoặc đổi trang/sheet thủ công.
- **Ảnh/scan (PNG/JPG/TIFF)**: hiển thị thông báo file không có tọa độ OCR nên không tô chính xác trên ảnh; dữ liệu parse ở bảng trên vẫn được tô/đối chiếu.

## Phạm vi theo phase

- Phase 1: highlight Container/Seal giữa Commercial Invoice và BOL.
- Phase 2: highlight Qty, N.W., G.W., Unit Price, Total, ngày invoice.
- Phase 3: highlight cảng, lộ trình, tàu.
- Phase 4: highlight MFG, Qty, tổng N.W./G.W. giữa Report ↔ Shelf Life/BBD ↔ Contract/Excel ↔ BOL.
- Phase 5: highlight tên hàng/N.W./G.W. giữa IPO/Contract với Phyto.
- Phase 6: highlight ngày đi, cảng dỡ, tàu giữa CO và BOL.
- Phase 7: highlight cảng/lộ trình giữa CO và Contract.

Các check mới cho tổng N.W./G.W. dùng cùng cơ chế: bấm `gross_weight_kg` ở bảng parse sẽ tô giá trị tương ứng trong cả hai preview (ví dụ `29,400.00` bên Report DOCX và `28812` bên Excel/BOL).

## Giới hạn

- PDF scan/ảnh không có tọa độ OCR chi tiết từng từ nên chưa thể vẽ hộp tô chính xác lên ảnh; cần bổ sung OCR bounding boxes nếu muốn hỗ trợ đầy đủ.
- Với PDF mà giá trị bị chia cắt thành nhiều text item khác nhau, việc tô có thể tô từng phần; trang chứa giá trị vẫn được tự chuyển tới.
- Nếu giá trị không tồn tại trong tài liệu gốc (ví dụ dữ liệu check nhập tay hoặc file bị OCR sai), preview sẽ không tìm thấy mark và không cuộn.
- Khi chuyển phase hoặc chọn check khác, selection cũ được reset để tránh giữ sai highlight của check cũ.
