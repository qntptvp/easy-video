# Kết nối YouTube (làm một lần)

App đăng video lên kênh bằng một project Google Cloud **của chính bạn**. App không mang sẵn khoá của ai. Đã làm cho máy chính ngày 2026-11-29: project `easy-video-516117`, kênh "Quy Nguyen Trong".

## 1. Project Google Cloud

1. https://console.cloud.google.com/projectcreate: tạo project (ví dụ `easy-video`). Lần đầu dùng Google Cloud sẽ phải đồng ý điều khoản. **Không** cần bấm "Start free trial" hay thêm thẻ.
2. Bật **YouTube Data API v3**: https://console.cloud.google.com/apis/library/youtube.googleapis.com
3. **Google Auth Platform → Get started**:
   - App name `easy-video`, User support email: email của bạn;
   - Audience **External**;
   - Contact email: email của bạn;
   - tick đồng ý "Google API Services: User Data Policy" → Create.
4. **Audience → Test users → Add users**: thêm chính tài khoản Google sở hữu kênh, rồi **Save**.
5. **Clients → Create client** → loại **Desktop app** → Create → **Download JSON**. Google chỉ cho tải file này một lần, lúc vừa tạo client.

## 2. Đưa vào app

- Trang **YouTube** (http://localhost:3000/youtube) → chọn file `client_secret_….json`. App lưu nó thành `data/youtube/client_secret.json`. Thư mục `data/` không bao giờ được commit.
- Bấm **Kết nối kênh**: một tab Google mở ra.
  1. Chọn tài khoản của kênh.
  2. Gặp "Google chưa xác minh ứng dụng này" thì bấm **Tiếp tục**: đây là app của chính bạn, đang ở chế độ thử nghiệm.
  3. Cho phép quyền YouTube.
  4. Tab đó báo "Đã kết nối" là xong.
- Token được mã hoá bằng **Windows DPAPI**, chỉ tài khoản Windows này mở được (`data/youtube/<id hồ sơ>/token.bin`: mỗi hồ sơ kênh một token; `client_secret.json` dùng chung ở `data/youtube/`). Chuyển sang máy khác thì phải bấm Kết nối lại. Chép file `client_secret.json` sang máy mới là đủ, không cần làm lại bước 1.

## 3. Giới hạn cần biết (kiểm tra 2026-11-29)

- **Đăng nhập lại mỗi 7 ngày:** app đang ở trạng thái **Testing**, nên Google cho token hết hạn sau 7 ngày. Khi hết hạn (lần đầu là ngày 6/12/2026), mục YouTube ở menu bên trái có **chấm đỏ** và trang YouTube ghi lúc hết hạn. Bấm Kết nối kênh là xong.
  - Trong lúc hết hạn, app **dừng** đọc số liệu và tự trả lời bình luận, không thử lại mỗi vài giờ. Trợ lý gặp số cũ thì nhắc bạn kết nối lại.
  - Muốn bỏ giới hạn này thì phải **Publish app** (Audience → Publish app).
  - Google yêu cầu app có **trang chủ** và **chính sách quyền riêng tư** công khai trên một tên miền bạn sở hữu (mục Branding). Hiện chưa có, nên vẫn để Testing.
- **Ảnh thu nhỏ tự chọn:** kênh phải **xác minh số điện thoại** (youtube.com/verify). Chưa xác minh thì lần đăng vẫn thành công, nhưng phần ảnh thu nhỏ được ghi thành cảnh báo. Đã thử thật: YouTube trả lỗi 403.
  - Trang YouTube hiện "chưa xác minh" khi `longUploadsStatus` của kênh khác `allowed`. Ngày 2026-11-29 kênh đang ở trạng thái `eligible`: đủ điều kiện nhưng chưa xác minh.
  - Xác minh xong (bạn tự làm; YouTube có thể mất tới 24 giờ) thì bấm **Kiểm tra lại**. Với video đã đăng có cảnh báo ảnh thu nhỏ, bấm **Đặt ảnh thu nhỏ**, không phải đăng lại video.
- **Video dài hơn 15 phút:** cũng cần kênh đã xác minh. Form đăng sẽ cảnh báo trước.
- **Hạn mức:** mỗi ngày 100 lượt đăng video; phụ đề tốn 400 đơn vị trên 10.000 đơn vị mỗi ngày.

## 4. Đã thử thật (2026-11-29)

Một video riêng tư dài 6 giây (`QYlEJUO8ORY`, tiêu đề "easy-video - thử tải lên (riêng tư, xoá được)"):
- YouTube báo `privacyStatus: private`, `selfDeclaredMadeForKids: false`;
- **phụ đề SRT tiếng Việt được nhận**;
- ảnh thu nhỏ bị từ chối vì kênh chưa xác minh (xem trên).

App không xoá gì trên YouTube. Muốn xoá video thử thì xoá trong YouTube Studio.
