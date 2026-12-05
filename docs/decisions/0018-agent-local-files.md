# 0018. Trợ lý tự nhập video từ ổ đĩa, tự cập nhật số liệu, tự dựng tới bản nháp

Ngày: 2026-12-05. Người dùng duyệt: muốn "cấp quyền tối đa để trợ lý tự chủ trong việc chọn lựa chủ đề và cách dựng video", chọn thư mục "Cả ổ D:" và mức "Tự dựng tới bản nháp".

## Bối cảnh

Trước đây trợ lý không đọc được file. Video chỉ vào thư viện khi chủ kênh kéo thả trong editor. Số liệu YouTube trợ lý đọc là bản app lưu mỗi ngày một lần. Với Short, trợ lý chỉ được đề xuất rồi chờ chủ kênh duyệt ở tab Kế hoạch.

## Quyết định

- **Thư mục được phép:** cấu hình `IMPORT_ROOTS` trong `.env`, các thư mục cách nhau bằng `;`. Hiện đặt là `D:/`. Để trống thì trợ lý không đọc được ổ đĩa.
- **Chỉ file media.** Trợ lý chỉ thấy và chỉ nhập được video, âm thanh và ảnh (xét theo đuôi file). Nó không thấy văn bản, tài liệu hay file nào khác. Thư mục dữ liệu của app (`DATA_DIR`) và các thư mục hệ thống của Windows bị loại trừ. Đường dẫn được resolve trước khi kiểm tra, nên không đi ra ngoài thư mục được phép bằng `..` hay liên kết.
- **Nhập là chép.** Job `import_local` (hàng đợi cpu) chép file vào `data/originals`. File gốc chỉ được đọc, không bị sửa, dời hay xoá. Sau đó app tự chạy ingest, phân tích và chép lời như khi chủ kênh kéo thả. Nhập lại cùng một file (cùng đường dẫn, kích thước và thời điểm sửa) trả về asset cũ, không chép lần thứ hai.
- **API:**
  - `GET /api/local-files?path=` liệt kê thư mục con và file media, file mới nhất lên đầu; nếu file đã có trong thư viện thì kèm `asset_id`.
  - `POST /api/local-files/import {path}` nhập một file.
  - `GET /api/jobs?asset_id=` liệt kê các job của một file.
- **Tool mới của trợ lý:**
  - `browse_files`, `import_file`, `get_file_status`: duyệt, nhập và theo dõi file.
  - `create_project`: project mới, đặt sẵn các file lên mạch chính; với Short thì khung dọc 1080×1920, nền mờ.
  - `refresh_channel_stats`: đọc lại số liệu từ YouTube ngay lúc đó, đúng như nút "đồng bộ" trong app.
- **Tự chủ:** khi chủ kênh giao video mới, trợ lý tự chọn đoạn, tự dựng Short, render, tự soát và tạo bản nháp đăng (`prepare_upload`), không cần chờ duyệt từng bước.
  - Trợ lý chỉ dựng trong project mới, nên project có sẵn của chủ kênh không bị đổi.
  - Quy tắc "cắt nhiều thì hỏi trước" vẫn áp dụng cho project có sẵn của chủ kênh.
- **Số liệu:** trước khi trả lời câu hỏi về lượt xem hay kết quả, trợ lý cập nhật số liệu trước. Lượt xem, thích và bình luận là số mới nhất. Phần Analytics (thời gian xem, % đã xem, nguồn lưu lượng) chậm khoảng 2 ngày từ phía YouTube. Tỷ lệ "Ở lại xem / Bỏ qua" của Short không có trong API, chỉ xem được trong YouTube Studio.

## Giữ nguyên

- **Đăng và xoá trên YouTube vẫn do chủ kênh bấm** (CLAUDE.md mục 12). Trợ lý chỉ chuẩn bị bản nháp.
- **Không cấp shell hay quyền đọc/ghi file chung.** Trợ lý đọc bình luận và trang web, nên một nội dung độc hại ở đó có thể lừa nó chạy lệnh trên máy. Các tool có phạm vi hẹp ở trên đã đủ cho việc dựng video.

## Hệ quả

- Khung hình của mọi video trên ổ D: mà trợ lý xem đều được gửi tới Claude, giống mọi khung hình trợ lý xem trong editor. Video riêng tư không muốn trợ lý thấy thì để ngoài các thư mục được phép, hoặc thu hẹp `IMPORT_ROOTS`.
- Trên giao diện, chủ kênh vẫn nhập file bằng cách kéo thả. Đó là cùng thao tác "đưa file vào thư viện", nên nguyên tắc "không có tính năng chỉ agent làm được" vẫn được giữ.
