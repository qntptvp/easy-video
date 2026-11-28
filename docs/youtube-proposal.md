# Giai đoạn 4: YouTube (đăng video, lịch đăng, phụ đề, bình luận): để người dùng duyệt

> Trạng thái: **ĐÃ DUYỆT** (2026-11-29): httpx (A), Y1–Y3 làm theo đề xuất. **Y1–Y3 xong** — `docs/decisions/0014-youtube.md`. Project Google vẫn ở Testing (Publish cần trang chủ + chính sách quyền riêng tư). Y4: người dùng duyệt cho trợ lý **tự trả lời** theo `docs/youtube-comment-rules.md` (CLAUDE.md §12 đã đổi) — **xong**.
> Nguyên tắc liên quan: CLAUDE.md §12 ("Không tự động đăng, xóa, hay trả lời bình luận trên YouTube khi chưa có bước duyệt của người dùng"), §4.4 (việc nặng chạy trong worker), §4.7 (ghi log hành động của agent).

## 1. Mục tiêu

Từ một bản render trong app đưa thẳng lên kênh, không phải mở YouTube Studio cho những việc lặp lại:

| # | Việc | Ghi chú |
|---|---|---|
| Y1 | **Kết nối kênh** (đăng nhập Google một lần) | OAuth cho app desktop; token mã hoá trên máy |
| Y2 | **Đăng video** từ một bản render: tiêu đề, mô tả có chapter, thẻ, chế độ (riêng tư / không công khai / công khai), **hẹn giờ đăng** | Mặc định **riêng tư**. Đăng là một job chạy nền, tải lên tiếp được nếu bị ngắt |
| Y3 | **Phụ đề và ảnh thu nhỏ**: tải SRT của bản đó lên; ảnh thu nhỏ chọn từ một khung hình | Dùng lại xuất SRT và lấy khung hình đã có |
| Y4 | **Bình luận**: đọc bình luận mới của các video; trợ lý **soạn nháp** câu trả lời; người dùng sửa và tự bấm gửi từng câu | Không có nút "trả lời tất cả" |
| Y5 | **Trợ lý chuẩn bị bản đăng**: dùng tiêu đề, mô tả và chapter của A4 để điền sẵn form | Trợ lý chỉ tạo **bản nháp**, không có tool đăng |

Ngoài phạm vi (để sau): số liệu xem (YouTube Analytics), playlist, đăng Shorts riêng (một Short vẫn đăng như video thường, dạng dọc và dưới 3 phút thì YouTube tự xếp vào Shorts), xoá video.

## 2. Bước duyệt (bắt buộc)

- **Việc gì ra ngoài cũng cần người dùng bấm**: đăng video, đổi thông tin video đã đăng, tải phụ đề hoặc ảnh thu nhỏ, gửi trả lời bình luận. Trước khi bấm luôn có màn **"Xem lại"** tóm tắt đúng những gì sẽ gửi.
- **Trợ lý không có tool nào gửi lên YouTube.** Nó chỉ có `prepare_upload` (tạo hoặc sửa bản nháp đăng) và `draft_reply` (soạn nháp trả lời). Bản nháp hiện trong app để người dùng duyệt.
- **Không tự xoá** gì trên YouTube.
- Mọi lần gửi đều ghi log: ai bấm, lúc nào, gửi gì, YouTube trả về gì.

## 3. Người dùng chuẩn bị một lần (Google Cloud)

App không mang sẵn khoá của ai (CLAUDE.md §12). Người dùng tự tạo một project Google Cloud miễn phí cho riêng mình. Tôi sẽ viết hướng dẫn từng bước có hình trong `docs/youtube-setup.md`:

1. Vào https://console.cloud.google.com, tạo project, bật **YouTube Data API v3**.
2. **Màn hình đồng ý OAuth:** chọn loại External, thêm chính tài khoản Google của kênh vào danh sách người dùng.
3. **Credentials** → OAuth client ID loại **Desktop app** → tải file `client_secret_….json`, thả vào app ở trang **YouTube → Kết nối**. File được lưu trong `data/youtube/` (không commit, giống các file media).

**Lưu ý quan trọng về trạng thái "Testing":** theo tài liệu của Google, project có màn hình đồng ý loại External mà để ở trạng thái **Testing** thì refresh token **hết hạn sau 7 ngày**, nghĩa là cứ một tuần lại phải đăng nhập lại. Có 2 cách:
- **(a) Chuyển sang "In production"** mà không cần qua thẩm định của Google. Khi đăng nhập, Google sẽ hiện cảnh báo "app chưa được xác minh"; người dùng bấm tiếp vì đây là app của chính mình. Token không còn hết hạn sau 7 ngày. App chưa xác minh bị giới hạn 100 người dùng, không ảnh hưởng gì với một người.
- **(b) Giữ Testing** và đăng nhập lại mỗi tuần.

Đề xuất **(a)**. Trang Hệ thống sẽ hiện "YouTube: đã kết nối, kênh …" hoặc "cần đăng nhập lại", giống dòng Claude Code.

## 4. Kỹ thuật

