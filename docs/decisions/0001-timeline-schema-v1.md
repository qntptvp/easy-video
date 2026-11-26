# 0001 — Schema timeline v1

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt

## Quyết định

Áp dụng toàn bộ đề xuất trong `docs/timeline-schema.md`:

1. Thời gian là số nguyên mili-giây ở mọi nơi; làm tròn về frame khi render (làm tròn điểm cuối cộng dồn).
2. Một track chính nối tiếp (magnetic); vị trí clip suy ra từ thứ tự.
3. Clip chỉ có `id`, `asset_id`, `in_ms`, `out_ms`.
4. Ảnh chụp metadata asset nằm trong timeline; đường dẫn file chỉ ở DB.
5. Không chuyển dữ liệu từ `clipjs_project_state` của hệ cũ.
6. Phạm vi giai đoạn 1: `insert_clip`, `cut_range`, `split_clip`, `delete_clip`, `move_clip`, `trim_clip`, `set_output`.

## Lý do

Xem `docs/timeline-schema.md` mục 3.
