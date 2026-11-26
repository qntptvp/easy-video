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
- Timeline dài (> 40 clip, ví dụ sau khi tự cắt khoảng lặng): render theo lô 40 clip liên tiếp ra file trung gian MOV (H.264 + PCM), rồi nối bằng concat demuxer — video copy, audio encode AAC **một lần** (không có khoảng hụt AAC ở chỗ nối). Ranh giới frame/mẫu âm thanh vẫn tính trên toàn timeline nên độ dài khớp tuyệt đối với render một lượt. Lô xong được giữ lại khi job lỗi và dùng lại khi chạy lại; xoá khi thành công hoặc bị huỷ. Lô của NVENC và x264 không bao giờ trộn với nhau.
- Đã đo (2026-11-26, laptop RTX A500): 300 clip từ nguồn 1080p → 8 lô, 3600 frame, audio đúng 120,000 s, 83 giây với NVENC.