### 4.1 Đăng nhập (OAuth cho app desktop)

Theo tài liệu "OAuth 2.0 for iOS & Desktop Apps" của Google:
- Dùng loopback redirect `http://127.0.0.1:<cổng ngẫu nhiên>` và luôn dùng PKCE (S256).
- App cài trên máy luôn được cấp refresh token.
- App desktop không xin thêm quyền dần được, nên phải xin đủ quyền ngay từ đầu.

**Quyền (scope):** chỉ xin `youtube.force-ssl`. Theo từng trang API, quyền này đủ cho đăng video, sửa thông tin video, tải phụ đề và trả lời bình luận (`captions.insert` và `comments.insert` *chỉ* nhận quyền này). Một quyền duy nhất, nên người dùng chỉ phải đồng ý một lần. Hai lệnh `thumbnails.set` và `comments.setModerationStatus` chưa kiểm tra quyền, sẽ kiểm tra ở bước Y1.

**Cất token:** refresh token được mã hoá bằng **Windows DPAPI**, gắn với tài khoản Windows của người dùng. Gọi qua `ctypes`, không thêm thư viện. Token nằm trong `data/youtube/token.bin`, không bao giờ ghi vào log, không gửi xuống trình duyệt.

### 4.2 Thư viện

| Cách | Ưu | Nhược |
|---|---|---|
| **(A) Chỉ dùng `httpx`** (đã có): tự gọi OAuth và vài endpoint REST (`videos.insert` dạng resumable, `videos.update`, `thumbnails.set`, `captions.insert`, `commentThreads.list`, `comments.insert`) | Không thêm phụ thuộc. Chủ động được việc tải lên tiếp và báo tiến độ | Tự viết khoảng vài trăm dòng |
| (B) `google-api-python-client` + `google-auth-oauthlib` | Có sẵn đăng nhập (`run_local_server`) và tải lên | Thêm vài gói lớn. Khó gắn tiến độ, khó huỷ và khó tải tiếp theo kiểu job của app |

Đề xuất **(A)**: phần API dùng ít, và job của app cần tự lưu "upload session URL" để tải tiếp sau khi máy tắt hoặc mạng rớt.

### 4.3 Hạn mức API (theo trang "Quota Calculator" của Google, đọc 2026-11-28)

- Mỗi project được **10.000 đơn vị mỗi ngày** cho các lệnh thường. Riêng **`videos.insert`** và **`search.list`** mỗi lệnh có phần riêng **100 lượt mỗi ngày**. Hạn mức đặt lại lúc nửa đêm giờ Thái Bình Dương.
- Chi phí mỗi lệnh: `videos.update` 50, `thumbnails.set` 50, `captions.insert` 400, `comments.insert` (trả lời) 50, `commentThreads.list` 1, `videos.list` 1.
- Ví dụ: một video đăng kèm ảnh thu nhỏ và phụ đề tốn 50 + 400 = 450 đơn vị cộng 1 lượt đăng. Ngoài ra còn đủ cho khoảng 190 câu trả lời bình luận mỗi ngày. Rất dư cho một kênh.
- *Lưu ý:* nhiều bài viết cũ nói `videos.insert` tốn 1.600 đơn vị. Trang hiện hành ghi khác, nên sẽ kiểm tra lại khi làm.

### 4.4 Đăng video (job `youtube_upload`, hàng đợi `cpu`)

- **Đầu vào:** một bản render đã xong (file MP4 trong `data/renders/`) và một **bản nháp đăng**: tiêu đề, mô tả, thẻ, danh mục, ngôn ngữ `vi`, chế độ, giờ hẹn, "dành cho trẻ em", "nội dung tổng hợp".
- **Tải lên kiểu resumable:**
  - Lưu session URL vào job. Chạy lại thì hỏi YouTube đã nhận tới byte nào rồi tải tiếp.
  - Báo tiến độ qua SSE như job render.
  - File tối đa 256GB theo tài liệu.
- **Hẹn giờ:** theo tài liệu, có `status.publishAt` thì `privacyStatus` phải là `private`, và video chưa từng được công khai.
- **Chế độ mặc định là riêng tư.** Tài liệu ghi: không chỉ định thì video mặc định là **công khai**. Vì vậy app luôn gửi chế độ một cách tường minh.
- **"Nội dung tổng hợp"** (`status.containsSyntheticMedia`): khai báo nội dung bị chỉnh sửa hoặc tổng hợp trông như thật.
  - Nếu timeline có track **Lời đọc** dùng giọng nhân bản, form sẽ **hỏi** người dùng có muốn đánh dấu không, và gợi ý nên đánh dấu.
  - Người dùng tự quyết. Quy định cụ thể của YouTube sẽ xem lại lúc làm.
- **Sau khi đăng:** lưu `video_id` và link. Có tuỳ chọn tải phụ đề SRT (`captions.insert`, ngôn ngữ `vi`) và ảnh thu nhỏ.
  - Trang `captions.insert` không ghi rõ định dạng SRT. Sẽ thử bằng một video riêng tư ở bước Y2 trước khi bật tính năng này.
