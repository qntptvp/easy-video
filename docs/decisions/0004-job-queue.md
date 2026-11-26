# 0004 — Hàng đợi job trên Postgres

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt

## Quyết định

- Bảng `jobs`; worker lấy việc bằng `SELECT ... FOR UPDATE SKIP LOCKED` (chạy được từ Postgres 9.5, nên dùng được cả PG12 trên máy dev hiện tại lẫn PG17 trong Docker).
- Hai hàng đợi: `cpu` (ingest/proxy) và `gpu` (render). Worker `gpu` giữ một advisory lock suốt đời tiến trình, nên không thể có hai worker gpu cùng chạy.
- Worker cập nhật `heartbeat_at`; job `running` mất heartbeat quá hạn được đưa lại hàng đợi (nếu còn lượt) — vì vậy mọi handler phải chạy lại được an toàn: ghi ra file `.part` rồi đổi tên.
- Huỷ: job `queued` chuyển ngay sang `cancelled`; job `running` được đánh dấu `cancel_requested`, worker kill ffmpeg và chuyển sang `cancelled`.
- Tiến độ đẩy về giao diện qua SSE (`GET /api/jobs/events`); SSE đọc DB định kỳ, không dùng LISTEN/NOTIFY cho đơn giản.
- UUID sinh trong code Python (không dùng `gen_random_uuid()` vì PG12 không có sẵn).

## Render

- Mỗi clip là một input riêng `-ss/-t` (seek nhanh, không phải đệm cả file), ghép bằng `concat` trong một `filter_complex` ghi ra file (`-/filter_complex`, cần FFmpeg ≥ 7, tránh giới hạn độ dài dòng lệnh Windows).
- Giới hạn đã biết: số clip rất lớn (hàng trăm, ví dụ sau khi tự cắt khoảng lặng ở giai đoạn 2) làm ffmpeg mở hàng trăm decoder cùng lúc. Khi đó cần chuyển sang render theo lô rồi nối — xử lý ở giai đoạn 2.
