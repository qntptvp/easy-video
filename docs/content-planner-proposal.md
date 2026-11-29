# Trợ lý lên kế hoạch nội dung (Short và video tiếp theo): để người dùng duyệt

> Trạng thái: **ĐÃ DUYỆT mức B và ĐÃ LÀM G1–G3** (2026-11-29). Người dùng duyệt: mức B, làm G1 trước rồi G2, G3; nhịp 1 video dài và 3–4 Short mỗi tuần; YouTube Analytics API đã bật trong project `easy-video-516117`. Quyết định: `docs/decisions/0016-content-planner.md`. G4 (tự đăng) không làm.
> Yêu cầu của chủ kênh: "app có job cho trợ lý tự tìm trong thư viện và lên kế hoạch cho đăng short lên youtube và gợi ý cho video tiếp theo… cho agent tự tìm video, biên tập và đăng lên youtube?"
> Chiến lược trợ lý làm theo: `docs/channel-growth.md`.

## 1. Đụng tới quy tắc nào

- **CLAUDE.md §12:** "Không tự động đăng hay xóa gì trên YouTube khi chưa có bước duyệt của người dùng." Muốn trợ lý **tự đăng** thì phải sửa dòng này, giống như đã làm cho tự trả lời bình luận (Y4). Đề xuất có 3 mức (mục 4); chỉ mức C cần sửa §12.
- **§4.2 (không có tính năng chỉ agent làm được):** mọi việc trợ lý làm (tìm đoạn, tạo Short, render, soạn nháp, hẹn lịch) đều có nút tương ứng trên giao diện. Kế hoạch cũng sửa được bằng tay.
- **§4.6 (hết hạn mức):** job kế hoạch dùng hạn mức Claude Code của bạn. Hết hạn mức thì job chuyển sang `waiting_quota`; phần còn lại của app vẫn chạy.
- **"Tự tìm video"** nghĩa là tìm trong **thư viện của app** (video bạn tự quay và nhập vào). Trợ lý không tải video từ Internet: đó là việc vi phạm bản quyền, và cũng là loại nội dung YouTube hạn chế.

## 2. Job `content_plan` (hàng đợi `cpu`, mỗi hồ sơ một job)

Chạy hằng tuần (ngày giờ tuỳ chọn) hoặc khi bấm "Lên kế hoạch tuần" ở tab mới **Kế hoạch**. Trợ lý là Claude Code của bạn, khoá chặt như job bình luận, đọc hồ sơ kênh và `docs/channel-growth.md`.

**Đầu vào trợ lý được xem**

| Nguồn | Có gì | Có sẵn chưa |
|---|---|---|
| Thư viện | File, lời thoại có mốc, chuyển cảnh, khung hình, video nào đã dùng ở project nào | Có (tool `get_transcript`, `get_scenes`, `get_frames`); cần thêm `search_library` để tìm trên toàn thư viện |
| Project và các lần đăng | Đã đăng gì, lúc nào, Short nào cắt từ đâu | Một phần; cần thêm `list_uploads` |
| Bình luận | Câu hỏi lặp lại | Có (Y4) |
| Số liệu kênh | Lượt xem, tỉ lệ nhấp, thời lượng xem, nguồn xem theo video | **Chưa**: bước G1 |

**Đầu ra: một kế hoạch tuần** (bảng mới `plan_items`, mỗi dòng một việc)

- **Short đề xuất:**
  - file hoặc project nguồn, đoạn `từ–đến`, lý do chọn (dẫn câu thoại hoặc mốc làm căn cứ);
  - tiêu đề và mô tả nháp;
  - giờ đăng đề xuất theo nhịp ở chiến lược §3.
- **Video tiếp theo đề xuất:** đề tài, tiêu đề dự kiến, lý do (bình luận nào, video nào đang tốt), cảnh cần quay.
- **Sửa video đã đăng:** ví dụ "tỉ lệ nhấp 1,8%: thử đổi ảnh thu nhỏ sang khung 02:14". Chỉ gợi ý; đổi trên YouTube vẫn do bạn bấm.

Trạng thái mỗi dòng: `proposed` → `approved` / `rejected` → `built` (đã tạo project, render, bản nháp đăng) → `scheduled` / `published`.

## 3. Các bước làm

