# Đề xuất: thiết kế lại các trang ngoài trình dựng

> Viết 2026-12-01; **chủ kênh duyệt cùng ngày**: thanh điều hướng dọc bên trái, Kế hoạch dạng lịch tuần, làm cả 4 bước. Phạm vi: Project, Kế hoạch, YouTube, Hệ thống, Hồ sơ, Trợ lý. Trang dựng (`/projects/…`) không đổi.

## 1. Vấn đề

- Mọi trang nằm trong một cột giữa rộng tối đa 1100 px. Trên màn 1920 px, hai bên bỏ trống gần một nửa.
- Nội dung xếp chồng từ trên xuống, nên phải cuộn nhiều. Ví dụ ở trang YouTube, kết nối, số liệu, bình luận và danh sách video nằm nối tiếp nhau.
- Trang Project là danh sách chữ (tên, phiên bản, ngày). Có vài chục project thì khó tìm, và không phân biệt được Short, video dài hay project nguồn.
- Trang Kế hoạch mở đầu bằng một đoạn văn dài của trợ lý, rồi mới tới các Short. Không nhìn ra lịch cả tuần.

## 2. Nguyên tắc chung

1. **Dùng hết bề ngang.** Bỏ giới hạn 1100 px. Thay thanh tab trên cùng bằng **thanh điều hướng dọc bên trái** (khoảng 180 px, thu được còn biểu tượng). Thanh trên cùng của mỗi trang chỉ giữ tiêu đề trang và các nút chính.
2. **Trang vừa một màn hình, từng khung tự cuộn.** Danh sách dài (log, bình luận, bảng video) cuộn bên trong khung của nó, thay vì kéo cả trang dài ra. Riêng lưới project vẫn cuộn cả trang.
3. **Số quan trọng lên trên cùng**, thành vài ô số. Chi tiết nằm bên dưới hoặc mở ra khi chọn.
4. **Chọn một dòng thì chi tiết hiện ở khung bên phải**, giống cách bảng thuộc tính của trình dựng đổi theo vật đang chọn.
5. Vẫn theo skill `editor-ui`: cỡ chữ 11/12/13, nút cao 28 px, mỗi khu vực tối đa một nút chính màu xanh, chữ tiếng Việt viết hoa đầu câu. Kiểm tra ở cả 1366×768 và 1920×1080.

## 3. Từng trang

### 3.1 Khung chung

```
┌────────────┬──────────────────────────────────────────────────────┐
│ easy-video │  Project                     [Tìm…]   [+ Project]    │
│            ├──────────────────────────────────────────────────────┤
│ ▣ Project  │                                                      │
│ ▤ Kế hoạch │              (nội dung trang, toàn bề ngang)         │
│ ▶ YouTube  │                                                      │
│ ✦ Trợ lý   │                                                      │
│ ☰ Hồ sơ    │                                                      │
│ ⚙ Hệ thống │                                                      │
│            │                                                      │
│ Kênh của tôi▾                                                     │
│ Giao diện ▾│                                                      │
└────────────┴──────────────────────────────────────────────────────┘
```

Góc dưới thanh bên trái có ô chọn hồ sơ kênh và ô chọn Giao diện. Thứ tự mục đi theo việc làm hằng ngày: dựng, lên kế hoạch, đăng, hỏi trợ lý, rồi mới tới cài đặt.

### 3.2 Project: lưới thẻ có ảnh

```
 [Tất cả 16] [Short 7] [Video dài 5] [Nguồn 4]   Sắp xếp: Sửa gần nhất ▾
┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌───
│ ảnh bìa  │ │ ảnh bìa  │ │          │ │          │ │          │ │
│ Short 0:22│ │ Dài 6:44 │ │   ...    │ │   ...    │ │   ...    │ │
├──────────┤ ├──────────┤
│Vì sao cá…│ │Cá Kinmed…│
│Đã đăng · │ │Nháp · 2h │
└──────────┘ └──────────┘
```

- Mỗi thẻ có **ảnh bìa** (khung đầu của clip đầu tiên), loại (Short hoặc video dài, theo khổ hình) kèm thời lượng, tên, và trạng thái YouTube (đã đăng / hẹn lịch / nháp / chưa đăng).
- Có lọc theo loại, ô tìm theo tên và sắp xếp. Project nguồn (bản gốc dùng để cắt Short) có nhóm riêng. Xoá project nằm trong menu chuột phải hoặc nút `⋯`, không đặt nút đỏ trên từng thẻ.
- Màn 1920 px hiện khoảng 12–18 thẻ, màn 1366 px khoảng 8–10.
- **Backend:** `GET /api/projects/cards` trả thêm khổ hình, thời lượng, thời điểm làm ảnh bìa (ảnh thu nhỏ đã chọn cho YouTube, nếu không thì giữa clip dài nhất, để tránh logo mở đầu), trạng thái đăng và lượt xem (theo số liệu kênh lấy về gần nhất, nên đúng cả khi đổi chế độ trong Studio). Chỉ đọc dữ liệu đã có, không đổi schema timeline.

### 3.3 Kế hoạch: lịch tuần

