# Hồ sơ kênh và wizard thiết lập: để người dùng duyệt

> Trạng thái: **ĐÃ LÀM** P1–P5 (2026-11-29). Người dùng duyệt: mỗi hồ sơ chỉ một kênh, làm lần lượt P1 → P5, trợ lý theo hồ sơ. Quyết định: `docs/decisions/0015-channel-profiles.md`.
> Mục tiêu: app không gắn với một chủ đề hay một kênh duy nhất. Mỗi kênh (hoặc mỗi dòng nội dung) có một **hồ sơ** riêng. Lần đầu mở app sẽ có wizard để tạo hồ sơ đầu tiên.

## 1. Hiện đang ghi cứng những gì

| Chỗ | Đang ghi cứng |
|---|---|
| `agent/CLAUDE.md` | "kênh YouTube nấu ăn nói tiếng Việt", giọng xưng "mình", ví dụ món Nhật |
| `docs/youtube-comment-rules.md` | Giọng của kênh, ví dụ trả lời về món ăn |
| `analysis/glossary.py` (từ điển mặc định) | Kinmedai, sashimi, mirin… |
| `.env` `WHISPER_LANGUAGE` | `vi` cho mọi video |
| `media/tts.py` | `language: "vi"` |
| `youtube/upload.py`, `client.py` | `defaultLanguage`, `defaultAudioLanguage`, ngôn ngữ phụ đề `vi`; danh mục mặc định 26 (Howto & Style) |
| Kênh YouTube | Chỉ một kênh kết nối (`data/youtube/token.bin`, `channel.json`) |
| Giọng đọc mặc định | Chọn theo trình duyệt, không theo kênh |

## 2. Hồ sơ kênh

Một **hồ sơ** gồm:

| Nhóm | Trường | Ví dụ (hồ sơ hiện tại) |
|---|---|---|
| Chung | Tên hồ sơ | "Bếp Nhật của Quý" |
| | Chủ đề và mô tả ngắn (đưa cho trợ lý) | "Nấu món Nhật tại nhà, giới thiệu nguyên liệu Nhật" |
| | Ngôn ngữ chính (chép lời, phụ đề, TTS, YouTube) | `vi` |
| | Ngôn ngữ phụ hay gặp (Whisper vẫn đoán tự động khi trộn) | `ja`, `en` |
| Giọng văn | Xưng hô (người nói / người xem) | "mình" / "bạn" |
| | Phong cách | "thân mật, câu ngắn, có mẹo" |
| | Điều cần tránh | "không quảng cáo quá đà" |
| Nền tảng | Đăng lên đâu, mỗi nền tảng là một kết nối | YouTube: kênh "Quy Nguyen Trong" |
| | Mặc định khi đăng | chế độ riêng tư, danh mục 26, thẻ hay dùng, "không dành cho trẻ em" |
| | Khung hình mặc định khi tạo project | YouTube 16:9 1080p; Short 9:16 |
| Lời và giọng | Từ điển của kênh | (từ điển hiện tại) |
| | Giọng đọc mặc định | "Giọng mình" |
| Bình luận | Bộ quy tắc trả lời, công tắc tự trả lời, giới hạn mỗi ngày | (bộ quy tắc hiện tại) |

- **Mỗi project chọn một hồ sơ.** Tạo project mới thì lấy hồ sơ đang chọn. Đổi hồ sơ của project chỉ đổi các mặc định, không đổi timeline.
- **Trợ lý nhận đúng hồ sơ đó.**
  - `agent/CLAUDE.md` chỉ còn phần chung (cách dùng tool, các việc A1–A4, N1–N2).
  - Phần "kênh này là gì, giọng văn thế nào" được dựng từ hồ sơ và gửi kèm mỗi lần mở trợ lý: thêm vào `role.md` bằng `--append-system-prompt-file` như hiện nay.
  - Tin nhắn trong editor đã ghi sẵn project đang mở, nên app biết dùng hồ sơ nào.
- **Từ điển và quy tắc bình luận nằm trong từng hồ sơ.** Chép lời một video dùng từ điển của hồ sơ của project đó.

## 3. Nhiều nền tảng

- Mỗi hồ sơ có thể có **nhiều kết nối**: hôm nay là YouTube; sau này TikTok, Facebook Reels, Instagram Reels. Mỗi nền tảng là một module như `app/youtube/`, có cùng 3 phần: kết nối, đăng có bước duyệt, bình luận.
- **Dữ liệu:**
  - `platform_accounts`: hồ sơ, nền tảng, id tài khoản hoặc kênh, tên. Token nằm trong file mã hoá riêng của mỗi tài khoản: `data/accounts/<id>/token.bin`.
  - Bảng `youtube_uploads` thêm cột `account_id`.