- **Kiểm chứng trước khi tin:** trang `videos.insert` hiện ghi "Videos uploaded from unverified API projects are not restricted to private viewing mode". Bước Y1 sẽ đăng thử một video **riêng tư** ngắn, rồi kiểm tra chế độ thật trên YouTube Studio.

### 4.5 Bình luận

- Job `youtube_sync_comments`, bấm tay hoặc 30 phút một lần khi app đang mở, dùng `commentThreads.list` (1 đơn vị). Bình luận lưu vào DB để đọc khi không có mạng.
- Trang **YouTube → Bình luận** hiện bình luận chưa trả lời theo từng video.
  - Bấm **"Nhờ trợ lý soạn"** thì trợ lý (khung chat hiện có) gọi `draft_reply` cho các bình luận đang chọn, theo giọng của kênh và dựa vào nội dung video.
  - Người dùng sửa, rồi bấm **Gửi** từng câu (`comments.insert`, 50 đơn vị).
- Không tự gửi, không tự ẩn hay xoá bình luận.

### 4.6 Dữ liệu (migration mới)

| Bảng | Nội dung |
|---|---|
| `youtube_account` | Kênh đã kết nối: id kênh, tên kênh. Token nằm trong file đã mã hoá, không nằm trong DB |
| `youtube_uploads` | project, phiên bản, render job, bản nháp (JSON), trạng thái (`draft` / `queued` / `uploading` / `uploaded` / `failed`), `video_id`, giờ hẹn, lỗi, ai duyệt và lúc nào |
| `youtube_comments` | comment id, video id, tác giả, nội dung, thời gian, đã trả lời chưa, bản nháp trả lời, ai soạn (người hay trợ lý) |

Không đổi schema timeline.

## 5. Giao diện

- Thêm tab **YouTube** ở trang ngoài, cạnh Project, Hệ thống, Trợ lý. Tab gồm:
  - **Kết nối**: thả file client secret, đăng nhập, xem kênh đang kết nối, ngắt kết nối;
  - danh sách **video đã đăng** từ app, kèm trạng thái và link;
  - **Bình luận**.
- **Trong editor**, menu **Xuất video**: mỗi bản render đã xong có thêm nút **"Đăng lên YouTube…"**. Nút mở form bản nháp:
  - tiêu đề, mô tả, chapter, thẻ;
  - chế độ, giờ hẹn;
  - "dành cho trẻ em": bắt buộc chọn, không có mặc định;
  - "nội dung tổng hợp";
  - tuỳ chọn kèm SRT và ảnh thu nhỏ.

  Form có nút **"Nhờ trợ lý điền"** (dùng A4). Bấm **Xem lại** rồi **Đăng** mới gửi.
- Chapter trong mô tả lấy theo **đúng phiên bản đã render**. Nếu timeline đã sửa sau khi render, form sẽ cảnh báo.

## 6. Thứ tự làm

| Bước | Nội dung | Cần người dùng |
|---|---|---|
| Y1 | Hướng dẫn tạo project Google, đăng nhập (PKCE, loopback), token mã hoá DPAPI, dòng YouTube ở trang Hệ thống; **đăng thử một video riêng tư** bằng script để kiểm chứng hạn mức và chế độ riêng tư | Tạo project Google Cloud theo hướng dẫn, đăng nhập |
| Y2 | Job `youtube_upload` (tải tiếp được, báo tiến độ), form bản nháp, xem lại, đăng; hẹn giờ; phụ đề SRT và ảnh thu nhỏ (sau khi thử SRT) | Đăng thật một video |
| Y3 | Trợ lý: `prepare_upload` (điền bản nháp từ A4) | Thử |
| Y4 | Bình luận: đồng bộ, trang đọc, trợ lý soạn nháp, gửi từng câu | Thử trả lời vài bình luận thật |

## 7. Cần bạn quyết

1. Duyệt hướng chung, phạm vi Y1–Y4, và nguyên tắc "trợ lý chỉ soạn nháp, bạn bấm gửi"?
2. Thư viện: **(A) chỉ dùng httpx** (đề xuất) hay (B) thư viện của Google?
3. Google project: **(a) chuyển "In production"** (đề xuất: không phải đăng nhập lại mỗi tuần, nhưng thấy cảnh báo "chưa xác minh" một lần khi đăng nhập) hay (b) giữ Testing?
4. Có làm bình luận (Y4) trong giai đoạn này không, hay chỉ đăng video trước (Y1–Y3)?

## Nguồn (đọc 2026-11-28)

- Quota: https://developers.google.com/youtube/v3/determine_quota_cost
- videos.insert: https://developers.google.com/youtube/v3/docs/videos/insert
- videos.update (publishAt, containsSyntheticMedia): https://developers.google.com/youtube/v3/docs/videos/update
- captions.insert: https://developers.google.com/youtube/v3/docs/captions/insert
- comments.insert: https://developers.google.com/youtube/v3/docs/comments/insert
- OAuth cho app desktop: https://developers.google.com/identity/protocols/oauth2/native-app
- Refresh token hết hạn (Testing 7 ngày): https://developers.google.com/identity/protocols/oauth2#expiration