| Bước | Nội dung |
|---|---|
| **G1** | **Số liệu kênh.** YouTube Analytics API (quyền chỉ đọc `yt-analytics.readonly`): bạn bật API này trong project Google Cloud `easy-video-516117` và bấm Kết nối lại một lần. Job hằng ngày lưu số liệu theo video. Trang YouTube hiện lượt xem, tỉ lệ nhấp, thời lượng xem. Không cần LLM. |
| **G2** | **Kế hoạch tuần.** Tool mới `search_library`, `list_uploads`, `get_channel_stats`, `propose_plan_item`. Job `content_plan` và tab **Kế hoạch**: bảng các đề xuất, nút Duyệt / Bỏ / Sửa từng dòng, "Duyệt cả tuần". Trợ lý chỉ ghi đề xuất. |
| **G3** | **Dựng việc đã duyệt.** Với Short đã duyệt, trợ lý làm đúng các bước bạn vẫn bấm: tạo Short (`create_short`), cắt khoảng lặng và tiếng đệm, tạo và in phụ đề, render (tool mới `render`, giống nút Xuất video), soạn bản nháp đăng có hẹn giờ (`prepare_upload`). Kết quả là bản nháp chờ bạn xem lại và bấm Đăng, như hiện nay. |
| **G4** | **Tự đăng** (chỉ khi chọn mức C ở mục 4). |

G1 có ích kể cả khi không dùng trợ lý, nên làm trước.

## 4. Trợ lý được tự đi xa tới đâu (cần bạn chọn)

| Mức | Trợ lý làm | Bạn làm | Sửa §12 |
|---|---|---|---|
| **A. Gợi ý** | G1 + G2: lên kế hoạch | Tự dựng và đăng | Không |
| **B. Dựng sẵn** (đề xuất) | G1–G3: kế hoạch và dựng sẵn bản nháp có hẹn giờ | Duyệt kế hoạch, rồi xem nhanh từng bản nháp và bấm Đăng (có "Đăng tất cả đã xem") | Không |
| **C. Tự đăng Short** | G1–G4: dựng xong thì tự đăng theo lịch | Duyệt kế hoạch; muốn chặn thì bấm Huỷ trước giờ đăng | **Có** |

Nếu chọn C, đề xuất các giới hạn do **app** áp dụng (như Y4, không phụ thuộc trợ lý):
- chỉ **Short**, cắt từ video trong thư viện của bạn, nằm trong kế hoạch **đã duyệt**;
- tối đa **1 Short mỗi ngày**, mỗi hồ sơ;
- công tắc "Tự đăng" mặc định **tắt**, theo từng hồ sơ;
- mỗi bản nháp phải chờ **ít nhất 12 giờ** trước giờ đăng, để bạn kịp xem và huỷ ("duyệt im lặng");
- không đổi hay xoá video đã đăng;
- không dùng giọng đọc AI khi chưa đánh dấu "nội dung tổng hợp";
- đăng trước ở chế độ Riêng tư có hẹn giờ công khai (tính năng hẹn lịch của YouTube), nên huỷ được tới phút cuối;
- dừng tự đăng ngay khi một video bị YouTube cảnh báo hoặc gỡ.

Tôi đề xuất **mức B**: video được tạo ra nhanh như mức C, nhưng bạn vẫn là người cuối cùng nhìn video trước khi nó ra công chúng. Với kênh mới, chất lượng từng Short quan trọng hơn số lượng. Nếu sau vài tuần bạn thấy mình chỉ bấm Đăng mà không sửa gì, lúc đó chuyển sang C.

## 5. Rủi ro

- **Chọn đoạn sai hoặc tiêu đề nói quá:** trợ lý phải dẫn mốc và câu thoại làm căn cứ, như quy tắc bình luận. Ở mức B, bạn bắt được lỗi trước khi đăng.
- **Nội dung lặp lại:** nhiều Short giống nhau từ cùng một video có thể bị YouTube hạn chế ("nội dung không nguyên bản"). Kế hoạch giới hạn mỗi video gốc tối đa 3 Short, các đoạn không trùng nhau.
- **Hạn mức:**
  - YouTube: mỗi lượt đăng trong phần riêng 100 lượt/ngày, phụ đề 400 đơn vị; 1 Short/ngày dùng rất ít.
  - Analytics API có hạn mức riêng.
  - Claude: mỗi lần lên kế hoạch tuần dùng một phiên trợ lý.
- **Máy phải bật:** job, render và đăng theo giờ chạy trên laptop. Ở mức B và C, bản nháp đã hẹn giờ thì YouTube tự công khai đúng giờ, kể cả khi máy tắt (vì đã tải lên trước ở chế độ Riêng tư có hẹn giờ).

## 6. Cần bạn quyết

1. Chọn mức **A**, **B** (đề xuất) hay **C**?
2. Nhịp mặc định: 1 video dài và 3–4 Short mỗi tuần (chiến lược §3), hay nhịp khác?
3. Job kế hoạch chạy lúc nào? Đề xuất tối Chủ nhật, cho tuần sau.
4. Làm G1 (số liệu kênh) trước? Bạn sẽ cần bật YouTube Analytics API trong Google Cloud và kết nối lại kênh một lần.