- **Thứ tự:** trước mắt chỉ tách YouTube ra để **mỗi hồ sơ một kênh YouTube** (nhiều kênh thì mỗi kênh đăng nhập một lần). Nền tảng khác là việc sau, mỗi nền tảng cần một đề xuất riêng (API, điều khoản, hạn mức của từng nơi).

## 4. Wizard thiết lập

Hiện ở lần đầu mở app (chưa có hồ sơ nào). Sau này mở lại được ở trang **Hồ sơ** → "Tạo hồ sơ mới".

| Bước | Nội dung | Bỏ qua được? |
|---|---|---|
| 1. Kiểm tra máy | Postgres, worker, GPU (NVIDIA hay Apple), FFmpeg, TTS đã cài chưa, Claude Code đã đăng nhập chưa: lấy từ trang Hệ thống, có hướng dẫn sửa từng mục | Không: chỉ xem, có nút "Tiếp" |
| 2. Kênh của bạn | Tên hồ sơ, chủ đề (chọn nhanh: Nấu ăn, Du lịch, Giáo dục, Công nghệ, Vlog, Khác), mô tả ngắn | Không |
| 3. Ngôn ngữ | Ngôn ngữ chính, ngôn ngữ phụ; chọn model Whisper hợp (tiếng Việt: `large-v3-turbo`) | Không |
| 4. Giọng văn | Xưng hô, phong cách. Có **câu mẫu xem trước** do app dựng theo lựa chọn ("Chào các bạn, hôm nay mình…") | Có (dùng mặc định) |
| 5. Nền tảng | Chọn nơi đăng; YouTube thì kết nối ngay (`docs/youtube-setup.md`) | Có (làm sau) |
| 6. Từ điển, giọng đọc | Gõ vài từ hay bị nghe nhầm; lấy giọng đọc từ một đoạn video | Có |
| 7. Bình luận | Đọc bộ quy tắc mẫu theo chủ đề, sửa nếu muốn; công tắc tự trả lời (mặc định tắt) | Có |
| 8. Xong | Tóm tắt; "Tạo project đầu tiên" | — |

- Chủ đề chỉ để **điền sẵn** các mặc định: danh mục YouTube, quy tắc bình luận mẫu, ví dụ cho trợ lý. Người dùng sửa được mọi thứ.
- Wizard **không gọi LLM**, nên chạy được cả khi không có Claude (CLAUDE.md §4.5). Câu mẫu ở bước 4 được ghép từ lựa chọn, không phải do AI viết.

## 5. Chuyển dữ liệu hiện có (migration)

- Tạo **hồ sơ đầu tiên** từ cấu hình hiện tại:
  - tiếng Việt, nấu ăn, xưng "mình";
  - từ điển `data/glossary.txt`;
  - kênh YouTube đã kết nối;
  - giọng đọc "Giọng mình";
  - bộ quy tắc `docs/youtube-comment-rules.md`.
- Mọi project hiện có gắn vào hồ sơ đó.
- File `data/youtube/*` chuyển vào thư mục tài khoản của hồ sơ. Token không phải đăng nhập lại.
- **Không đổi schema timeline.** Hồ sơ gắn với project trong DB, không nằm trong timeline.

## 6. Thứ tự làm

| Bước | Nội dung |
|---|---|
| P1 | Bảng `channel_profiles`, project gắn hồ sơ; chuyển dữ liệu hiện có thành hồ sơ đầu tiên. Ngôn ngữ chép lời, TTS, YouTube đọc từ hồ sơ thay vì `.env` hay ghi cứng |
| P2 | Trợ lý dùng hồ sơ: tách `agent/CLAUDE.md` thành phần chung + phần dựng từ hồ sơ; quy tắc bình luận lấy theo hồ sơ |
| P3 | Trang **Hồ sơ** (thêm tab ở trang ngoài): sửa hồ sơ, chọn hồ sơ khi tạo project |
| P4 | Wizard lần đầu |
| P5 | Nhiều kênh YouTube (mỗi hồ sơ một kênh) |

## 7. Cần bạn quyết

1. Duyệt hướng "hồ sơ kênh" (mỗi project một hồ sơ, trợ lý theo hồ sơ)?
2. Một hồ sơ chỉ một kênh YouTube (đề xuất), hay một hồ sơ đăng lên nhiều kênh cùng lúc?
3. Làm theo thứ tự P1 → P5, hay làm wizard (P4) sớm hơn?
