# 0014. YouTube: đăng video có bước duyệt; bình luận tự trả lời theo bộ quy tắc

Ngày: 2026-11-29. Trạng thái: Y1–Y4 xong. Y4 (tự trả lời bình luận) được người dùng duyệt, kèm đổi CLAUDE.md §12.
Đề xuất: `docs/youtube-proposal.md`. Cài đặt: `docs/youtube-setup.md`.

## Quyết định

- **Không thêm thư viện:** chỉ dùng `httpx`.
  - Đăng nhập OAuth kiểu app desktop: loopback `127.0.0.1:<cổng ngẫu nhiên>`, PKCE S256 (`app/youtube/auth.py`).
  - Các lệnh REST nằm trong `app/youtube/client.py`.
- **Một quyền duy nhất:** `youtube.force-ssl`.
- **Token:** chỉ giữ refresh token, mã hoá bằng Windows DPAPI qua `ctypes` (`app/youtube/secure.py`). Access token chỉ nằm trong bộ nhớ. Không bao giờ ghi log, không gửi xuống trình duyệt.
- **Bước duyệt** (`docs/youtube-proposal.md` §2):
  - Bản đăng là **bản nháp** (`youtube_uploads`, migration 0007) cho đúng một bản render.
  - `POST /api/youtube/uploads/{id}/publish` cần đủ 3 điều kiện: `confirm: true`, Origin hợp lệ, header `X-EasyVideo: youtube`.
  - Bản nháp lúc được duyệt chép sang cột `approved`, kèm `approved_at`. Job chỉ gửi đúng bản đã duyệt. Sau khi duyệt thì bản nháp bị khoá, không sửa được nữa.
- **Trợ lý:** chỉ có tool `prepare_upload`, điền bản nháp của bản render mới nhất. **Không có tool nào gửi lên YouTube.** Bản nháp ghi rõ người soạn (`drafted_by` là `agent`).
- **Job `youtube_upload`** (hàng đợi `cpu`):
  - tải lên kiểu resumable, lưu session URL vào DB, nên chạy lại thì tải tiếp;
  - chế độ riêng tư, công khai luôn ghi rõ (YouTube mặc định là **công khai**);
  - có hẹn giờ thì gửi `publishAt` và chế độ riêng tư;
  - `containsSyntheticMedia` theo lựa chọn của người dùng. 2026-12-07 (chủ kênh quyết): bản nháp mới **luôn bắt đầu ở "không"**, kể cả khi hồ sơ kênh có giá trị mặc định khác. Trợ lý không bật hay tắt được ô này: app giữ nguyên giá trị khi bản nháp được sửa với `X-Actor: agent`. Khung đăng ghi rõ quy định của YouTube: chỉ khai khi hình hoặc tiếng trông như thật mà được AI tạo hoặc sửa; chữ do AI viết thì không phải khai. Với project có track Lời đọc, khung đăng chỉ nhắc, chủ kênh tự quyết. Cùng ngày đã gỡ cờ này cho hai video tự quay bị tick nhầm (`c-199xQTw7k`, `ZAsbeYIV2Yg`) bằng `videos.update`; lưu ý là API không trả lại trường này khi đọc video, nên phải xem kết quả trong Studio.
  - Phụ đề SRT và ảnh thu nhỏ là phần làm thêm: hỏng thì chỉ ghi cảnh báo, video vẫn giữ.
- **App không xoá gì trên YouTube.** Xoá bản nháp chỉ xoá trong app.

## Đã kiểm chứng (2026-11-29, kênh thật, video riêng tư)

