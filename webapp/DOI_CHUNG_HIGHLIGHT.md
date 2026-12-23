# Hiệu ứng tô sáng đối chứng

## Mục đích

Giao diện audit dùng hai khung preview nguồn để người dùng đối chiếu dữ liệu trái/phải. Khi bấm vào một dòng hoặc một ô dữ liệu, hệ thống tô sáng đồng thời vùng tương ứng ở hai bên để tránh phải so sánh bằng mắt giữa các file khác nhau.

## Luồng tương tác

1. Người dùng chạy một phase và chọn một dòng trong bảng đối chứng.
2. Khi bấm vào dòng:
   - Hàng được chọn nhận nền xanh nhạt.
   - Hai khung preview nguồn được đánh dấu nhẹ.
   - Các dòng dữ liệu parse có giá trị trùng với dòng kiểm tra được tô sáng.
3. Khi bấm vào ô **Nguồn A**:
   - Ô Nguồn A nhận màu xanh dương.
   - Khung preview Nguồn A nhận ring xanh dương.
   - Khung preview Nguồn B nhận ring vàng cam để báo vùng đối chứng.
   - Các dòng parse ở hai khung được tô màu theo cùng trạng thái.
4. Khi bấm vào ô **Nguồn B**:
   - Màu xanh dương và vàng cam được đảo ngược.
   - Nguồn B là ô đang chọn, Nguồn A là vùng đối chứng.

## Quy tắc tô sáng

- Chỉ các dòng parse có giá trị xuất hiện trong `giá_trị_A` hoặc `giá_trị_B` của check đang chọn mới được tô.
- Giá trị rất ngắn (dưới 2 ký tự) không được dùng để so khớp nhằm tránh tô nhầm.
- Chuỗi được chuẩn hóa về chữ hoa và bỏ khoảng trắng đầu/cuối trước khi so khớp.
- Với check ghép nhiều trường như `Qty`, `N.W.`, `G.W.`, `CNTR`, `SEAL`, từng giá trị parse riêng lẻ vẫn có thể được tô nếu nó nằm trong chuỗi check.
- Nếu không có dòng parse nào khớp, khung preview vẫn được tô để người dùng biết cặp nguồn đang được đối chứng.

## Màu sắc

| Trạng thái | Màu | Ý nghĩa |
| --- | --- | --- |
| Ô đang chọn | Xanh dương | Người dùng vừa bấm bên này |
| Vùng đối chứng | Vàng cam | Bên còn lại cần kiểm tra tương ứng |
| Chọn cả dòng | Xanh nhạt + viền đỏ nhạt | Đang xem cặp check nhưng chưa chọn bên nào |
| Không chọn | Viền xám thường | Không có liên kết highlight |

## Phạm vi theo phase

- Phase 0: highlight các nguồn parse và source of truth.
- Phase 2: highlight số invoice/date, shipper, consignee, quantity, weight, unit price và total.
- Phase 3: highlight port/loading/destination/discharge giữa Report và BOL/Phyto/CO.
- Phase 6: highlight MFG/BBD và số thùng giữa Report và Shelf Life.
- Phase 7:
  - `7.1`: Excel Contract ↔ Phyto.
  - `7.2`: CO ↔ BOL.
  - `7.3`: CO ↔ Contract workbook.

Các check này thuộc luồng active `0 → 2 → 3 → 6 → 7`; P5 và P8 không còn là bước điều hướng.

## Giới hạn

- Với PDF có text layer, DOCX và Excel, preview gốc có thể tô đậm trực tiếp theo giá trị check.
- Với ảnh scan/PDF scan không có text layer, hiệu ứng được áp dụng ở bảng dữ liệu parse; nếu OCR không cung cấp tọa độ vùng thì chưa thể tô đúng ô/vùng trên ảnh gốc.
- Nếu OCR trả về sai chính tả hoặc thiếu text, dòng parse có thể không khớp; người dùng vẫn có thể mở file gốc để xác thực thủ công.
- Khi chuyển sang phase khác, trạng thái highlight được reset để tránh giữ sai check của phase cũ.
