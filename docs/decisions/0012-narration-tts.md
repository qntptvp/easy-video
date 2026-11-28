# 0012. Lời đọc: TTS OmniVoice chạy local, môi trường Python riêng

Ngày: 2026-11-28. Trạng thái: đã duyệt (người dùng chọn OmniVoice), N1, N2a, N2b xong.
Bối cảnh, phương án và số đo: `docs/narration-proposal.md`.

## Quyết định

- **Model:** gói `omnivoice` 0.2.1 (Apache-2.0) với `kjanh/KhanhTTS-OmniVoice` (bản tinh chỉnh tiếng Việt). Đổi model bằng `TTS_MODEL` trong `.env`, mặc định 32 bước (`TTS_STEPS`).
- **Môi trường riêng `tts/`** (uv project: torch cu128 + omnivoice). Backend không import torch. Worker `gpu` chạy `tts/narrate.py` như một tiến trình con (`app/media/tts.py`), đưa vào JSON, đọc tiến độ qua stdout, huỷ được. Chưa cài thì nút báo "chạy `cd tts; uv sync`"; phần còn lại vẫn chạy.
- **VRAM:** trước khi đọc, worker giải phóng model Whisper đang giữ (`unload_models`), vì Whisper (~1,6GB) + TTS (~4GB) sát giới hạn 6GB.
- **Không đổi schema timeline.**
  - Mỗi câu đọc là một asset WAV thường (ẩn khỏi thư viện, tên "Lời đọc: …").
  - Mỗi asset là một item **neo vào clip** trên track âm thanh "Lời đọc", nên đi theo khi cắt.
  - Cả lượt đọc là **một phiên bản**, một lần Ctrl+Z bỏ hết.
- **Thao tác:** `add_track` nhận `track_id`, `add_item` nhận `item_id` (tuỳ chọn, phải chưa dùng; lỗi `id_in_use`). Nhờ vậy một lô thao tác vừa tạo track vừa thêm item vào nó.
- **Bảng mới (migration 0006):**
  - `voices`: mẫu giọng 3–15 giây, cắt từ một đoạn timeline hoặc asset. Chữ của mẫu lấy từ bản chép lời.
  - `narration_lines`: câu nào đã đọc chữ gì, thành item nào, để biết câu "đọc cũ" (đã sửa chữ) hoặc "dài quá".
- **Câu dài hơn chỗ trống:** chỗ trống tính tới câu sau, tới item khác trên track, hoặc tới cuối mạch chính.
  - Tràn ≤ 15%: đọc lại với `duration` ép vừa (trừ 0,2 giây đệm của model).
  - Tràn nhiều hơn: không đặt, báo "dài quá" để rút gọn chữ.
  - Không tua nhanh file WAV.
- **Dùng lại:** cùng chữ (sau luật đọc), giọng, model và số bước thì cùng một asset, không đọc lại.
- **Luật đọc trong từ điển kênh:** `chữ ~> cách đọc` (ví dụ `sake ~> xa kê`). Chỉ đổi chữ đưa vào TTS, phụ đề giữ nguyên.
- **Đặt vào timeline:** đặt trên phiên bản **mới nhất** lúc đọc xong, vì người dùng có thể sửa trong lúc chờ. Câu bị sửa hoặc xoá trong lúc đọc thì bỏ qua (`skipped`). Gặp xung đột phiên bản thì thử lại 3 lần.

## Giao diện và trợ lý

- Menu `Tự động ▾` → "Đọc phụ đề (giọng đọc)…" mở thanh dưới thanh công cụ timeline. Thanh có:
  - chọn giọng (nhớ theo trình duyệt);
  - đọc "câu chưa đọc hoặc đã sửa" hoặc "tất cả phụ đề";
  - "Lưu giọng từ vùng đánh dấu" (I/O, 3–15 giây).
- Tab Phụ đề: mỗi câu có nhãn "đã đọc", "đọc cũ" hoặc "dài quá", và nút 🔊 để đọc riêng câu đó.
- Trợ lý: tool `list_voices`, `narrate_captions`, `get_narration`; hướng dẫn ở mục N2 trong `agent/CLAUDE.md`.

## Hệ quả

- Ổ đĩa cần thêm khoảng 8GB nếu cài TTS: môi trường 4,8GB và model 3,1GB.
- Nhạc nền chưa tự nhỏ xuống khi có lời đọc. Đó là việc N3, cần đổi schema (v7) và chờ người dùng quyết.
- Chỉ dùng giọng của chính chủ kênh hoặc người đã đồng ý (thẻ model cấm nhân bản giọng trái phép).
