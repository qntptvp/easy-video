# 0002 — Phiên bản timeline và hoàn tác

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt

## Quyết định

- Mỗi lần áp dụng thao tác tạo một hàng `timeline_versions` chứa snapshot đầy đủ; không bao giờ sửa/xoá hàng cũ khi chỉnh sửa.
- `projects.head_version` là con trỏ. Undo = về `parent_version`; redo = về con mới nhất của head.
- API nhận một danh sách operation, áp dụng nguyên tử, tạo một version. Bắt buộc `base_version`; lệch head → 409.
- Một operation không thay đổi gì là lỗi `no_op`.

## Hệ quả

- Lịch sử sống ở backend, người và agent dùng chung.
- Sau undo rồi sửa tiếp, nhánh cũ vẫn trong DB nhưng không redo tới được.
