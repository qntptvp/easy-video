# Kế hoạch các giai đoạn tiếp theo

> Trạng thái: **ĐÃ DUYỆT thứ tự 0 → 2d → 3 → G1 → 4** (2026-11-27). 2d: mục 6 (làm sạch từ) và mục 1 (từ điển) **xong 2026-11-27** (`decisions/0009-glossary.md`). Trước đó: (viết 2026-11-26, sau khi xong giai đoạn 2c; cập nhật 2026-11-27 sau khi người dùng tạo được phụ đề trên cả 2 video thật). Chưa có code cho phần nào dưới đây.
> Hiện trạng:
> - Dựng tay đầy đủ: cắt, ghép, hoàn tác, nhạc nền, b-roll.
> - Chép lời tiếng Việt trên GPU; cắt theo chữ; tự cắt khoảng lặng không cắt vào từ.
> - Phụ đề in vào video và xuất SRT.
> - Render NVENC.

## Tóm tắt và thứ tự đề xuất

| # | Việc | Cần bạn cung cấp / quyết | Cỡ |
|---|---|---|---|
| **0** | Chốt 2c: bạn xác nhận 3 điểm trong `decisions/0008` (trường riêng `captions`, font Arial, kiểu mặc định); thử tay giai đoạn 1 trên máy chính để bỏ chữ "chờ kiểm chứng" ở CLAUDE.md §9 | Xác nhận | Rất nhỏ |
| **2d** | Việc nhỏ, nâng chất lượng ngay (mục 1) | Không | Nhỏ |
| **3** | Agent: Claude dựng thô bằng đúng các operation (mục 2) | Cách đăng nhập Claude (Claude Code hay API key) | Lớn |
| **G1** | AI tạo sinh chạy local: b-roll nháp (mục 3) | Duyệt cài torch và tải model (hàng chục GB), chọn model sau khi thử | Lớn, nhiều rủi ro |
| **4** | YouTube: tải lên, hẹn lịch, bình luận có bước duyệt (mục 4) | Tài khoản Google, OAuth (bạn tự đăng nhập) | Vừa |

Theo lộ trình đã duyệt, G1 làm sau giai đoạn 2b. Tôi đề xuất **làm 3 trước G1**, vì:
- Agent dùng ngay mọi thứ đã có (transcript, planner, phụ đề), không cần phụ thuộc nặng.
- G1 trên GPU 6 GB chỉ cho clip 480p ngắn, mỗi clip mất vài phút; chưa chắc đủ dùng.
- Agent lại giúp được việc lập danh sách shot cho G1 về sau (lớp 3 của `generative-proposal.md`).

## 1. Giai đoạn 2d — việc nhỏ (không cần phụ thuộc mới)

1. **Từ điển riêng của kênh:** danh sách từ hay gặp (sashimi, kinmedai, nitsuke, mirin…) đưa vào `hotwords` / `initial_prompt` của faster-whisper, cấu hình theo project hoặc toàn cục. Mục tiêu là bớt lỗi kiểu "Nihong siu", "kim mê đài". Đo trên 2 video thật trước và sau khi thêm.
2. **Tiếng đệm:** Whisper gần như không ghi "ừ", "ờ", nên "Bỏ tiếng đệm" ít tác dụng. Thử chép lời với `initial_prompt` có sẵn tiếng đệm ("Ừm, à, ờ, thì…"), một cách đã biết là giúp model giữ lại tiếng đệm. Nếu có ích thì thêm thành tuỳ chọn "chép kỹ tiếng đệm".
   - **Kết quả (2026-11-28): không có ích, không thêm tuỳ chọn.** Thử trên 2 video thật với large-v3-turbo, 3 cách: tiếng đệm trong `hotwords` (đưa vào mọi đoạn 30 giây), `initial_prompt` (chỉ tác dụng ở đoạn đầu khi tắt `condition_on_previous_text`), và `initial_prompt` có bật lại `condition_on_previous_text`. Số tiếng đệm chỉ chênh ±1–2 từ so với hiện tại (video ngắn 10 → 11–13, video 17 phút 18 → 15–18; gần hết là "thì"). Model turbo bỏ tiếng đệm từ bên trong. Hướng khác nếu cần về sau: tìm khoảng VAD nghe có tiếng mà không có từ nào (thường là "ờ", "ừm"), đề xuất cắt như khoảng lặng.
3. **Phụ đề tô sáng từng từ (kiểu karaoke):** thêm một mẫu kiểu chữ, dùng thời điểm từng từ có sẵn trong `words` (ASS `\k`). Mẫu này không đổi schema, chỉ thêm giá trị cho `style`.
   - **Xong 2026-11-28** (schema v6, `CaptionStyle.highlight`; `docs/timeline-schema.md` §13). Chỉ từ đang nói đổi màu (dùng `	`, không dùng `\k` vì `\k` để nguyên màu cho các từ đã nói qua). Mẫu "Tô sáng từng từ" trong panel Phụ đề, hoặc tick "tô sáng từ đang nói" và chọn màu.