- Video tải lên ở đúng chế độ riêng tư. Trang của Google ghi đúng: video từ project chưa xác minh không bị khoá ở riêng tư.
- `captions.insert` nhận SRT.
- `thumbnails.set` trả 403 khi kênh chưa xác minh số điện thoại.
- OAuth ở trạng thái Testing thì token hết hạn sau 7 ngày. Muốn Publish thì cần trang chủ và chính sách quyền riêng tư trên tên miền mình sở hữu, nên tạm giữ Testing.
  - 2026-12-07: khi Google trả `invalid_grant`, app ghi `data/youtube/<hồ sơ>/expired.json`. Từ đó hồ sơ được coi là chưa kết nối: các job theo lịch không chạy nữa, `GET /api/youtube/alerts` liệt kê hồ sơ đó để menu bên trái hiện chấm đỏ, và `/status` cùng `/stats` trả kèm thời điểm hết hạn. Lần đăng nhập sau sẽ xoá file này. Trước khi có thay đổi này, app âm thầm thử lại suốt một ngày (6 lần đọc số liệu, 40 lần kiểm tra bình luận), trong khi trợ lý và chủ kênh vẫn thấy số cũ.
  - Cùng ngày: `channels.statistics` (1 đơn vị quota) cho tổng số người đăng ký, lượt xem và số video lúc đọc, đúng như YouTube Studio hiện. Lưu ở `youtube_channel_stats.channel` (migration 0014).

## Giao diện

- Editor → **Xuất video** → mỗi bản render đã xong có nút **"Đăng lên YouTube…"**, mở hộp thoại 2 bước:
  - **bước 1, sửa:** tiêu đề, mô tả có chapter, thẻ, chế độ, giờ hẹn; "dành cho trẻ em" bắt buộc chọn; nội dung tổng hợp; phụ đề; khung hình làm ảnh thu nhỏ.
  - **bước 2, Xem lại:** tóm tắt những gì sẽ gửi, rồi bấm **Đăng lên YouTube**.
- Trang ngoài có thêm tab **YouTube** (`/youtube`): kết nối hoặc ngắt kết nối kênh, danh sách video đã đăng từ app, kèm link xem và link mở YouTube Studio.

## Bình luận (Y4)

- **Quy tắc trả lời** nằm trong `docs/youtube-comment-rules.md`. Job đọc mục 1–4 mỗi lần chạy, nên người dùng sửa file này là đổi cách trợ lý trả lời.
- **Giới hạn do app tự áp dụng** (`app/youtube/comments.py`, không phụ thuộc trợ lý):
  - công tắc "Tự trả lời", mặc định tắt, chỉ người dùng bật được từ app;
  - tối đa 30 câu tự trả lời mỗi ngày;
  - chỉ bình luận không cũ hơn 14 ngày;
  - mỗi luồng chỉ trả lời một lần;
  - không có link, email hay số điện thoại;
  - tối đa 500 ký tự.
- Câu nào bị chặn thì tự sang **hàng chờ** cho người dùng, kèm bản nháp.
- **Job `youtube_comments`** (hàng đợi `cpu`):
  - `commentThreads.list` theo cả kênh (1 đơn vị mỗi trang); bình luận người dùng đã trả lời trong Studio được đánh dấu;
  - nếu công tắc bật thì chạy Claude Code của người dùng (`app.agent.chat`, `sonnet`, mức suy nghĩ `low`) với bộ quy tắc. Trợ lý chỉ có các tool của app: `list_new_comments`, `get_video_context`, `reply_comment`, `queue_for_owner`;
  - worker CPU tự xếp một lượt mỗi 30 phút khi công tắc bật;
  - hết hạn mức hay mất mạng thì bình luận giữ trạng thái "new", chờ lượt sau.
- `get_video_context` trả về tiêu đề, mô tả, và với video làm từ app thì có cả lời thoại kèm mốc thời gian của đúng phiên bản đã đăng. Đây là căn cứ duy nhất trợ lý được dùng để trả lời.
- **Trang YouTube** có các phần: công tắc, số câu hôm nay, "Chờ bạn" (sửa nháp, Gửi, Bỏ qua), "Mới", "Trợ lý đã trả lời" (kèm căn cứ).
- Đã gọi thật `commentThreads.list` trên kênh (0 bình luận, vì kênh mới). Lần trả lời thật đầu tiên sẽ diễn ra khi kênh có bình luận.
