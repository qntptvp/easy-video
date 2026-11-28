# 0014. YouTube: đăng video có bước duyệt, trợ lý chỉ soạn nháp

Ngày: 2026-11-29. Trạng thái: Y1–Y3 xong; Y4 (bình luận) chờ người dùng quyết.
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
  - `containsSyntheticMedia` theo lựa chọn của người dùng. Form sẽ gợi ý nếu project có track Lời đọc.
  - Phụ đề SRT và ảnh thu nhỏ là phần làm thêm: hỏng thì chỉ ghi cảnh báo, video vẫn giữ.
- **App không xoá gì trên YouTube.** Xoá bản nháp chỉ xoá trong app.

## Đã kiểm chứng (2026-11-29, kênh thật, video riêng tư)

- Video tải lên ở đúng chế độ riêng tư. Trang của Google ghi đúng: video từ project chưa xác minh không bị khoá ở riêng tư.
- `captions.insert` nhận SRT.
- `thumbnails.set` trả 403 khi kênh chưa xác minh số điện thoại.
- OAuth ở trạng thái Testing thì token hết hạn sau 7 ngày. Muốn Publish thì cần trang chủ và chính sách quyền riêng tư trên tên miền mình sở hữu, nên tạm giữ Testing.

## Giao diện

- Editor → **Xuất video** → mỗi bản render đã xong có nút **"Đăng lên YouTube…"**, mở hộp thoại 2 bước:
  - **bước 1, sửa:** tiêu đề, mô tả có chapter, thẻ, chế độ, giờ hẹn; "dành cho trẻ em" bắt buộc chọn; nội dung tổng hợp; phụ đề; khung hình làm ảnh thu nhỏ.
  - **bước 2, Xem lại:** tóm tắt những gì sẽ gửi, rồi bấm **Đăng lên YouTube**.
- Trang ngoài có thêm tab **YouTube** (`/youtube`): kết nối hoặc ngắt kết nối kênh, danh sách video đã đăng từ app, kèm link xem và link mở YouTube Studio.
