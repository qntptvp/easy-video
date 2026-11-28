# 0015. Hồ sơ kênh: mỗi hồ sơ một kênh, trợ lý theo hồ sơ

Ngày: 2026-11-29. Đề xuất: `docs/channel-profiles-proposal.md` (người dùng duyệt: "mỗi hồ sơ chỉ 1 kênh, làm lần lượt P1 → P5, trợ lý theo hồ sơ").

## Quyết định

- Bảng `channel_profiles` (migration 0009). Mỗi project gắn một hồ sơ (`projects.profile_id`); project không có hồ sơ thì dùng hồ sơ mặc định. Short tạo từ project kế thừa hồ sơ của project gốc.
- Hồ sơ giữ: tên, chủ đề (kèm danh mục YouTube), mô tả, ngôn ngữ chính và ngôn ngữ phụ, cách xưng hô, phong cách, điều cần tránh, từ điển, giọng đọc mặc định, mặc định khi đăng YouTube, quy tắc bình luận, công tắc tự trả lời, kênh YouTube.
- **Ngôn ngữ** chép lời, đọc lời (TTS), `defaultLanguage` và ngôn ngữ phụ đề trên YouTube đều lấy từ hồ sơ. `WHISPER_LANGUAGE` trong `.env` chỉ còn dùng khi không biết project.
- **Trợ lý (P2):** `role-<hồ sơ>.md` = `agent/CLAUDE.md` (phần chung) + phần dựng từ hồ sơ (`profiles.prompt`). Có thêm tool `get_profile(project_id)`. Job bình luận dùng quy tắc và giọng văn của hồ sơ, và chỉ xử lý bình luận của kênh đó.
- **YouTube (P5):** `client_secret.json` (OAuth client) dùng chung; mỗi hồ sơ một token, ở `data/youtube/<id hồ sơ>/token.bin` (DPAPI) và `channel.json`. Một kênh không thể gắn với hai hồ sơ: lúc đăng nhập app từ chối, và cột `youtube_channel_id` là unique. Video đăng lên kênh của hồ sơ của project. Bình luận, công tắc tự trả lời và giới hạn 30 câu/ngày tính theo từng hồ sơ; lịch chạy tạo một job cho mỗi hồ sơ đang bật.
- **Wizard (P4)** ở `/setup`: không dùng AI, nên vẫn chạy khi không có Claude. Wizard hiện khi chưa có hồ sơ nào được thiết lập (cài mới). Máy đã có project thì hồ sơ đầu tiên được tạo từ cấu hình cũ và coi như đã thiết lập xong.

## Chuyển dữ liệu cũ

Migration chỉ tạo bảng và cột. Lần đầu app cần hồ sơ (`profiles.default_profile`), app tạo hồ sơ mặc định từ trạng thái cũ:
- từ điển `glossary.txt` và `WHISPER_LANGUAGE`;
- công tắc trong `data/youtube/settings.json`;
- `token.bin` và `channel.json` chuyển vào thư mục của hồ sơ;
- gắn mọi project và bình luận chưa có hồ sơ.

Làm trong app, không làm trong migration, vì cần đọc file trong `data/`.

## Hệ quả

- Thêm kênh thứ hai: tạo hồ sơ mới, kết nối kênh ở trang YouTube (chọn hồ sơ), rồi chọn hồ sơ cho project.
- Xoá hồ sơ chỉ được khi hồ sơ không phải mặc định, không còn project nào dùng và chưa gắn kênh.
