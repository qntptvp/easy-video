# 0017. Xoá bản render

Ngày: 2026-11-29. Người dùng duyệt: "làm luôn đi".

## Bối cảnh

File MP4 render nằm ở `data/renders/<project>/<job>.mp4`. Trước đây chỉ có lệnh `cli clean --renders`, xoá tất cả một lần. Theo nhịp 1 video dài và 3–4 Short mỗi tuần, cộng các lần xuất thử, thư mục này có thể tăng vài GB mỗi tháng.

## Quyết định

- **Xoá từng bản** trong ô Render của editor (nút "Xoá file", có hỏi xác nhận vì không hoàn tác được): `DELETE /api/jobs/{id}/output`.
  - Chỉ xoá file. Job và phiên bản timeline vẫn còn, và `result.file_deleted = true` đánh dấu bản đã xoá file. Muốn có lại thì render lại.
- **Dọn hàng loạt** ở trang Hệ thống ("Dọn bản render"): `GET /api/system/renders` cho biết dung lượng, `POST /api/system/renders/cleanup` xoá:
  - bản render mà mọi bản đăng của nó đã lên YouTube (`uploaded`);
  - file lẻ không thuộc bản render nào đã xong, ví dụ `.part.mp4` còn sót lại. File của render đang chạy thì không xoá.
- **Không bao giờ xoá** file đang cần:
  - bản render có bản nháp đăng YouTube chưa đăng xong (`draft`, `queued`, `uploading`, `failed`), vì app tải lên đúng file đó;
  - bản render một Short trong kế hoạch đang chờ (`rendering`).
  - Gặp trường hợp này, API trả 409 kèm lý do.
- Bản render chưa đăng lên đâu cả thì "Dọn" vẫn giữ: muốn bỏ thì xoá từng bản.
- **Không tự xoá theo thời gian.** Xoá file của chủ kênh thì chủ kênh bấm. Trợ lý (`X-Actor: agent`) bị chặn, nhận 403.
- Không tạo bản nháp đăng mới từ bản render đã xoá file (422).
- Đặt lại ảnh thu nhỏ cần lấy khung hình từ file render, nên với bản đã xoá thì phải render lại phiên bản đó.
- `cli clean --renders` cũng đánh dấu `file_deleted` cho các bản bị xoá.
