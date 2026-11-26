# 0008 — Phụ đề (schema v3), cắt theo chữ, bỏ tiếng đệm

- Ngày: 2026-11-26
- Trạng thái: Đã làm theo `docs/captions-proposal.md`. Người dùng duyệt toàn bộ đề xuất trước khi làm ("phiên này tất cả làm theo đề xuất"). **Các điểm dưới đây chờ người dùng xác nhận lại.**

## Quyết định

1. **Phụ đề nằm trong timeline** (nguyên tắc 1 và 2): sửa được, hoàn tác được, agent dùng được, render ra đúng như đã duyệt. Transcript của asset chỉ là nguyên liệu để tạo phụ đề.
2. **Khác đề xuất ở một điểm:** phụ đề nằm ở trường riêng `timeline.captions`, không phải `tracks[kind="caption"]`. Lý do:
   - Item của track bắt buộc có `asset_id`, còn câu phụ đề thì không có asset.
   - Giữ riêng thì không phải sửa mọi operation về track để xử lý thêm một loại item, và không chiếm chỗ trong giới hạn 8 track.
   - Hành vi vẫn đúng như đề xuất: neo vào clip, ngắn lại khi bị cắt.
   - Nếu sau này cần nhiều track phụ đề (nhiều ngôn ngữ), sẽ đổi thành danh sách trong v4.
3. **Câu chỉ neo vào clip**, không có `start_ms` tuyệt đối: phụ đề luôn gắn với lời nói.
4. **Khi cắt giữa câu:** câu ngắn lại và bỏ những từ bị cắt (dựa vào `words`). Câu đã sửa tay (không còn `words`) thì chỉ ngắn lại, giữ nguyên chữ.
5. **Kiểu chữ ở cấp track**, chọn từ 3 mẫu có sẵn (trắng viền đen, nền hộp mờ, vàng viền đen), chỉnh thêm được cỡ chữ, vị trí, đậm.
6. **Font: Arial** có sẵn trên Windows, không thêm file nào vào repo. Tên font cấu hình được trong `style.font`. *(Chưa chốt: có nên đóng gói Be Vietnam Pro để máy nào render cũng giống nhau không.)*
7. **Kiểu mặc định:** chữ trắng viền đen ở dưới, cỡ 48 cho khung 1080p.
8. **Render:** sinh file ASS cho từng lượt render, dùng bộ lọc `ass` của FFmpeg (libass) sau khi đã ghép hình và b-roll. Render theo lô thì mỗi lô có file ASS riêng, thời gian tính từ đầu lô. `muted` = không in chữ.
9. **SRT** xuất theo một phiên bản: `GET /api/projects/{id}/captions.srt?version=N`.
10. **Tạo từ lời thoại** là một planner thuần (`plan_captions_from_transcript`), sinh `clear_captions` + nhiều `add_caption`, áp dụng một lượt thì thành một phiên bản. Quy tắc mặc định: tối đa 42 ký tự và 5 giây mỗi câu; ngắt khi nghỉ từ 600 ms, ở dấu câu, hoặc khi nguồn nhảy (chỗ đã cắt); câu ngắn được giữ tối thiểu 800 ms nếu còn chỗ.
11. **Cắt theo chữ:** chọn từ trong tab Lời thoại rồi gửi `cut_range`. **Bỏ tiếng đệm:** planner `plan_filler_cuts` (không có "à", "a", "ạ" trong danh sách mặc định, vì tiếng Việt thường dùng chúng như từ thật).
12. **Tự cắt khoảng lặng dùng thêm thời điểm từng từ** của transcript, khi đã có transcript.

## Kiểm chứng trên máy chính (2026-11-26, video thật 4,9 phút của kênh)

- Toàn bộ luồng chạy được: upload → chép lời (GPU, `vi`) → tự cắt khoảng lặng → tạo 84 câu phụ đề → render NVENC theo lô (2 lô).
  - Chữ tiếng Việt có dấu in đúng vào video ở cả hai lô.
  - SRT đúng theo thời gian của timeline.
- Trên giao diện đã thử: nhảy theo câu, sửa chữ, đổi kiểu, tách câu, hoàn tác, chọn chữ để cắt, xem trước bỏ tiếng đệm. Không có lỗi console.
- **Phát hiện 1:** tự cắt khoảng lặng chỉ dựa vào VAD đã **làm mất 49 từ**, phần lớn là từ đầu câu ("Xin", "Trứng", "Đây"…). Sau khi dùng thêm thời điểm từng từ: mất 0 từ, nhưng cắt bớt ít hơn (137 s thay vì 174 s).
- **Phát hiện 2:** Whisper (turbo) gần như **không ghi lại tiếng đệm** ("ừ", "ờ"). Trên video thử, "Bỏ tiếng đệm" không tìm thấy chỗ nào. Muốn cắt tiếng đệm thật sự thì cần một cách khác, ví dụ nhận diện tiếng đệm trực tiếp từ âm thanh (chưa làm).
