# 0003 — Tạo proxy ngay ở giai đoạn 1

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt

## Bối cảnh

CLAUDE.md xếp "tạo proxy" vào module `analysis`, nhưng giai đoạn 1 đã cần xem trước video trong trình duyệt; file HEVC/MKV/4K thường không phát được trong `<video>`.

## Quyết định

Khi nhập video, một job `ingest_asset` (hàng đợi `cpu`) chạy ffprobe và tạo proxy H.264 720p, GOP ngắn, `+faststart`. Preview dùng proxy; render luôn dùng file gốc.