```
 Tuần 30/11–6/12  ‹ ›    [Lên kế hoạch tuần] [Duyệt tất cả (2)]   Trợ lý: "Đã đề xuất 3 Short…" (xem thêm)
┌─────────┬─────────┬─────────┬─────────┬─────────┬─────────┬─────────┐ ┌─────────────────────┐
│ T2 30/11│ T3 1/12 │ T4 2/12 │ T5 3/12 │ T6 4/12 │ T7 5/12 │ CN 6/12 │ │ Chi tiết dòng chọn  │
│┌───────┐│         │┌───────┐│         │┌───────┐│┌───────┐│ (trống) │ │ tiêu đề, lý do,     │
││Short  ││         ││Short  ││         ││Short  │││Video  ││         │ │ căn cứ, ghi chú,    │
││Đã đăng││         ││Đã đăng││         ││Đã đăng│││dài    ││         │ │ [Duyệt] [Render lại]│
│└───────┘│         │└───────┘│         │└───────┘│└───────┘│         │ │ [Mở project]        │
└─────────┴─────────┴─────────┴─────────┴─────────┴─────────┴─────────┘ │                     │
 Video dài tiếp theo (2)              Gợi ý sửa video đã đăng (1)       │                     │
 ...                                   ...                              └─────────────────────┘
```

- Mỗi đề xuất là một thẻ trong ô **ngày nó định đăng**, màu theo trạng thái (đề xuất / đã duyệt / đang dựng / đã dựng / đã đăng / lỗi). Nhìn một lần là thấy tuần còn trống hôm nào.
- Lời của trợ lý thu còn một dòng, bấm "xem thêm" để mở hết.
- Chọn một thẻ thì chi tiết và các nút hiện ở khung phải.

### 3.4 YouTube: ô số, bảng video, bình luận cạnh nhau

```
 ● Đã kết nối Quy Nguyen Trong · đã xác minh                    [Ngắt kết nối…]
┌──────────┐┌──────────┐┌──────────┐┌──────────┐
│ 28 ngày  ││ Giờ xem  ││Đăng ký   ││ Nguồn    │
│ 2.050 lượt││ 0,1 giờ  ││ +1       ││Đề xuất 50%│
└──────────┘└──────────┘└──────────┘└──────────┘
┌──────────────────────────────────────┐┌─────────────────────────┐
│ Video (bảng, tự cuộn)                ││ Bình luận (tự cuộn)     │
│ tên · chế độ · lượt xem · % xem · …  ││ [Lấy mới] [Trợ lý soạn] │
│                                      ││ ...                     │
└──────────────────────────────────────┘└─────────────────────────┘
```

- Short có % đã xem dưới 60% thì có dấu nhắc, theo chiến lược §6.

### 3.5 Hệ thống

Các dòng trạng thái thành lưới ô nhỏ 3–4 cột: API, Postgres, worker, GPU, Claude Code, ổ đĩa, bản render. Phần log chiếm phần cao còn lại và tự cuộn bên trong.

### 3.6 Hồ sơ

Giữ danh sách hồ sơ ở bên trái. Biểu mẫu chia nhóm (Kênh, Ngôn ngữ, Giọng văn, YouTube mặc định, Bình luận, Từ điển), có **mục lục nhỏ** để nhảy tới từng nhóm, và **thanh Lưu dính ở cuối** khung. Trên màn rộng, các ô ngắn xếp thành 2 cột.

### 3.7 Trợ lý

Lời giới thiệu thu còn một dòng. Bảng "Trợ lý đã làm gì" chiếm cả trang, có lọc theo project và tự cuộn bên trong.

## 4. Thứ tự làm

| Bước | Nội dung | Ghi chú |
|---|---|---|
| U5a | Khung chung (thanh điều hướng trái) + Project dạng lưới | API project thêm ảnh bìa, khổ hình, thời lượng, trạng thái đăng |
| U5b | YouTube + Hệ thống | Chỉ đổi giao diện |
| U5c | Kế hoạch dạng lịch tuần | Chỉ đổi giao diện |
| U5d | Hồ sơ + Trợ lý | Chỉ đổi giao diện |

Mỗi bước chạy được và có test rồi mới sang bước sau, và được soát bằng skill `web-design-guidelines`. Không thêm thư viện: vẫn CSS thuần, dùng biến màu đã có sẵn cho cả theme sáng và tối.

## 5. Cần chủ kênh quyết

1. Thanh điều hướng **dọc bên trái** như trên, hay giữ **tab ngang** ở trên và chỉ bỏ giới hạn bề ngang?
2. Trang Kế hoạch dạng **lịch tuần** như trên, hay giữ dạng danh sách và chỉ làm gọn lại?
3. Làm cả 4 bước, hay làm U5a trước để xem rồi mới quyết các bước sau?

## 6. Kết quả (2026-12-01)

Đã làm xong cả 4 bước: U5a `5f04169`, U5b `c091739`, U5c `2fc0ea4`, U5d (commit này). Đã soát trên màn 1536 px ở cả theme sáng và tối. Từ 1180 px trở xuống, khung phải (bình luận, chi tiết kế hoạch) xuống dưới cột chính.

Chưa làm: ô chọn hồ sơ kênh ở thanh trái (mục 3.1). Hiện chỉ có một hồ sơ; khi có từ hai hồ sơ, mỗi trang vẫn có ô chọn hồ sơ của riêng nó.
