# Giao diện Google Flow (đã kiểm ngày 18/12/2026)
- Tắt "Tác nhân Flow" để tạo trực tiếp.
- Cài đặt nằm sau nút "Điều kiện kích hoạt cài đặt": Hình ảnh/Video, 16:9, model, 720p, 8s, x1–x4.
- Ô thành phần là danh sách ảo: luôn dùng "Tìm kiếm thành phần". Chip đã gắn là nút tên đúng bằng "Thành phần" (exact); "Xoá câu lệnh" xoá prompt.
- Lưới xếp mới nhất ở trên. Video tải bằng `src` bỏ phần sau `=` cộng `=mm,22,18,15` (1280x720, 24 fps, 8 s).
- Nhãn đổi: dùng MCP `flow_inspect_ui` hoặc chụp màn hình rồi sửa hằng số trong `scripts/flow_gen.py`.
