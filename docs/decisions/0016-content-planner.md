# 0016. Kế hoạch nội dung: trợ lý đề xuất, app dựng, chủ kênh đăng (mức B)

Ngày: 2026-11-29. Đề xuất: `docs/content-planner-proposal.md`. Người dùng duyệt mức B; làm G1 → G2 → G3; nhịp 1 video dài và 3–4 Short mỗi tuần.

## Quyết định

- **G1 — số liệu kênh** (không dùng LLM).
  - Quyền chỉ đọc `yt-analytics.readonly` được thêm vào lúc đăng nhập. Token cũ không có quyền này: trang YouTube nhắc "Kết nối lại".
  - Job `youtube_stats` (hàng đợi cpu) chạy mỗi ngày cho từng hồ sơ đã kết nối. Data API cho: mọi video, chế độ hiển thị, độ dài, lượt xem, thích, bình luận. Analytics API cho số liệu 28 ngày: theo video, theo ngày và theo nguồn người xem.
  - Lượt hiển thị và tỉ lệ nhấp vào ảnh thu nhỏ **không có trong API**, nên vẫn phải xem trong Studio.
  - Dữ liệu nằm ở bảng `youtube_videos` và `youtube_channel_stats` (migration 0010).
- **G2 — kế hoạch tuần.**
  - Bảng `plan_items` (migration 0011), mỗi dòng một trong ba loại: `short`, `video` (video dài tiếp theo) hoặc `improve` (gợi ý sửa video đã đăng).
  - Job `content_plan` gọi Claude Code của người dùng, khoá chặt như khung chat, đọc hồ sơ kênh và `docs/channel-growth.md`. Job chạy tối Chủ nhật từ 20:00 cho tuần sau (công tắc `planner_weekly` theo từng hồ sơ), hoặc khi bấm "Lên kế hoạch tuần".
  - Trợ lý có tool đọc thư viện, lời thoại, số liệu, bình luận, và tool `propose_*`.
  - Trợ lý **không** duyệt, dựng hay đăng được: API trả 403 khi `X-Actor: agent`.
  - App tự kiểm tra mỗi Short đề xuất: đúng một nguồn, dài 5–180 giây, không trùng đoạn, tối đa 3 Short từ một nguồn.
  - Khung giờ Short: Thứ Hai, Thứ Tư, Thứ Sáu 18:00 và Chủ nhật 10:00 (giờ máy).
- **G3 — dựng Short đã duyệt** bằng job `plan_build`, không dùng LLM (§4.5). Job gọi **đúng các endpoint REST** mà giao diện dùng (§4.2), chạy trong cùng tiến trình qua ASGI:
  1. tạo project nguồn (cả file) nếu Short lấy từ thư viện;
  2. tạo Short dọc;
  3. cắt khoảng lặng, tạo phụ đề (bỏ qua bước nào chưa có phân tích);
  4. render.
  
  Khi render xong, `advance` (worker cpu, mỗi 30 giây) tạo bản nháp đăng: tiêu đề, mô tả, thẻ của dòng kế hoạch; hẹn giờ ở chế độ Riêng tư để YouTube tự công khai.
- **Đăng** vẫn là cú bấm của chủ kênh (CLAUDE.md §12 không đổi):
  1. đánh dấu "Đã xem";
  2. bấm "Đăng các Short đã xem";
  3. xem bảng tóm tắt rồi bấm xác nhận.
  
  Mỗi bản nháp đi qua cùng hàm kiểm tra với nút Đăng thường (`approve_and_queue`). Endpoint chỉ nhận yêu cầu từ trang của app (header `X-EasyVideo`).

## Hệ quả

- Tab mới **Kế hoạch** (`/plan`). Trang YouTube có thêm mục **Số liệu**.
- Lên kế hoạch dùng hạn mức Claude Code (sonnet, effort medium, tối đa 25 phút). Lỗi hoặc hết hạn mức thì job báo lỗi và chủ kênh chạy lại. Dựng và đăng không cần Claude.
