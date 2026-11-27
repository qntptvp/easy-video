# 0010. Kiểu chữ cho chữ trên video (schema v5)

Ngày: 2026-11-27. Người dùng đã duyệt `docs/text-styles-proposal.md`, chọn phông phương án A.

## Quyết định

- Mỗi chữ có thêm `style` riêng: phông, đậm/nghiêng, màu chữ, viền, bóng, nền chữ, hiện dần. `None` thì giữ kiểu có sẵn của mẫu, nên timeline cũ không đổi.
- **Phông:** chỉ dùng phông có sẵn trên Windows và đủ dấu tiếng Việt (Arial, Segoe UI, Tahoma, Verdana, Times New Roman, Georgia, Bahnschrift, Cambria, Calibri).
  - Không tải phông về.
  - Preview trên trình duyệt và render dùng cùng phông của máy, nên giống nhau.
- **Mẫu chữ** nằm ở backend (`app/schemas/title_presets.py`, `GET /api/title-presets`), để giao diện và agent dùng chung. Hiện có 9 mẫu.
- **Render:** mỗi chữ có một style ASS riêng. Khi có cả nền lẫn viền thì vẽ hai lớp, vì `BorderStyle 3` của libass vẽ nền thay cho viền. Độ đậm được gộp vào màu.

## Hệ quả

- Muốn dùng phông khác (Be Vietnam Pro, Montserrat…) thì làm phương án B sau: tải phông về `data/fonts`, render dùng `fontsdir`, preview dùng `@font-face`.
- **Căn lề trái/phải để sau.** Element tự do lấy tâm chữ làm điểm neo. Muốn căn lề thì phải đổi cách neo, kéo theo việc sửa cả kéo, xoay và đổi cỡ trên khung hình.
