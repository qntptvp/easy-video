# 0005 — Phân tích local: tìm lời nói/khoảng lặng, chuyển cảnh, tự cắt khoảng lặng

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt (người dùng: "ưu tiên dùng thư viện ổn định")

## Lựa chọn thư viện

| Việc | Chọn | Không chọn | Lý do |
|---|---|---|---|
| Lời nói / khoảng lặng | Silero VAD, model ONNX đóng gói sẵn trong **faster-whisper** (`faster_whisper.vad`) | gói `silero-vad` (kéo torch, ~127MB wheel); `silencedetect` của FFmpeg làm cách chính | Silero là VAD phổ biến nhất; faster-whisper vốn có trong kế hoạch (transcribe) nên không thêm phụ thuộc mới về lâu dài; không cần torch; model nằm trong gói, không tải lúc chạy. `silencedetect` đo độ to, không nhận ra giọng nói → sai khi có nhạc nền/tiếng ồn |
| Chuyển cảnh | bộ lọc `scene` của FFmpeg, chạy trên proxy | PySceneDetect (kéo OpenCV ~64MB) | FFmpeg đã là phụ thuộc chính; đủ cho việc đánh dấu chuyển cảnh |

Ghi chú: điểm `scene` của FFmpeg dựa chủ yếu vào độ sáng — hai cảnh cùng độ sáng nhưng khác màu có thể không được nhận ra. Đủ dùng để đánh dấu; nếu cần chính xác hơn, cân nhắc lại PySceneDetect.

Ghi chú: `import faster_whisper` nạp PyAV; trên Windows việc nạp DLL của PyAV gây một exception đã được xử lý bên trong, `faulthandler` (pytest bật mặc định) in ra `Windows fatal exception: access violation`. Vô hại: import thành công, worker chạy bình thường. Ta không dùng PyAV để giải mã — audio được giải mã bằng ffmpeg của hệ thống.

## Dữ liệu

- Bảng `asset_analyses` (asset_id, kind) — kết quả theo **thời gian nguồn** của asset, độc lập với timeline; một file phân tích một lần, dùng cho mọi project.
- `speech`: các đoạn lời nói `[start_ms, end_ms)`, giữ chi tiết (gộp khoảng nghỉ < 100 ms). Quy tắc cắt quyết định sau.
- `scenes`: các thời điểm bắt đầu cảnh mới.
- Job `analyze_asset` (hàng đợi `cpu`) tự chạy sau `ingest_asset`; chạy lại bằng `POST /api/assets/{id}/analyze`.

## Tự cắt khoảng lặng

- **Không phải operation mới.** Hàm thuần `app/operations/planners.py::plan_silence_cuts` biến timeline + dữ liệu lời nói + quy tắc (`min_silence_ms`, `padding_ms`) thành danh sách `cut_range` (thứ tự giảm dần), rồi áp dụng **một lượt = một version** qua `timeline_service.apply_ops`. Hoàn tác một bước; lịch sử ghi rõ từng đoạn cắt. Agent (giai đoạn 3) dùng đúng planner này.
- `padding_ms` chừa lại sát lời nói; mép clip không có lời nói bên đó thì không chừa.
- Clip nằm trọn trong một quãng nghỉ bị bỏ cả clip.
- Asset **không có luồng âm thanh**, hoặc có âm thanh nhưng **không có câu nói nào** (máy quay tắt mic → im lặng tuyệt đối, chỉ có nhạc, b-roll tiếng môi trường) thì **không bao giờ bị đụng** — đó không phải cảnh nói. (Phát hiện khi thử với file thật của người dùng: luồng AAC −91 dB suốt 10 s, 2026-11-26.)
- `POST /api/projects/{id}/timeline/silence-cut` có `dry_run` để xem trước; thiếu phân tích → 422 `analysis_missing`.

## Còn lại của giai đoạn 2

Transcribe (faster-whisper trên GPU) làm trên máy chính: chọn model vừa 6GB VRAM, cấu hình được. → Đã xong: `0007-transcription.md`.