4. **Video dọc cho Shorts (9:16):** `set_output` đã đổi được khung hình, nhưng hình ngang hiện bị viền đen. Cần một tham số "cắt khung / lấp đầy" ở cấp output, đơn giản nhất là crop giữa. Việc này **đổi schema (v4)**, cần duyệt riêng.
5. **Còn nợ từ 2b:** kéo mép để trim item trên giao diện (backend đã có `trim_item`).
6. **Làm sạch từ ngay khi chép lời:** bỏ các từ Whisper lặp lại và dài 0 ms. Đây là thứ đã làm vỡ lượt tạo phụ đề của video Kinmedai (lỗi tạo phụ đề đã sửa ở `bd3ab37`, nhưng dữ liệu bẩn vẫn còn trong transcript, ảnh hưởng cả tìm kiếm, cắt theo chữ, SRT). Có test, và chép lại bằng `analyze-missing` / nút ↻.

Mỗi mục trên đều thử trên cả 2 video thật (Trứng cá muối, Kinmedai) trước khi coi là xong, vì lỗi Kinmedai không xuất hiện ở video ngắn.

## 2. Giai đoạn 3 — Agent

Nguyên tắc CLAUDE.md §4 giữ nguyên: agent chỉ gọi operation và planner, không đụng file video, mọi hành động đều được ghi log.

**Kiến trúc**
- `backend/app/agent/`: chỉ module này biết đến Claude Agent SDK (Python). Code nghiệp vụ không gọi thẳng SDK.
- **Tool** là lớp bọc mỏng quanh code có sẵn:
  - **Đọc:** xem timeline, xem transcript và phân tích (theo thời gian timeline), tìm theo chữ.
  - **Sửa:** `apply_ops` (danh sách operation, có `base_version`), các planner (tự cắt khoảng lặng, bỏ tiếng đệm, tạo phụ đề), luôn kèm chế độ xem trước (`dry_run`).
  - Không có tool nào thay cả timeline bằng JSON.
- **Hook:**
  - PreToolUse: kiểm tra bằng Pydantic trước khi gọi.
  - PostToolUse: ghi bảng `agent_actions` (tool, tham số, kết quả, version trước và sau; nguyên tắc 7).
  - Version do agent tạo có `actor="agent"` (cột này đã có).
- **Chạy trong worker**, theo job `agent_task`. Hết hạn mức thì job chuyển `waiting_quota`; phần còn lại vẫn dùng tay được.
- **Giao diện:**
  - Khung "Trợ lý": gõ yêu cầu, xem từng bước agent làm.
  - Mỗi bước là một version, hoàn tác như thường.
  - Có nút "dừng".

**Việc đầu tiên agent nên làm tốt:** "dựng thô video này". Gồm: cắt khoảng lặng, bỏ đoạn hỏng hoặc lặp (dựa vào transcript), tạo phụ đề, đề xuất chỗ chèn b-roll. Người dùng xem lại và sửa.

**Cần bạn quyết:**
1. Đăng nhập Claude bằng tài khoản Claude Code đang dùng trên máy, hay bằng `ANTHROPIC_API_KEY` riêng trong `.env`? (Khoá không bao giờ vào repo.)
2. Giới hạn mỗi lần chạy: số bước tối đa, số phút tối đa.
3. Mức tự chủ:
   - (a) Agent chỉ đề xuất, người dùng bấm áp dụng từng bước.
   - (b) Agent tự áp dụng; người dùng hoàn tác nếu không vừa ý. *(Tôi đề xuất (b), vì mọi bước đều hoàn tác được.)*

## 3. G1 — AI tạo sinh chạy local

Theo `generative-proposal.md` (đã duyệt: chạy local trước).

1. **Thử model trước, không viết code app:** chạy 2–3 ứng viên vừa GPU 6 GB (ví dụ FramePack, Wan 2.x bản lượng tử hoá) **trong một môi trường Python tách riêng**. Torch cài riêng, không vào venv của backend. Đo thời gian, VRAM, chất lượng với vài prompt b-roll nấu ăn. Ghi kết quả vào `docs/decisions/`.
2. Nếu đủ dùng:
   - Viết interface `generation/` và một adapter local.
   - Job `generate_asset` chạy trên hàng đợi `gpu`, theo kiểu gọi một tiến trình ngoài.
   - Form tạo clip (prompt + ảnh tham chiếu); kết quả là một **asset thường** trong thư viện.
3. **Cần bạn duyệt:** khoảng 3 GB cho torch CUDA và khoảng 10–30 GB cho model, đặt trong `data/models`; tải từ trang chính thức của từng model.

## 4. Giai đoạn 4 — YouTube

- Dùng YouTube Data API v3. OAuth do bạn tự đăng nhập trên trình duyệt; token để trong `data/` hoặc `.env`, không commit.
- Job `youtube_upload` (hàng đợi `cpu`): tải bản render lên, kèm SRT nếu có, tiêu đề, mô tả, chế độ hiển thị, hẹn lịch.
- **Mọi thao tác hướng ra ngoài đều có bước duyệt:** bản nháp trước, bạn bấm "Đăng" thì mới đăng.
- Bình luận: đọc về, gợi ý câu trả lời (về sau có agent). Không tự trả lời và không tự xoá bình luận khi chưa có bạn duyệt (CLAUDE.md §12).

## Câu hỏi để chốt

1. Đồng ý thứ tự **2d → 3 → G1 → 4** không?
2. Trong 2d, bạn muốn những mục nào? Mục 4 (video dọc) cần đổi schema.
3. Các câu hỏi về agent ở mục 2.
